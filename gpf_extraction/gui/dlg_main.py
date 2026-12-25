#! python3  # noqa: E265

"""
    Main plugin dialog: authentification, choix de l'emprise (BBox ou
    administrative), choix du produit (processus d'extraction) et de ses
    paramètres, puis lancement du job d'extraction.
"""

from __future__ import annotations

# standard
import os
from functools import partial

# PyQGIS
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsMapLayerProxyModel,
    QgsProject,
    QgsRectangle,
    QgsWkbTypes,
)
from qgis.gui import QgisInterface, QgsMapLayerComboBox, QgsRubberBand
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices

try:  # composant natif d'emprise (carte affichée, couche, dessin, saisie)
    from qgis.gui import QgsExtentWidget
except ImportError:  # versions anciennes : repli sur l'outil de dessin du plugin
    QgsExtentWidget = None
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# project
from gpf_extraction.__about__ import __plugin_name__, __uri_homepage__
from gpf_extraction.core.api_errors import error_hint
from gpf_extraction.core.admin_boundary import (
    AdminBoundaryClient,
    AdminBoundaryResult,
    DOM_DEPARTMENT_CODES,
    preset_results,
)
from gpf_extraction.core.constants import DEFAULT_WORKING_CRS
from gpf_extraction.core.csw_client import prefetch_catalog_async
from gpf_extraction.core.exceptions import AdminBoundaryNotFoundError, ApiRequestError
from gpf_extraction.core.extent_fit import FIT_AUTO, FIT_BBOX, FIT_ENVELOPES, FIT_PRECISE
from gpf_extraction.core.extraction_api_client import ExtractionApiClient
from gpf_extraction.core.job_registry import JobRegistry, TrackedJob
from gpf_extraction.core.stored_data import StoredDataClient
from gpf_extraction.processing.alg_submit import submit_job
from gpf_extraction.gui.dlg_api_error import ApiErrorDialog
from gpf_extraction.gui.dlg_authentication import AuthenticationDialog
from gpf_extraction.gui.dlg_job_monitor import JobMonitorDialog
from gpf_extraction.gui.wdg_process_params import ProcessParamsWidget
from gpf_extraction.gui.wdg_relations_builder import PREDICATE_SQL, DEFAULT_PREDICATES
from gpf_extraction.processing.rectangle_tool import RectangleDrawTool
from gpf_extraction.toolbelt import PlgLogger, PlgOptionsManager

# ############################################################################
# ########## Classes ###############
# ##################################

_BDTOPO_HINTS = ("bdtopo", "bd topo", "bd_topo")



def _mode_panel():
    """Panneau du contenu d'un mode d'emprise, légèrement en retrait sous sa case : (panneau, layout)."""
    panel = QWidget()
    body = QVBoxLayout(panel)
    body.setContentsMargins(20, 0, 0, 0)
    return panel, body

