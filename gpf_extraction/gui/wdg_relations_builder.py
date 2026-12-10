#! python3  # noqa: E265

"""Sélecteur de tables pour l'input `relations` des processus d'extraction
"ARCHIVE depuis VECTOR-DB" (BD TOPO, GPU_EXTRACTION, ...).

Constaté en conditions réelles sur le service : ce type de processus
n'accepte pas une simple bbox globale. L'emprise doit être injectée sous
forme de clause SQL (`ST_xxx(...)`, un ou plusieurs prédicats combinés en OU)
dans le filtre de *chaque* table sélectionnée, à l'intérieur du champ
`relations` :

    {"nom_table": {"attributes": ["col1", "col2", ...], "filters": "..."}}

Ce widget liste les tables disponibles (récupérées via `core/stored_data.py`)
avec une case à cocher par table. Par défaut toutes les colonnes d'une table
cochée sont demandées ; « Colonnes et filtre… » permet d'en retirer et
d'ajouter un filtre attributaire (combiné en ET au filtre spatial). La
construction de la requête elle-même est dans `core/relations.py`.

`attributes` est restreint aux noms de colonnes réels de la table (vérifié en
conditions réelles : une expression comme `ST_Intersection(...) AS geometrie`
y est rejetée par le serveur, HTTP 400 "L'attribut ... n'existe pas dans la
relation ...") — un prédicat de sélection reste donc la seule opération
spatiale possible côté serveur, pas un découpage de la géométrie.
"""

from __future__ import annotations

from typing import Optional

from qgis.core import QgsGeometry, QgsRectangle
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gpf_extraction.core.attribute_filter import count_conditions
from gpf_extraction.core.extent_fit import FIT_AUTO, ExtentFit
from gpf_extraction.core.job_batch import plan_batches, split_evenly
from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.predicates import DEFAULT_PREDICATES
from gpf_extraction.core.relations import (
    PREDICATE_SQL,
    build_relations,
    compute_fit,
    extent_sql_expression,
    filter_budget_bytes,
    other_bytes,
    table_attribute_filter,
    table_attributes,
)

__all__ = ["DEFAULT_PREDICATES", "PREDICATE_SQL", "RelationsBuilderWidget"]


def _has_filter(options) -> bool:
    options = options or {}
    return bool((options.get("expression") or "").strip() or options.get("conditions"))