class GpfExtractionDialog(QDialog):
    def __init__(
        self,
        project: QgsProject = None,
        iface: QgisInterface = None,
        locale: str = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName(f"{__plugin_name__}")
        self.setWindowTitle(f"{__plugin_name__}")
        self.setMinimumSize(560, 640)

        self.iface = iface
        self.project = project
        self.locale = locale
        self.canvas = self.iface.mapCanvas() if self.iface else None

        self.log = PlgLogger().log
        self.plg_settings_mngr = PlgOptionsManager()

        self.client: ExtractionApiClient | None = None
        self.rectangle_tool = (
            RectangleDrawTool(self.project, self.canvas, DEFAULT_WORKING_CRS)
            if self.canvas
            else None
        )
        if self.rectangle_tool:
            self.rectangle_tool.signal.connect(self._on_rectangle_drawn)

        self._all_processes: list = []
        self.current_extent: QgsRectangle | None = None
        #: Géométrie réelle de l'emprise (contour administratif ou couche du
        #: projet, en EPSG:4326), None pour une BBox purement rectangulaire.
        self.current_extent_geometry: QgsGeometry | None = None
        self._suggested_batches: list = []
        self._predicate_checkboxes: dict[str, QCheckBox] = {}
        #: Résultat administratif actuellement choisi (recherche ou
        #: préréglage), pour l'avertissement de couverture DOM — None si
        #: l'emprise vient d'un autre mode (BBox, couche du projet).
        self._current_admin_result: AdminBoundaryResult | None = None
        self.selected_process = None
        self.selected_process_details = None
        self.selected_stored_data = None
        #: Origine lisible de l'emprise (pour le résumé) : « Montreuil (Commune) », « rectangle », ...
        self._extent_source_text: str = ""
        #: Rectangle dessiné avec l'outil de repli (sans QgsExtentWidget), en EPSG:4326.
        self._drawn_rectangle: QgsRectangle | None = None
        #: Couche dont la sélection est suivie (mode « Entités sélectionnées »).
        self._watched_layer = None
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(300)
        self._selection_timer.timeout.connect(self._on_layer_extent_changed)
        #: Emprise réellement envoyée, dessinée sur la carte.
        self._sent_band: QgsRubberBand | None = None
        self._sent_key = None

        self._admin_search_timer = QTimer(self)
        self._admin_search_timer.setSingleShot(True)
        self._admin_search_timer.setInterval(400)
        self._admin_search_timer.timeout.connect(self._search_admin)

        # Sans ça, le rectangle dessiné sur la carte (rubber band) reste
        # affiché après la fermeture du dialogue, et s'accumule à chaque
        # réouverture (constaté en conditions réelles).
        self.finished.connect(self._cleanup_map_tool)

        self._build_ui()
        self._refresh_auth_status()

        # Précharge le catalogue CSW en arrière-plan (~30s la première fois
        # d'une session) pendant que l'utilisateur configure son emprise,
        # son produit et ses tables : au moment où un style sera
        # effectivement recherché (après le téléchargement du résultat,
        # généralement plusieurs minutes plus tard), il aura le temps
        # d'être déjà en cache. N'a pas besoin d'être connecté (catalogue
        # public non authentifié).
        prefetch_catalog_async()

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    # ------------------------------------------------------------------
    # Construction de l'interface
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        outer_layout = QVBoxLayout(self)

        # Le contenu (emprise, produit, formulaire de paramètres dynamique,
        # sortie) est de hauteur variable selon le processus sélectionné
        # (ex. le sélecteur de tables peut afficher des dizaines de lignes) :
        # une zone défilante évite que ce contenu ne soit simplement coupé
        # (invisible tant que la fenêtre n'est pas agrandie manuellement).
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_content = QWidget()
        layout = QVBoxLayout(scroll_content)
        scroll_area.setWidget(scroll_content)
        outer_layout.addWidget(scroll_area, stretch=1)

        # -- Bandeau connexion -------------------------------------------------
        auth_layout = QHBoxLayout()
        self.lbl_auth_status = QLabel()
        auth_layout.addWidget(self.lbl_auth_status, stretch=1)
        self.btn_connect = QPushButton(self.tr("Se connecter..."))
        self.btn_connect.clicked.connect(self._open_auth)
        auth_layout.addWidget(self.btn_connect)
        self.btn_doc = QPushButton(self.tr("Documentation"))
        self.btn_doc.clicked.connect(
            partial(QDesktopServices.openUrl, QUrl(__uri_homepage__))
        )
        auth_layout.addWidget(self.btn_doc)
        layout.addLayout(auth_layout)

        # -- Emprise -------------------------------------------------------
        self.grp_extent = QGroupBox(self.tr("Emprise"))
        extent_layout = QVBoxLayout(self.grp_extent)
        self._extent_mode_group = QButtonGroup(self)
        self._extent_mode_group.setExclusive(True)

        bbox_layout = QHBoxLayout()
        self.chk_bbox = QCheckBox(
            self.tr("Rectangle : carte affichée, emprise d'une couche, dessin ou saisie")
            if QgsExtentWidget is not None and self.canvas
            else self.tr("Rectangle dessiné sur la carte")
        )
        self.chk_bbox.setChecked(True)
        self._extent_mode_group.addButton(self.chk_bbox)
        bbox_layout.addWidget(self.chk_bbox)
        self.extent_widget = None
        self.btn_draw_rectangle = None
        self.pnl_bbox = None  # repli : le bouton « Dessiner l'emprise » reste sur la ligne du mode
        if QgsExtentWidget is not None and self.canvas:
            extent_layout.addLayout(bbox_layout)
            # Composant natif de QGIS : boutons « Emprise du canevas », « Calculer depuis une couche »,
            # « Dessiner sur le canevas » et saisie des coordonnées, déjà connus des utilisateurs (mêmes
            # que dans les traitements). Sortie en EPSG:4326, CRS de travail du plugin.
            self.extent_widget = QgsExtentWidget(self, QgsExtentWidget.ExpandedStyle)
            # Sans valeur nulle autorisée, le composant affiche ±1,8e308 (rectangle « nul ») tant
            # qu'aucun rectangle n'est choisi : champs vides à la place.
            self.extent_widget.setNullValueAllowed(True, self.tr("Aucun rectangle"))
            self.extent_widget.setMapCanvas(self.canvas)
            self.extent_widget.setOutputCrs(QgsCoordinateReferenceSystem(DEFAULT_WORKING_CRS))
            self.extent_widget.clear()
            self.extent_widget.extentChanged.connect(self._on_widget_extent_changed)
            self.extent_widget.toggleDialogVisibility.connect(self._toggle_visibility_for_drawing)
            self.pnl_bbox, bbox_body = _mode_panel()
            bbox_body.addWidget(self.extent_widget)
            extent_layout.addWidget(self.pnl_bbox)
        else:
            self.btn_draw_rectangle = QPushButton(self.tr("Dessiner l'emprise"))
            self.btn_draw_rectangle.clicked.connect(self._start_draw_rectangle)
            bbox_layout.addWidget(self.btn_draw_rectangle)
            extent_layout.addLayout(bbox_layout)

        self.chk_admin = QCheckBox(self.tr("Emprise administrative (commune, ou préréglage)"))
        self._extent_mode_group.addButton(self.chk_admin)
        extent_layout.addWidget(self.chk_admin)
        # Contenu de chaque mode dans un panneau : seul celui du mode choisi est déplié.
        self.pnl_admin, admin_body = _mode_panel()
        extent_layout.addWidget(self.pnl_admin)

        self.txt_admin_search = QLineEdit()
        self.txt_admin_search.setPlaceholderText(
            self.tr("Rechercher une commune... (laisser vide pour les préréglages)")
        )
        self.txt_admin_search.setEnabled(False)
        self.txt_admin_search.textChanged.connect(
            lambda: self._admin_search_timer.start()
        )
        admin_body.addWidget(self.txt_admin_search)

        self.list_admin_results = QListWidget()
        self.list_admin_results.setEnabled(False)
        self.list_admin_results.setMaximumHeight(90)
        self.list_admin_results.itemSelectionChanged.connect(self._on_admin_selected)
        admin_body.addWidget(self.list_admin_results)

        self.chk_layer = QCheckBox(self.tr("Couche de polygones du projet"))
        self._extent_mode_group.addButton(self.chk_layer)
        extent_layout.addWidget(self.chk_layer)
        self.pnl_layer, layer_body = _mode_panel()
        extent_layout.addWidget(self.pnl_layer)

        self.cmb_layer = QgsMapLayerComboBox()
        self.cmb_layer.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer)
        self.cmb_layer.setEnabled(False)
        self.cmb_layer.layerChanged.connect(self._on_layer_extent_changed)
        layer_body.addWidget(self.cmb_layer)

        layer_scope_layout = QHBoxLayout()
        self._layer_scope_group = QButtonGroup(self)
        self.rad_layer_all = QRadioButton(self.tr("Toutes les entités"))
        self.rad_layer_all.setChecked(True)
        self.rad_layer_selected = QRadioButton(self.tr("Entités sélectionnées"))
        self._layer_scope_group.addButton(self.rad_layer_all)
        self._layer_scope_group.addButton(self.rad_layer_selected)
        self.rad_layer_all.setEnabled(False)
        self.rad_layer_selected.setEnabled(False)
        self.rad_layer_all.toggled.connect(self._on_layer_extent_changed)
        self.rad_layer_selected.setToolTip(
            self.tr(
                "Sélectionnez les entités avec les outils de sélection de QGIS : cette fenêtre peut "
                "rester ouverte, l'emprise suit la sélection."
            )
        )
        layer_scope_layout.addWidget(self.rad_layer_all)
        layer_scope_layout.addWidget(self.rad_layer_selected)
        layer_scope_layout.addStretch(1)
        layer_body.addLayout(layer_scope_layout)

        self.lbl_extent_value = QLabel(self.tr("Aucune emprise choisie."))
        self.lbl_extent_value.setWordWrap(True)
        extent_layout.addWidget(self.lbl_extent_value)

        self.lbl_dom_warning = QLabel()
        self.lbl_dom_warning.setWordWrap(True)
        self.lbl_dom_warning.setStyleSheet("color: #a33;")
        self.lbl_dom_warning.setVisible(False)
        extent_layout.addWidget(self.lbl_dom_warning)

        fit_layout = QHBoxLayout()
        fit_layout.addWidget(QLabel(self.tr("Contour envoyé au serveur :")))
        self.cmb_fit_mode = QComboBox()
        for mode, label in (
            (FIT_AUTO, self.tr("Automatique (recommandé)")),
            (FIT_PRECISE, self.tr("Contour précis, sans simplification")),
            (FIT_ENVELOPES, self.tr("Rectangles englobants (un par zone)")),
            (FIT_BBOX, self.tr("Rectangle unique (bbox)")),
        ):
            self.cmb_fit_mode.addItem(label, mode)
        self.cmb_fit_mode.setToolTip(
            self.tr(
                "Un contour très détaillé (côtes, archipels) alourdit la requête jusqu'à la "
                "faire refuser par le serveur (HTTP 500 constaté avec la Guadeloupe : 6,8 Mo). "
                "« Automatique » le simplifie, puis le remplace par des rectangles englobants "
                "si besoin. Dans tous les cas l'emprise reste couverte : on peut récupérer "
                "un peu plus de données, pratiquement jamais moins (voir « Découper à l'emprise »)."
            )
        )
        self.cmb_fit_mode.currentIndexChanged.connect(self._on_fit_mode_changed)
        fit_layout.addWidget(self.cmb_fit_mode, 1)
        extent_layout.addLayout(fit_layout)
        self.lbl_fit_note = QLabel()
        self.lbl_fit_note.setWordWrap(True)
        self.lbl_fit_note.setVisible(False)
        extent_layout.addWidget(self.lbl_fit_note)
        self.chk_show_sent = QCheckBox(self.tr("Afficher sur la carte l'emprise envoyée au serveur"))
        self.chk_show_sent.setChecked(True)
        self.chk_show_sent.setToolTip(
            self.tr(
                "Contour orange en pointillés : ce qui part réellement dans le filtre (contour précis, "
                "simplifié, rectangles englobants ou rectangle), pas seulement ce qui a été choisi."
            )
        )
        self.chk_show_sent.toggled.connect(lambda _checked: self._update_sent_band())
        extent_layout.addWidget(self.chk_show_sent)
        self.chk_split_batches = QCheckBox()
        self.chk_split_batches.setVisible(False)
        self.chk_split_batches.setToolTip(
            self.tr(
                "Le contour est recopié dans le filtre de chaque table : avec beaucoup de tables il "
                "faut le simplifier fortement, voire le remplacer par des rectangles. Cette option "
                "répartit les tables en plusieurs extractions lancées l'une après l'autre (le service "
                "n'accepte qu'un job à la fois) : chacune garde un contour fidèle. Un fichier par lot, "
                "dans un sous-dossier « lotN » ; fermer QGIS entre deux lots est possible, la reprise "
                "se fait depuis « Jobs en cours »."
            )
        )
        extent_layout.addWidget(self.chk_split_batches)

        extent_layout.addWidget(QLabel(self.tr("Prédicat(s) géométrique(s) :")))
        predicates_grid = QGridLayout()
        for i, name in enumerate(PREDICATE_SQL):
            checkbox = QCheckBox(name)
            checkbox.setChecked(name in DEFAULT_PREDICATES)
            checkbox.toggled.connect(self._on_predicate_toggled)
            self._predicate_checkboxes[name] = checkbox
            predicates_grid.addWidget(checkbox, i // 4, i % 4)
        extent_layout.addLayout(predicates_grid)

        self.chk_bbox.toggled.connect(self._update_extent_mode)
        self.chk_admin.toggled.connect(self._update_extent_mode)
        self.chk_layer.toggled.connect(self._update_extent_mode)
        # Mode « Rectangle » coché à l'ouverture : les deux autres modes partent repliés.
        self.pnl_admin.setVisible(False)
        self.pnl_layer.setVisible(False)

        layout.addWidget(self.grp_extent)

        # -- Produit ---------------------------------------------------------
        self.grp_process = QGroupBox(self.tr("Produit à extraire"))
        process_layout = QVBoxLayout(self.grp_process)

        self.txt_process_filter = QLineEdit()
        self.txt_process_filter.setPlaceholderText(self.tr("Filtrer (ex. BD TOPO)..."))
        self.txt_process_filter.textChanged.connect(self._filter_processes)
        process_layout.addWidget(self.txt_process_filter)

        self.list_processes = QListWidget()
        self.list_processes.setMaximumHeight(120)
        self.list_processes.itemSelectionChanged.connect(self._on_process_selected)
        process_layout.addWidget(self.list_processes)

        self.params_widget = ProcessParamsWidget()
        self.params_widget.changed.connect(self._validate)
        process_layout.addWidget(self.params_widget)

        self.lbl_params_status = QLabel()
        self.lbl_params_status.setWordWrap(True)
        self.lbl_params_status.setStyleSheet("color: #a33;")
        process_layout.addWidget(self.lbl_params_status)

        layout.addWidget(self.grp_process)

        # -- Sortie -----------------------------------------------------------
        self.grp_output = QGroupBox(self.tr("Résultat"))
        output_layout = QVBoxLayout(self.grp_output)

        self.chk_add_to_project = QCheckBox(self.tr("Ajouter le résultat au projet"))
        self.chk_add_to_project.setChecked(True)
        output_layout.addWidget(self.chk_add_to_project)

        folder_layout = QHBoxLayout()
        folder_layout.addWidget(QLabel(self.tr("Dossier de sortie :")))
        self.txt_output_folder = QLineEdit()
        self.txt_output_folder.setPlaceholderText(
            self.tr("Par défaut : dossier temporaire du système")
        )
        folder_layout.addWidget(self.txt_output_folder, stretch=1)
        self.btn_output_folder = QPushButton("...")
        self.btn_output_folder.setMaximumWidth(30)
        self.btn_output_folder.clicked.connect(self._select_output_folder)
        folder_layout.addWidget(self.btn_output_folder)
        output_layout.addLayout(folder_layout)

        comment_layout = QHBoxLayout()
        comment_layout.addWidget(QLabel(self.tr("Commentaire (optionnel) :")))
        self.txt_comment = QLineEdit()
        self.txt_comment.setPlaceholderText(
            self.tr("Pour retrouver ce job plus facilement dans « Jobs en cours »")
        )
        comment_layout.addWidget(self.txt_comment, stretch=1)
        output_layout.addLayout(comment_layout)

        gpkg_name_layout = QHBoxLayout()
        gpkg_name_layout.addWidget(QLabel(self.tr("Nom du GeoPackage (optionnel) :")))
        self.txt_gpkg_name = QLineEdit()
        self.txt_gpkg_name.setPlaceholderText(
            self.tr("Par défaut : nom donné par le serveur (ex. data.gpkg)")
        )
        gpkg_name_layout.addWidget(self.txt_gpkg_name, stretch=1)
        output_layout.addLayout(gpkg_name_layout)

        self.chk_clip_to_extent = QCheckBox(
            self.tr("Découper les couches à l'emprise après téléchargement")
        )
        self.chk_clip_to_extent.setToolTip(
            self.tr(
                "Aucun prédicat géométrique ne modifie la géométrie des entités "
                "(ils ne font que sélectionner lesquelles inclure) : le serveur ne "
                "propose pas non plus de découpage (ST_Intersection) — testé et "
                "refusé côté API. Cette option effectue le découpage après coup, "
                "dans QGIS, sur les couches téléchargées. Les couches découpées sont "
                "enregistrées dans un fichier « …_decoupe.gpkg », à côté du fichier "
                "téléchargé qui reste entier."
            )
        )
        output_layout.addWidget(self.chk_clip_to_extent)

        layout.addWidget(self.grp_output)

        # -- Résumé, toujours visible au-dessus des boutons -------------------------
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setFrameShape(QFrame.Shape.StyledPanel)
        self.lbl_summary.setContentsMargins(6, 4, 6, 4)
        self.lbl_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer_layout.addWidget(self.lbl_summary)
        self.txt_output_folder.textChanged.connect(lambda _text: self._update_summary())
        self.chk_add_to_project.toggled.connect(lambda _checked: self._update_summary())
        self.chk_split_batches.toggled.connect(lambda _checked: self._update_summary())

        # -- Boutons -----------------------------------------------------------
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        # Hors de la zone défilante : toujours visible, sans avoir à faire
        # défiler jusqu'en bas.
        outer_layout.addWidget(self.button_box)

        self._set_content_enabled(False)

    # ------------------------------------------------------------------
    # Authentification
    # ------------------------------------------------------------------
    def _open_auth(self) -> None:
        dlg = AuthenticationDialog(self)
        if dlg.exec():
            self._refresh_auth_status()

    def _refresh_auth_status(self) -> None:
        settings = self.plg_settings_mngr.get_plg_settings()
        auth_id = self.plg_settings_mngr.connected_auth_id()
        connected = bool(auth_id)
        if connected:
            self.lbl_auth_status.setText(self.tr("Connecté à la Géoplateforme."))
            self.btn_connect.setText(self.tr("Changer de compte..."))
            self.client = ExtractionApiClient(
                authcfg=auth_id, api_base=settings.api_base
            )
            self._load_processes()
        else:
            self.lbl_auth_status.setText(
                self.tr("Non connecté : connectez-vous pour lister les produits disponibles.")
            )
            self.btn_connect.setText(self.tr("Se connecter..."))
            self.client = None

        self._set_content_enabled(connected)
        self._validate()

        if not connected:
            self.txt_output_folder.setText("")
        elif not self.txt_output_folder.text():
            self.txt_output_folder.setText(settings.last_output_dir or "")

    def _set_content_enabled(self, enabled: bool) -> None:
        self.grp_extent.setEnabled(enabled)
        self.grp_process.setEnabled(enabled)
        self.grp_output.setEnabled(enabled)

    # ------------------------------------------------------------------
    # Emprise : BBox
    # ------------------------------------------------------------------
    def _update_extent_mode(self) -> None:
        bbox_mode = self.chk_bbox.isChecked()
        admin_mode = self.chk_admin.isChecked()
        layer_mode = self.chk_layer.isChecked()
        if self.extent_widget is not None:
            self.extent_widget.setEnabled(bbox_mode)
        if self.btn_draw_rectangle is not None:
            self.btn_draw_rectangle.setEnabled(bbox_mode)
        self.txt_admin_search.setEnabled(admin_mode)
        self.list_admin_results.setEnabled(admin_mode)
        self.cmb_layer.setEnabled(layer_mode)
        self.rad_layer_all.setEnabled(layer_mode)
        self.rad_layer_selected.setEnabled(layer_mode)
        # Seul le mode choisi est déplié : les deux autres se réduisent à leur case.
        if self.pnl_bbox is not None:
            self.pnl_bbox.setVisible(bbox_mode)
        self.pnl_admin.setVisible(admin_mode)
        self.pnl_layer.setVisible(layer_mode)
        if admin_mode and not self.txt_admin_search.text().strip():
            self._populate_admin_presets()
        self._refresh_extent_for_mode()

    def _refresh_extent_for_mode(self) -> None:
        """Recalcule l'emprise d'après le mode actif : changer de mode ne doit jamais laisser
        l'emprise de l'ancien mode en place (elle partirait dans le filtre sans être visible)."""
        if self.chk_layer.isChecked():
            self._on_layer_extent_changed()
            return
        self._unwatch_layer_selection()
        if self.chk_admin.isChecked():
            if self.list_admin_results.selectedItems():
                self._on_admin_selected()
                return
            self._set_extent(None, None, "")
            return
        rectangle = self._widget_rectangle()
        self._set_extent(rectangle, None, self.tr("rectangle") if rectangle is not None else "")

    def _set_extent(self, rectangle, geometry, source_text: str, admin_result=None) -> None:
        self.current_extent = rectangle
        self.current_extent_geometry = geometry
        self._current_admin_result = admin_result
        self._extent_source_text = source_text
        self._update_extent_label()
        self._update_dom_coverage_warning()
        self._validate()

    def _widget_rectangle(self) -> QgsRectangle | None:
        """Rectangle du mode « Rectangle » en EPSG:4326, ou None s'il n'est pas encore choisi."""
        if self.extent_widget is not None:
            if not self.extent_widget.isValid():
                return None
            rectangle = self.extent_widget.outputExtent()
            if rectangle.isNull() or rectangle.isEmpty() or rectangle.width() <= 0 or rectangle.height() <= 0:
                return None
            return QgsRectangle(rectangle)
        return self._drawn_rectangle

    def _on_widget_extent_changed(self, *_args) -> None:
        if not self.chk_bbox.isChecked():
            self.chk_bbox.setChecked(True)  # déclenche _update_extent_mode
            return
        self._refresh_extent_for_mode()

    def _toggle_visibility_for_drawing(self, visible: bool) -> None:
        """« Dessiner sur le canevas » du composant d'emprise : la fenêtre s'efface le temps du dessin."""
        if visible:
            self.showNormal()
            self.activateWindow()
        else:
            self.showMinimized()
            if self.iface:
                self.iface.mainWindow().activateWindow()

    def _start_draw_rectangle(self) -> None:
        if not self.rectangle_tool:
            return
        self.showMinimized()
        self.iface.mainWindow().activateWindow()
        self.canvas.setMapTool(self.rectangle_tool)

    def _on_rectangle_drawn(self) -> None:
        self.showNormal()
        self.activateWindow()
        # Sans ça, l'outil de dessin reste l'outil actif du canevas
        # indéfiniment : tout clic ultérieur sur la carte (y compris après
        # la fermeture du dialogue) redéclenche un dessin de rectangle au
        # lieu du comportement normal de QGIS (constaté en conditions
        # réelles : le curseur restait "bloqué" en mode dessin d'emprise).
        if self.canvas and self.canvas.mapTool() is self.rectangle_tool:
            self.canvas.unsetMapTool(self.rectangle_tool)
        self._drawn_rectangle = self.rectangle_tool.new_extent
        self._refresh_extent_for_mode()

    def _update_extent_label(self) -> None:
        if not self.current_extent:
            self.lbl_extent_value.setText(self.tr("Aucune emprise choisie."))
            return
        rect = self.current_extent
        # Ce résumé est toujours la simple bounding box, même quand l'emprise
        # a un contour précis (administrative ou couche du projet) : le
        # préciser évite de laisser croire, à tort, que seul ce rectangle
        # sera envoyé au serveur — le filtre spatial utilise le vrai contour
        # (`current_extent_geometry`, `ST_GeomFromText`) dès qu'il est
        # disponible, cf. `_apply_extent_to_params` et `get_value` dans
        # `wdg_relations_builder.py`. Seule une BBox dessinée à la main n'a
        # pas de contour propre : la bounding box affichée EST alors
        # l'emprise réellement utilisée (`ST_MakeEnvelope`).
        text = self.tr("Emprise ({crs}) : {xmin:.4f}, {ymin:.4f} → {xmax:.4f}, {ymax:.4f}").format(
            crs=DEFAULT_WORKING_CRS,
            xmin=rect.xMinimum(),
            ymin=rect.yMinimum(),
            xmax=rect.xMaximum(),
            ymax=rect.yMaximum(),
        )
        if self.current_extent_geometry is not None:
            text += self.tr(
                " (rectangle englobant affiché à titre indicatif ; le filtre envoyé au "
                "serveur utilise le contour, simplifié ou remplacé par des rectangles "
                "s'il est trop lourd)"
            )
        self.lbl_extent_value.setText(text)
        # La transmission au formulaire de paramètres (reprojetée dans la
        # projection de sortie choisie) est centralisée dans `_validate()`,
        # appelée juste après par tous les appelants de cette méthode.

    # ------------------------------------------------------------------
    # Emprise : couche du projet
    # ------------------------------------------------------------------
    def _on_layer_extent_changed(self, *_args) -> None:
        if not self.chk_layer.isChecked():
            return
        self._watch_layer_selection()
        layer = self.cmb_layer.currentLayer()
        if layer is None:
            self._set_extent(None, None, "")
            return

        use_selected = self.rad_layer_selected.isChecked()
        features = list(layer.getSelectedFeatures()) if use_selected else list(layer.getFeatures())
        geometries = [f.geometry() for f in features if f.hasGeometry()]

        if not geometries:
            self._set_extent(None, None, "")
            self.lbl_extent_value.setText(
                self.tr(
                    "Aucune entité sélectionnée dans « {} » : sélectionnez-en avec les outils de "
                    "sélection de QGIS (cette fenêtre peut rester ouverte, l'emprise suit la sélection)."
                ).format(layer.name())
                if use_selected
                else self.tr("La couche « {} » ne contient aucune géométrie.").format(layer.name())
            )
            return

        merged = QgsGeometry.unaryUnion(geometries)
        if merged is None or merged.isNull() or merged.isEmpty():
            # Repli si l'union topologique échoue (ex. géométries invalides) :
            # simple collecte, sans fusion des contours partagés.
            merged = QgsGeometry.collectGeometry(geometries)

        working_crs = QgsCoordinateReferenceSystem(DEFAULT_WORKING_CRS)
        layer_crs = layer.crs()
        if layer_crs.isValid() and layer_crs != working_crs:
            transform = QgsCoordinateTransform(layer_crs, working_crs, QgsProject.instance())
            merged.transform(transform)

        count = len(geometries)
        source = (
            self.tr("couche « {} » ({} entité(s) sélectionnée(s))") if use_selected else self.tr("couche « {} » ({} entité(s))")
        ).format(layer.name(), count)
        self._set_extent(merged.boundingBox(), merged, source)

    def _watch_layer_selection(self) -> None:
        """Mode « Entités sélectionnées » : l'emprise suit la sélection faite dans QGIS (fenêtre non
        modale), sans avoir à rebasculer un bouton."""
        layer = (
            self.cmb_layer.currentLayer()
            if self.chk_layer.isChecked() and self.rad_layer_selected.isChecked()
            else None
        )
        if layer is self._watched_layer:
            return
        self._unwatch_layer_selection()
        if layer is not None:
            layer.selectionChanged.connect(self._on_watched_selection_changed)
            layer.willBeDeleted.connect(self._unwatch_layer_selection)
            self._watched_layer = layer

    def _unwatch_layer_selection(self, *_args) -> None:
        layer, self._watched_layer = self._watched_layer, None
        if layer is None:
            return
        for signal, slot in (
            (layer.selectionChanged, self._on_watched_selection_changed),
            (layer.willBeDeleted, self._unwatch_layer_selection),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def _on_watched_selection_changed(self, *_args) -> None:
        # Regroupe les changements rapprochés (sélection au rectangle, Ctrl+clic successifs).
        self._selection_timer.start()

    # ------------------------------------------------------------------
    # Prédicats géométriques
    # ------------------------------------------------------------------
    def _checked_predicates(self) -> list[str]:
        checked = [name for name, cb in self._predicate_checkboxes.items() if cb.isChecked()]
        return checked or list(DEFAULT_PREDICATES)

    def _on_fit_mode_changed(self, _index: int = 0) -> None:
        self.params_widget.set_fit_mode(self.cmb_fit_mode.currentData())
        self._validate()

    def _update_fit_note(self) -> None:
        text = self.params_widget.extent_fit_description()
        note = self.params_widget.predicates_note()
        lines = [self.tr("Filtre envoyé : {}").format(text)] if text else []
        if note:
            lines.append(note)
        self.lbl_fit_note.setText("\n".join(lines))
        self.lbl_fit_note.setVisible(bool(lines))

        batches = self.params_widget.suggest_batches()
        self._suggested_batches = batches
        if batches:
            sizes = sorted({len(b) for b in batches})
            self.chk_split_batches.setText(
                self.tr(
                    "Découper en {n} extractions successives ({size} tables chacune environ) "
                    "pour garder un contour fidèle"
                ).format(n=len(batches), size=sizes[-1])
            )
        self.chk_split_batches.setVisible(bool(batches))
        if not batches:
            self.chk_split_batches.setChecked(False)

    def _on_predicate_toggled(self, _checked: bool = False) -> None:
        # Empêche de tout décocher : au moins un prédicat actif en permanence
        # (sans quoi `relations` n'aurait aucun filtre spatial du tout).
        if not any(cb.isChecked() for cb in self._predicate_checkboxes.values()):
            default_cb = self._predicate_checkboxes.get(DEFAULT_PREDICATES[0])
            if default_cb is not None:
                default_cb.blockSignals(True)
                default_cb.setChecked(True)
                default_cb.blockSignals(False)
        self._validate()

    # ------------------------------------------------------------------
    # Reprojection de l'emprise dans la SRID native de la donnée stockée
    # ------------------------------------------------------------------
    def _apply_extent_to_params(self) -> None:
        """Pousse l'emprise et les prédicats courants vers le formulaire de
        paramètres, en reprojetant l'emprise dans la SRID **native de la
        donnée stockée** (`StoredDataDescription.srs`) plutôt que dans la
        projection de sortie choisie par l'utilisateur (champ `srs` du
        processus).

        Ces deux projections sont indépendantes côté API : `filters` est une
        clause WHERE PostGIS évaluée directement contre la colonne géométrie
        de la table source (dans sa SRID de stockage réelle), tandis que
        `srs` ne fait que reprojeter le résultat téléchargé — aucune
        reprojection serveur du filtre n'a jamais lieu, contrairement à ce
        qui avait été supposé initialement. Envoyer le filtre dans la
        projection de sortie choisie (si elle diffère de la SRID de
        stockage) fait échouer silencieusement le filtre spatial (0 entité
        renvoyée, sans erreur) : constaté en conditions réelles avec une
        donnée native EPSG:4326 et une sortie demandée en EPSG:2154."""
        stored_srs = (
            self.selected_stored_data.srs
            if self.selected_stored_data and self.selected_stored_data.srs
            else DEFAULT_WORKING_CRS
        )
        target_srs = stored_srs
        rectangle = self.current_extent
        geometry = self.current_extent_geometry

        if rectangle is not None and target_srs != DEFAULT_WORKING_CRS:
            working_crs = QgsCoordinateReferenceSystem(DEFAULT_WORKING_CRS)
            target_crs = QgsCoordinateReferenceSystem(target_srs)
            if target_crs.isValid() and working_crs != target_crs:
                transform = QgsCoordinateTransform(working_crs, target_crs, QgsProject.instance())
                try:
                    rectangle = transform.transformBoundingBox(rectangle)
                    if geometry is not None:
                        geometry = QgsGeometry(geometry)  # copie : ne pas modifier l'original en 4326
                        geometry.transform(transform)
                except Exception as exc:  # noqa: BLE001 - reprojection best-effort
                    self.log(
                        message=f"Reprojection de l'emprise vers {target_srs} échouée : {exc}",
                        log_level=Qgis.MessageLevel.Warning,
                    )
                    rectangle, geometry = self.current_extent, self.current_extent_geometry
                    target_srs = DEFAULT_WORKING_CRS

        self.params_widget.set_extent(
            rectangle, target_srs if rectangle is not None else DEFAULT_WORKING_CRS, geometry=geometry
        )
        self.params_widget.set_predicates(self._checked_predicates())

    # ------------------------------------------------------------------
    # Emprise : administrative
    # ------------------------------------------------------------------
    def _populate_admin_presets(self) -> None:
        """Remplit la liste avec des préréglages pratiques (France
        métropolitaine, chaque DOM) — aucun appel réseau, affiché tant que
        le champ de recherche est vide. Voir `core/admin_boundary.py` pour
        pourquoi ce sont des rectangles englobants plutôt que des contours
        précis (l'API utilisée ne fournit plus le contour des départements
        ni des régions)."""
        self.list_admin_results.clear()
        for result in preset_results():
            item = QListWidgetItem(result.label)
            item.setData(Qt.ItemDataRole.UserRole, result)
            self.list_admin_results.addItem(item)

    def _search_admin(self) -> None:
        text = self.txt_admin_search.text().strip()
        if not text:
            self._populate_admin_presets()
            return
        self.list_admin_results.clear()
        if len(text) < 2:
            return
        try:
            results = AdminBoundaryClient().search(text)
        except AdminBoundaryNotFoundError:
            item = QListWidgetItem(self.tr("Aucun résultat."))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_admin_results.addItem(item)
            return
        except ConnectionError as exc:
            self.log(
                message=f"Erreur lors de la recherche administrative : {exc}",
                log_level=Qgis.MessageLevel.Warning,
            )
            return

        for result in results:
            item = QListWidgetItem(result.label)
            item.setData(Qt.ItemDataRole.UserRole, result)
            self.list_admin_results.addItem(item)

    def _on_admin_selected(self) -> None:
        items = self.list_admin_results.selectedItems()
        if not items:
            return
        result = items[0].data(Qt.ItemDataRole.UserRole)
        if result is None:
            return
        # Conserve le contour réel (pas seulement sa bbox) : permet un filtre
        # spatial `ST_GeomFromText` fidèle à l'emprise administrative, plutôt
        # qu'un simple rectangle englobant.
        self._set_extent(result.geometry.boundingBox(), result.geometry, result.label, admin_result=result)
        self._zoom_canvas_to_current_extent()

    def _zoom_canvas_to_current_extent(self) -> None:
        """Zoome la carte sur l'emprise choisie, en arrière-plan (le focus
        reste sur ce dialogue) : un repère visuel immédiat sur l'entité
        trouvée, sans avoir à fermer ou déplacer la fenêtre pour vérifier
        qu'il s'agit bien de la bonne (utile en particulier pour les
        homonymes, ou simplement pour confirmer un préréglage DOM/métropole).
        Best-effort : une reprojection échouée ne bloque jamais la sélection
        elle-même, seul le zoom est alors sauté."""
        if not self.canvas or self.current_extent is None:
            return
        working_crs = QgsCoordinateReferenceSystem(DEFAULT_WORKING_CRS)
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        rect = QgsRectangle(self.current_extent)  # toujours en EPSG:4326 à ce stade
        if canvas_crs.isValid() and canvas_crs != working_crs:
            # Une projection définie seulement pour la métropole (ex. Lambert-93)
            # extrapole silencieusement des coordonnées absurdes pour une
            # emprise hors de sa zone de validité (constaté en conditions
            # réelles : un préréglage DOM avec un canevas en EPSG:2154). Skip
            # plutôt que d'envoyer le canevas dans le vide si l'emprise choisie
            # ne recoupe même pas la zone de validité (en EPSG:4326) de la
            # projection courante du canevas.
            crs_bounds = canvas_crs.bounds()
            if not crs_bounds.isEmpty() and not crs_bounds.intersects(rect):
                self.log(
                    message=(
                        f"Zoom sur l'emprise choisie ignoré : hors de la zone de "
                        f"validité de la projection du canevas ({canvas_crs.authid()})."
                    ),
                    log_level=Qgis.MessageLevel.Info,
                )
                return
            try:
                transform = QgsCoordinateTransform(working_crs, canvas_crs, QgsProject.instance())
                rect = transform.transformBoundingBox(rect)
            except Exception as exc:  # noqa: BLE001 - zoom best-effort
                self.log(
                    message=f"Zoom sur l'emprise choisie échoué (reprojection) : {exc}",
                    log_level=Qgis.MessageLevel.Warning,
                )
                return
        rect.scale(1.15)  # petite marge : l'entité ne touche pas les bords
        self.canvas.setExtent(rect)
        self.canvas.refresh()

    def _update_dom_coverage_warning(self) -> None:
        """Avertit si l'emprise actuelle est un DOM (préréglage ou commune
        d'un DOM trouvée par recherche) et que le titre du produit choisi
        indique explicitement ne pas couvrir les DOM (ex. « France entière
        (hors DOM) », observé sur BDFORET®).

        Reste muet si le titre ne dit rien sur les DOM dans un sens ou
        l'autre (ex. GPU_EXTRACTION, dont la couverture dépend en réalité de
        la commune) : l'absence de mention n'est pas une preuve d'absence de
        donnée, seule la mention explicite « hors DOM » l'est. Pas d'API
        dédiée pour vérifier la disponibilité réelle par territoire — ce
        n'est qu'une heuristique basée sur une convention de nommage
        observée sur les produits actuels, pas une garantie.
        """
        is_dom = (
            self._current_admin_result is not None
            and self._current_admin_result.code in DOM_DEPARTMENT_CODES
        )
        title = (self.selected_process.title if self.selected_process else "") or ""
        if is_dom and "hors dom" in title.lower():
            self.lbl_dom_warning.setText(
                self.tr(
                    "⚠ Le produit choisi indique ne pas couvrir les DOM "
                    "(titre : « {} ») : aucune donnée n'est probablement "
                    "disponible sur ce territoire pour ce produit."
                ).format(title)
            )
            self.lbl_dom_warning.setVisible(True)
        else:
            self.lbl_dom_warning.setVisible(False)

    # ------------------------------------------------------------------
    # Produits (processus)
    # ------------------------------------------------------------------
    def _load_processes(self) -> None:
        if not self.client:
            return
        try:
            self._all_processes = self.client.list_processes(page=1, limit=200)
        except (ApiRequestError, ConnectionError) as exc:
            message = self.tr("Impossible de récupérer la liste des produits disponibles.")
            if isinstance(exc, ApiRequestError):
                ApiErrorDialog(
                    self.tr("Erreur"),
                    message,
                    method=exc.method,
                    url=exc.url,
                    status_code=exc.status_code,
                    response_body=exc.body,
                    parent=self,
                ).exec()
            else:
                QMessageBox.critical(self, self.tr("Erreur"), f"{message}\n{exc}")
            self._all_processes = []

        def sort_key(process):
            title_lower = (process.title or process.id).lower()
            is_bdtopo = any(hint in title_lower for hint in _BDTOPO_HINTS)
            return (0 if is_bdtopo else 1, title_lower)

        self._all_processes.sort(key=sort_key)
        self._populate_process_list(self._all_processes)

    def _populate_process_list(self, processes) -> None:
        self.list_processes.clear()
        for process in processes:
            item = QListWidgetItem(process.title or process.id)
            item.setData(Qt.ItemDataRole.UserRole, process)
            item.setToolTip(process.description)
            self.list_processes.addItem(item)

    def _filter_processes(self, text: str) -> None:
        text = text.strip().lower()
        if not text:
            self._populate_process_list(self._all_processes)
            return
        filtered = [
            p
            for p in self._all_processes
            if text in (p.title or "").lower()
            or text in p.id.lower()
            or text in (p.description or "").lower()
        ]
        self._populate_process_list(filtered)

    def _on_process_selected(self) -> None:
        items = self.list_processes.selectedItems()
        if not items or not self.client:
            self.selected_process = None
            self.selected_process_details = None
            self.selected_stored_data = None
            self.params_widget.set_process(None)
            self._update_dom_coverage_warning()
            self._validate()
            return

        process = items[0].data(Qt.ItemDataRole.UserRole)
        self.selected_process = process
        try:
            self.selected_process_details = self.client.get_process(process.id)
        except (ApiRequestError, ConnectionError) as exc:
            QMessageBox.warning(
                self,
                self.tr("Avertissement"),
                self.tr(
                    "Impossible de récupérer le détail du produit « {} » : {}\n"
                    "Le formulaire de paramètres restera vide (utilisez l'édition avancée)."
                ).format(process.title, exc),
            )
            self.selected_process_details = None

        self.params_widget.set_process(self.selected_process_details)
        # L'emprise (reprojetée si besoin) et les prédicats sont poussés au
        # formulaire fraîchement reconstruit via `_validate()` ci-dessous.

        described_by_url = (
            self.selected_process_details.described_by_url
            if self.selected_process_details
            else None
        )
        self.selected_stored_data = None
        if described_by_url:
            try:
                self.selected_stored_data = StoredDataClient(authcfg=self.client.authcfg).get(
                    described_by_url
                )
                self.params_widget.set_stored_data(self.selected_stored_data)
            except (ApiRequestError, ConnectionError) as exc:
                self.log(
                    message=f"Impossible de récupérer la description de la donnée "
                    f"stockée ({described_by_url}) : {exc}",
                    log_level=Qgis.MessageLevel.Warning,
                )
                self.params_widget.set_stored_data(None)
        else:
            self.params_widget.set_stored_data(None)

        self._update_dom_coverage_warning()
        self._validate()

    # ------------------------------------------------------------------
    # Nettoyage
    # ------------------------------------------------------------------
    def _cleanup_map_tool(self, _result: int = None) -> None:
        self._unwatch_layer_selection()
        self._remove_sent_band()
        if not self.rectangle_tool:
            return
        if self.canvas and self.canvas.mapTool() is self.rectangle_tool:
            self.canvas.unsetMapTool(self.rectangle_tool)
        self.rectangle_tool.clear()

    # ------------------------------------------------------------------
    # Emprise envoyée, dessinée sur la carte
    # ------------------------------------------------------------------
    def _update_sent_band(self) -> None:
        """Dessine (contour orange en pointillés) l'emprise qui part réellement dans le filtre : contour
        précis, simplifié, rectangles englobants ou rectangle — dans la projection du canevas."""
        if not self.canvas:
            return
        sent = None
        if self.chk_show_sent.isChecked() and self.current_extent is not None:
            sent = self.params_widget.sent_geometry()
            if sent is None:  # pas encore de produit : l'emprise choisie
                geometry = self.current_extent_geometry or QgsGeometry.fromRect(self.current_extent)
                sent = (QgsGeometry(geometry), 4326)
        if sent is None:
            self._remove_sent_band()
            return
        geometry, srid = sent
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        key = (srid, canvas_crs.authid(), hash(bytes(geometry.asWkb())))
        if key == self._sent_key and self._sent_band is not None:
            return
        source_crs = QgsCoordinateReferenceSystem(f"EPSG:{srid}")
        if source_crs.isValid() and canvas_crs.isValid() and source_crs != canvas_crs:
            try:
                geometry.transform(QgsCoordinateTransform(source_crs, canvas_crs, QgsProject.instance()))
            except Exception as exc:  # noqa: BLE001 - affichage best-effort
                self.log(message=f"Affichage de l'emprise envoyée impossible : {exc}", log_level=Qgis.MessageLevel.Info)
                self._remove_sent_band()
                return
        if self._sent_band is None:
            self._sent_band = QgsRubberBand(self.canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
            self._sent_band.setStrokeColor(QColor(230, 120, 0))
            self._sent_band.setFillColor(QColor(230, 120, 0, 35))
            self._sent_band.setWidth(2)
            self._sent_band.setLineStyle(Qt.PenStyle.DashLine)
        self._sent_band.setToGeometry(geometry, None)
        self._sent_key = key

    def _remove_sent_band(self) -> None:
        self._sent_key = None
        if self._sent_band is None:
            return
        self._sent_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        if self.canvas:
            self.canvas.scene().removeItem(self._sent_band)
        self._sent_band = None

    # ------------------------------------------------------------------
    # Résumé de l'extraction
    # ------------------------------------------------------------------
    def _update_summary(self) -> None:
        """Une ligne au-dessus des boutons : ce qui va réellement être demandé."""
        parts = [self._extent_source_text or self.tr("aucune emprise")]
        parts.append(self.selected_process.title if self.selected_process else self.tr("aucun produit"))
        info = self.params_widget.summary_info()
        if info["advanced"]:
            parts.append(self.tr("requête JSON éditée à la main"))
        elif self.selected_process is not None:
            tables = self.tr("{} table(s)").format(info["tables"])
            extras = []
            if info["filtered"]:
                extras.append(self.tr("{} filtrée(s)").format(info["filtered"]))
            if info["reduced"]:
                extras.append(self.tr("{} à colonnes choisies").format(info["reduced"]))
            parts.append(tables + (f" ({', '.join(extras)})" if extras else ""))
        for key in ("format", "srs"):
            if info[key]:
                parts.append(info[key])
        if self._suggested_batches and self.chk_split_batches.isChecked():
            parts.append(self.tr("en {} lots successifs").format(len(self._suggested_batches)))
        folder = self.txt_output_folder.text().strip()
        destination = folder or self.tr("dossier temporaire du système")
        if self.chk_add_to_project.isChecked():
            destination += self.tr(", puis ajout au projet")
        parts.append(self.tr("→ {}").format(destination))
        self.lbl_summary.setText(self.tr("Extraction : {}").format(" · ".join(parts)))

    # ------------------------------------------------------------------
    # Sortie
    # ------------------------------------------------------------------
    def _select_output_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, self.tr("Choisir un dossier de sortie"), self.txt_output_folder.text()
        )
        if directory:
            self.txt_output_folder.setText(directory)

    # ------------------------------------------------------------------
    # Validation / soumission
    # ------------------------------------------------------------------
    def _validate(self) -> None:
        # Point central : rejoué à chaque changement pertinent (emprise,
        # prédicats, processus sélectionné, projection de sortie choisie dans
        # le formulaire) pour que le filtre spatial envoyé reste à jour.
        self._apply_extent_to_params()
        self._update_fit_note()

        ok = bool(self.client) and self.current_extent is not None and self.selected_process is not None

        params_message = ""
        if ok:
            params_ready, params_message = self.params_widget.is_ready()
            ok = ok and params_ready
        self.lbl_params_status.setText(params_message)

        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
        self._update_sent_band()
        self._update_summary()

    def _on_accept(self) -> None:
        # Extraction découpée en lots de tables : le premier part maintenant, les suivants quand
        # le précédent est terminé (un seul job à la fois côté service).
        batch_groups = (
            list(self._suggested_batches)
            if self.chk_split_batches.isVisible() and self.chk_split_batches.isChecked()
            else []
        )
        try:
            if batch_groups:
                bodies = [self.params_widget.get_body_for_tables(names) for names in batch_groups]
                body, remaining_bodies = bodies[0], bodies[1:]
            else:
                body, remaining_bodies = self.params_widget.get_body(), []
        except ValueError as exc:
            QMessageBox.warning(self, self.tr("Paramètres invalides"), str(exc))
            return

        output_dir = self.txt_output_folder.text().strip() or None
        if output_dir:
            try:
                os.makedirs(output_dir, exist_ok=True)
            except OSError as exc:
                QMessageBox.critical(
                    self,
                    self.tr("Erreur"),
                    self.tr("Impossible d'utiliser le dossier de sortie :\n{}").format(exc),
                )
                return

        # Le commentaire devient aussi le nom du job côté service.
        job_name = self.txt_comment.text().strip()
        if job_name and remaining_bodies:
            job_name += f" (lot 1/{len(remaining_bodies) + 1})"
        try:
            job = submit_job(self.client, self.selected_process.id, body, job_name)
        except (ApiRequestError, ConnectionError) as exc:
            message = self.tr("Le lancement de l'extraction a échoué.")
            # Conseil selon le code HTTP, dont la piste « fusion » pour un HTTP 500 (constaté en
            # conditions réelles, BD TOPO® 59 tables, fusion activée) : core/api_errors.py, même
            # règle que l'interface web. La requête part toujours telle que configurée.
            relations = body.get("inputs", {}).get("relations")
            if isinstance(exc, ApiRequestError):
                hint = error_hint(
                    exc.status_code,
                    merge=body.get("inputs", {}).get("append") is True,
                    tables=len(relations) if isinstance(relations, dict) else 0,
                )
                if hint:
                    message += "\n\n" + hint
            if isinstance(exc, ApiRequestError):
                ApiErrorDialog(
                    self.tr("Erreur"),
                    message,
                    method=exc.method,
                    url=exc.url,
                    request_body=body,
                    status_code=exc.status_code,
                    response_body=exc.body,
                    parent=self,
                ).exec()
            else:
                QMessageBox.critical(self, self.tr("Erreur"), f"{message}\n{exc}")
            return

        settings = self.plg_settings_mngr.get_plg_settings()
        settings.last_output_dir = output_dir or ""
        self.plg_settings_mngr.save_from_object(settings)

        product_name = (
            self.selected_stored_data.name
            if self.selected_stored_data
            else (self.selected_process.title if self.selected_process else "")
        )

        # Nombre de tables sélectionnées dans le formulaire, pour le rapport
        # de génération affiché après téléchargement (comparaison avec le
        # nombre de couches réellement livrées par le serveur). N'a de sens
        # que pour les processus exposant le sélecteur de tables (`relations`).
        relations_value = body.get("inputs", {}).get("relations")
        requested_tables = len(relations_value) if isinstance(relations_value, dict) else 0

        gpkg_name = self.txt_gpkg_name.text().strip()
        batch_options = None
        if remaining_bodies:
            from gpf_extraction.gui.batch_runner import batch_gpkg_name, batch_output_dir

            batch_options = {
                "output_dir": output_dir or "",
                "gpkg_name": gpkg_name,
            }
            output_dir = batch_output_dir(batch_options, 1)
            gpkg_name = batch_gpkg_name(batch_options, 1)
            product_name = f"{product_name} (lot 1/{len(remaining_bodies) + 1})"
        clip_to_extent = self.chk_clip_to_extent.isChecked()
        # Toujours en EPSG:4326 (CRS de travail interne, cf. DEFAULT_WORKING_CRS) —
        # indépendant de la projection de sortie éventuellement choisie pour
        # l'extraction elle-même : le découpage reprojette à la volée vers le
        # CRS de chaque couche téléchargée au moment de l'appliquer.
        extent_geometry = self.current_extent_geometry or (
            QgsGeometry.fromRect(self.current_extent) if self.current_extent else None
        )
        extent_wkt = extent_geometry.asWkt() if extent_geometry else ""

        JobRegistry.add_job(
            TrackedJob(
                job_id=job.job_id,
                process_id=self.selected_process.id,
                process_title=self.selected_process.title,
                product_name=product_name,
                output_dir=output_dir or "",
                comment=self.txt_comment.text().strip(),
                requested_tables=requested_tables,
                gpkg_name=gpkg_name,
                clip_to_extent=clip_to_extent,
                extent_wkt=extent_wkt,
                extent_crs=DEFAULT_WORKING_CRS,
                last_known_status=job.status,
            )
        )

        # Non-bloquant : le suivi continue en arrière-plan (fenêtre indépendante,
        # cf. dlg_job_monitor.py), le job restant par ailleurs retrouvable via
        # le menu « Jobs en cours » même si cette fenêtre-ci ou QGIS ferment.
        monitor = JobMonitorDialog(
            client=self.client,
            job=job,
            output_dir=output_dir,
            add_to_project=self.chk_add_to_project.isChecked(),
            project=self.project,
            poll_interval_seconds=settings.status_check_sleep,
            product_name=product_name,
            requested_tables=requested_tables,
            gpkg_name=gpkg_name,
            clip_to_extent=clip_to_extent,
            extent_wkt=extent_wkt,
            extent_crs=DEFAULT_WORKING_CRS,
            parent=self.iface.mainWindow() if self.iface else None,
        )
        monitor.show()
        if remaining_bodies:
            from gpf_extraction.core.job_batch import BatchQueue

            BatchQueue.save(
                {
                    "process_id": self.selected_process.id,
                    "title": self.selected_process.title,
                    "bodies": remaining_bodies,
                    "total": len(remaining_bodies) + 1,
                    "options": {
                        **batch_options,
                        "product_name": product_name.rsplit(" (lot ", 1)[0],
                        "comment": self.txt_comment.text().strip(),
                        "add_to_project": self.chk_add_to_project.isChecked(),
                        "poll_interval": settings.status_check_sleep,
                        "clip_to_extent": clip_to_extent,
                        "extent_wkt": extent_wkt,
                        "extent_crs": DEFAULT_WORKING_CRS,
                    },
                }
            )
        self.accept()