class RelationsBuilderWidget(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tables: list[StoredDataTable] = []
        self._extent: Optional[QgsRectangle] = None
        self._extent_srid: int = 4326
        #: Géométrie réelle de l'emprise (contour administratif ou couche du
        #: projet), déjà dans le SRID `_extent_srid` — None pour une emprise
        #: purement rectangulaire (BBox), auquel cas `_extent` sert
        #: directement à construire un `ST_MakeEnvelope`.
        self._extent_geometry: Optional[QgsGeometry] = None
        self._predicates: list[str] = list(DEFAULT_PREDICATES)
        #: Contour réellement envoyé (précis, simplifié, rectangles, bbox) : voir
        #: `core/extent_fit.py`. Le calcul est coûteux sur un contour de plusieurs
        #: centaines de milliers de sommets : mémoïsé tant que la géométrie ne change pas.
        self._fit_mode: str = FIT_AUTO
        self._fit_cache: dict = {}
        self._fit_geom_cache: dict = {}  # simplifications/encodages réutilisés d'un budget à l'autre
        self._fit_fingerprint: Optional[int] = None
        #: Si renseigné, `get_value` ne renvoie que ces tables (un lot d'une extraction découpée).
        self._table_subset: Optional[set] = None
        #: Colonnes et filtre attributaire choisis par table : {nom: {"attributes", "conditions", "match", "expression"}}.
        self._table_options: dict = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText(self.tr("Filtrer les tables..."))
        self.txt_filter.textChanged.connect(self._apply_filter)
        layout.addWidget(self.txt_filter)

        buttons_layout = QHBoxLayout()
        self.btn_select_all = QPushButton(self.tr("Tout cocher"))
        self.btn_select_all.clicked.connect(lambda: self._set_all_checked(True))
        buttons_layout.addWidget(self.btn_select_all)
        self.btn_select_none = QPushButton(self.tr("Tout décocher"))
        self.btn_select_none.clicked.connect(lambda: self._set_all_checked(False))
        buttons_layout.addWidget(self.btn_select_none)
        buttons_layout.addStretch(1)
        self.btn_table_options = QPushButton(self.tr("Colonnes et filtre..."))
        self.btn_table_options.setToolTip(
            self.tr(
                "Pour la table sélectionnée dans la liste : choisir les colonnes exportées et "
                "filtrer sur leurs valeurs (ex. hauteur > 10). Double-clic sur une table : idem."
            )
        )
        self.btn_table_options.setEnabled(False)
        self.btn_table_options.clicked.connect(self._edit_current_table)
        buttons_layout.addWidget(self.btn_table_options)
        layout.addLayout(buttons_layout)

        self.list_tables = QListWidget()
        self.list_tables.setMaximumHeight(160)
        self.list_tables.itemChanged.connect(self._update_status_label)
        self.list_tables.currentItemChanged.connect(
            lambda current, _previous: self.btn_table_options.setEnabled(current is not None)
        )
        self.list_tables.itemDoubleClicked.connect(self._edit_table)
        layout.addWidget(self.list_tables)

        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self._update_status_label()

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def set_tables(self, tables: list[StoredDataTable]) -> None:
        self._tables = tables
        self._table_options = {}
        self.list_tables.blockSignals(True)
        self.list_tables.clear()
        for table in sorted(tables, key=lambda t: t.name):
            item = QListWidgetItem(table.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, table)
            self._refresh_item(item)
            self.list_tables.addItem(item)
        self.list_tables.blockSignals(False)
        self.btn_table_options.setEnabled(False)
        self._update_status_label()

    def set_extent(
        self,
        rectangle: Optional[QgsRectangle],
        srid: int = 4326,
        geometry: Optional[QgsGeometry] = None,
    ) -> None:
        """Définit l'emprise à utiliser pour le filtre spatial de chaque table.

        :param rectangle: emprise, comme repli (`ST_MakeEnvelope`) quand
            `geometry` n'est pas fournie — cas d'un rectangle (BBox).
        :param srid: SRID dans lequel `rectangle`/`geometry` sont exprimés
            (déjà reprojetés par l'appelant — ce widget ne reprojette rien).
        :param geometry: géométrie réelle de l'emprise (contour administratif
            ou couche du projet), utilisée à la place du rectangle quand fournie.
        """
        self._extent = rectangle
        self._extent_srid = srid
        self._extent_geometry = geometry
        # L'appelant repousse l'emprise (reprojetée, donc nouvel objet) à chaque validation :
        # on ne vide le cache que si le contenu a réellement changé.
        fingerprint = (
            hash((srid, bytes(geometry.asWkb()))) if geometry is not None and not geometry.isNull() else None
        )
        if fingerprint != self._fit_fingerprint:
            self._fit_fingerprint = fingerprint
            self._fit_cache.clear()
            self._fit_geom_cache.clear()

    def set_fit_mode(self, mode: str) -> None:
        """Choisit le contour envoyé : `auto`, `precise`, `envelopes` ou `bbox`."""
        self._fit_mode = mode

    def set_table_subset(self, names: Optional[list]) -> None:
        """Restreint `get_value` à ces tables (lot d'une extraction découpée) ; None = toutes les cochées."""
        self._table_subset = set(names) if names is not None else None

    def set_predicates(self, predicates: list[str]) -> None:
        """Prédicats géométriques combinés (en OU) dans le filtre spatial de chaque
        table ; repli sur `Intersects` si la liste est vide."""
        self._predicates = list(predicates) or list(DEFAULT_PREDICATES)

    # ------------------------------------------------------------------
    # Sélection
    # ------------------------------------------------------------------
    def _all_checked_tables(self) -> list:
        return [item.data(Qt.ItemDataRole.UserRole) for item in self._checked_items()]

    def _selected_tables(self) -> list:
        tables = self._all_checked_tables()
        if self._table_subset is not None:
            tables = [t for t in tables if t.name in self._table_subset]
        return tables

    def current_fit(self, tables_in_request: Optional[int] = None) -> Optional[ExtentFit]:
        """Contour retenu pour le filtre de chaque table, ou None sans contour (rectangle).

        Le contour est recopié dans le filtre de chaque table et de chaque prédicat (après réduction
        logique) : son budget dépend du nombre de tables de la requête.

        :param tables_in_request: nombre de tables à compter (pour tester un lot) ; par défaut, les
            tables retenues par la sélection ou le lot courant.
        """
        geometry = self._extent_geometry
        if geometry is None or geometry.isNull() or geometry.isEmpty():
            return None
        selected = [t for t in self._selected_tables() if t.geometry_attribute]
        n_tables = max(1, tables_in_request if tables_in_request is not None else len(selected))
        if tables_in_request is not None:
            other = other_bytes(self._all_checked_tables(), self._table_options, n_tables)
        else:
            other = other_bytes(selected, self._table_options)
        max_bytes = filter_budget_bytes(n_tables, self._predicates, other)
        key = (self._fit_mode, max_bytes)
        if key not in self._fit_cache:
            self._fit_cache[key] = compute_fit(
                geometry, self._extent_srid, self._fit_mode, max_bytes, cache=self._fit_geom_cache
            )
        return self._fit_cache[key]

    def sent_geometry(self) -> Optional[tuple]:
        """Emprise réellement envoyée, pour l'afficher sur la carte : (géométrie, SRID) ou None."""
        fit = self.current_fit()
        if fit is not None and fit.geometry is not None:
            return QgsGeometry(fit.geometry), self._extent_srid
        if self._extent is not None:
            return QgsGeometry.fromRect(self._extent), self._extent_srid
        return None

    def suggest_batches(self) -> list:
        """Découpage proposé de la sélection en lots de tables (liste de listes de noms), ou `[]`.

        Une seule requête sur toutes les tables dégrade-t-elle le contour (simplification forte,
        rectangles, bbox) alors que quelques lots successifs le garderaient fidèle ? Voir `core/job_batch.py`."""
        selected = [t for t in self._selected_tables() if t.geometry_attribute]
        if self._extent_geometry is None or len(selected) < 2:
            return []
        batches = plan_batches(len(selected), self.current_fit)
        if batches < 2:
            return []
        return [[t.name for t in chunk] for chunk in split_evenly(selected, batches)]

    def summary(self) -> dict:
        """Résumé de la sélection : tables cochées, dont filtrées, dont à colonnes réduites."""
        tables = self._all_checked_tables()
        filtered = sum(1 for t in tables if _has_filter(self._table_options.get(t.name)))
        reduced = sum(
            1 for t in tables if len(table_attributes(t, self._table_options.get(t.name))) < len(t.attributes)
        )
        return {"tables": len(tables), "filtered": filtered, "reduced": reduced}

    def options_error(self) -> str:
        """Premier filtre attributaire invalide parmi les tables cochées (message), ou une chaîne vide."""
        for table in self._all_checked_tables():
            try:
                table_attribute_filter(table, self._table_options.get(table.name))
            except ValueError as exc:
                return self.tr("Filtre de la table « {} » : {}").format(table.name, exc)
        return ""

    # ------------------------------------------------------------------
    # Interactions
    # ------------------------------------------------------------------
    def _apply_filter(self, text: str) -> None:
        text = text.strip().lower()
        for row in range(self.list_tables.count()):
            item = self.list_tables.item(row)
            table = item.data(Qt.ItemDataRole.UserRole)
            item.setHidden(bool(text) and text not in table.name.lower())

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.list_tables.blockSignals(True)
        for row in range(self.list_tables.count()):
            item = self.list_tables.item(row)
            if not item.isHidden():
                item.setCheckState(state)
        self.list_tables.blockSignals(False)
        self._update_status_label()

    def _edit_current_table(self) -> None:
        item = self.list_tables.currentItem()
        if item is not None:
            self._edit_table(item)

    def _edit_table(self, item: QListWidgetItem) -> None:
        from gpf_extraction.gui.dlg_table_options import TableOptionsDialog

        table = item.data(Qt.ItemDataRole.UserRole)
        dlg = TableOptionsDialog(table, self._table_options.get(table.name), parent=self)
        if not dlg.exec():
            return
        options = dlg.get_options()
        if options:
            self._table_options[table.name] = options
            # Régler les colonnes ou le filtre d'une table, c'est vouloir l'extraire.
            item.setCheckState(Qt.CheckState.Checked)
        else:
            self._table_options.pop(table.name, None)
        self._refresh_item(item)
        self._update_status_label()

    def _refresh_item(self, item: QListWidgetItem) -> None:
        table = item.data(Qt.ItemDataRole.UserRole)
        options = self._table_options.get(table.name) or {}
        notes = []
        kept = len(table_attributes(table, options))
        if kept < len(table.attributes):
            notes.append(self.tr("{}/{} colonnes").format(kept, len(table.attributes)))
        if (options.get("expression") or "").strip():
            notes.append(self.tr("expression QGIS"))
        else:
            conditions = count_conditions(options.get("conditions") or [])
            if conditions:
                notes.append(self.tr("{} condition(s)").format(conditions))
        item.setText(f"{table.name} — {' · '.join(notes)}" if notes else table.name)
        tooltip = self.tr("{} colonne(s){}").format(
            len(table.attributes), "" if table.geometry_attribute else self.tr(" — sans géométrie")
        )
        try:
            attribute_filter = table_attribute_filter(table, options)
        except ValueError as exc:
            attribute_filter = self.tr("invalide : {}").format(exc)
        if attribute_filter:
            tooltip += "\n" + self.tr("Filtre : {}").format(attribute_filter)
        item.setToolTip(tooltip + "\n" + self.tr("Double-clic : colonnes et filtre."))

    def _update_status_label(self, *_args) -> None:
        info = self.summary()
        text = self.tr("{}/{} table(s) sélectionnée(s)").format(info["tables"], len(self._tables))
        extras = []
        if info["filtered"]:
            extras.append(self.tr("{} filtrée(s)").format(info["filtered"]))
        if info["reduced"]:
            extras.append(self.tr("{} à colonnes choisies").format(info["reduced"]))
        if extras:
            text += " (" + ", ".join(extras) + ")"
        self.lbl_status.setText(text)
        self.changed.emit()

    def _checked_items(self) -> list[QListWidgetItem]:
        return [
            self.list_tables.item(row)
            for row in range(self.list_tables.count())
            if self.list_tables.item(row).checkState() == Qt.CheckState.Checked
        ]

    # ------------------------------------------------------------------
    # Valeur
    # ------------------------------------------------------------------
    def get_value(self) -> dict:
        """Valeur de l'input `relations` pour les tables cochées.

        :raises ValueError: un filtre attributaire est invalide (le bouton OK est déjà grisé dans ce cas).
        """
        expression = extent_sql_expression(self.current_fit(), self._extent, self._extent_srid)
        return build_relations(self._selected_tables(), expression, self._predicates, self._table_options)

    def preview_value(self) -> dict:
        """Comme `get_value`, sans lever d'erreur : une table au filtre invalide part sans ce filtre
        (pour l'aperçu JSON pendant la saisie)."""
        expression = extent_sql_expression(self.current_fit(), self._extent, self._extent_srid)
        return build_relations(
            self._selected_tables(), expression, self._predicates, self._table_options, on_error=lambda *_: None
        )

    def has_selection(self) -> bool:
        return len(self._checked_items()) > 0
