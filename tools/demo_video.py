"""Fabrique la vidéo de démonstration de la page d'aide et ses sous-titres.

Les fenêtres sont celles du plugin, pilotées image par image hors écran : rien n'est filmé sur le
poste, aucun compte n'est utilisé et aucun job n'est lancé. La liste des produits et des tables est
simulée ; la recherche de la commune interroge le service public de la Géoplateforme.

    python-qgis-ltr.bat tools/demo_video.py render DOSSIER   # images et web/aide/demo.vtt
    python tools/demo_video.py encode DOSSIER                # web/aide/demo.mp4 (paquet « av »)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AIDE = ROOT / "web" / "aide"
FPS = 10
WIDTH, HEIGHT = 1280, 800
STAGE = 708  # hauteur utile ; le bas reste libre pour les sous-titres


def encode(folder: Path) -> None:
    import av
    from PIL import Image

    target = av.open(str(AIDE / "demo.mp4"), "w", options={"movflags": "faststart"})
    stream = target.add_stream("libx264", rate=FPS)
    stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
    stream.options = {"crf": "27", "preset": "veryslow", "tune": "stillimage"}
    for name, count in json.loads((folder / "timeline.json").read_text(encoding="utf-8")):
        image = Image.open(folder / name).convert("RGB")
        for _ in range(count):
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                target.mux(packet)
    for packet in stream.encode():
        target.mux(packet)
    target.close()
    print(f"demo.mp4 : {(AIDE / 'demo.mp4').stat().st_size // 1024} Ko")


def render(folder: Path) -> None:
    from unittest import mock

    from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject

    app = QgsApplication([], True)
    app.initQgis()
    sys.path.insert(0, str(ROOT))
    from qgis.gui import QgsMapCanvas
    from qgis.PyQt.QtCore import QLibraryInfo, QPoint, QPointF, QRect, Qt, QTranslator
    from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
    from qgis.PyQt.QtWidgets import QMainWindow, QPushButton, QScrollArea

    from gpf_extraction.core.models import (ProcessDetails, ProcessInputField, ProcessSummary,
                                            StoredDataDescription, StoredDataTable)
    from gpf_extraction.gui import dlg_main, wdg_relations_builder
    from gpf_extraction.gui.dlg_table_options import TableOptionsDialog

    # les boutons et composants de QGIS en français, comme dans un QGIS réglé sur cette langue
    translators = []
    for name, directory in (("qgis_fr", QgsApplication.i18nPath()),
                            ("qtbase_fr", QLibraryInfo.location(QLibraryInfo.LibraryLocation.TranslationsPath))):
        translator = QTranslator()
        if translator.load(name, directory):
            app.installTranslator(translator)
            translators.append(translator)
    assert len(translators) == 2, "traductions françaises de QGIS introuvables"
    folder.mkdir(parents=True, exist_ok=True)
    navy, blue, red = QColor("#12233d"), QColor("#000091"), QColor("#e1000f")
    steps = ["Choisir l'emprise", "Choisir le produit et les tables", "Filtrer (facultatif)",
             "Indiquer le résultat", "Lancer et suivre", "Retrouver le résultat"]
    state = {"step": -1, "cursor": QPointF(900, 600), "ring": False, "scene": None}
    timeline: list = []
    cues: list = []
    frames = [0, 0]  # nombre d'images écrites, durée totale en images

    class Iface:
        def __init__(self):
            self.window = QMainWindow()
            self.canvas = QgsMapCanvas()
            self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))

        def mapCanvas(self):
            return self.canvas

        def mainWindow(self):
            return self.window

    def font(size, bold=False):
        value = QFont("Segoe UI")
        value.setPixelSize(size)
        value.setBold(bold)
        return value

    # -- composition d'une image ------------------------------------------
    def compose() -> QImage:
        image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB32)
        image.fill(navy)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        state["scene"](painter)
        if state["ring"]:
            painter.setPen(QPen(red, 4))
            painter.drawEllipse(state["cursor"], 17, 17)
        if state["cursor"] is not None:
            x, y = state["cursor"].x(), state["cursor"].y()
            arrow = [(0, 0), (0, 22), (6, 17), (10, 26), (14, 24), (10, 16), (17, 16)]
            painter.setPen(QPen(QColor("black"), 1.5))
            painter.setBrush(QColor("white"))
            painter.drawPolygon(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in arrow]))
        painter.end()
        return image

    previous = [None]

    def hold(seconds: float) -> None:
        app.processEvents()
        image = compose()
        count = max(1, round(seconds * FPS))
        frames[1] += count
        if previous[0] is not None and image == previous[0]:
            timeline[-1][1] += count
            return
        name = f"f{frames[0]:05d}.png"
        frames[0] += 1
        image.save(str(folder / name))
        previous[0] = image
        timeline.append([name, count])

    def caption(text: str) -> None:
        now = frames[1] / FPS
        if cues and cues[-1][1] is None:
            cues[-1][1] = now
        if text:
            cues.append([now, None, text])

    # -- scènes -------------------------------------------------------------
    DIALOG_AT = QPoint(36, 9)

    def side_panel(painter):
        painter.setPen(QColor("white"))
        painter.setFont(font(32, True))
        painter.drawText(780, 90, "GPF Extraction")
        painter.setFont(font(17))
        painter.setPen(QColor("#b9c4da"))
        painter.drawText(780, 120, "Récupérer les bâtiments et les routes d'une commune")
        for index, label in enumerate(steps):
            top = 170 + index * 62
            active = index == state["step"]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("white") if active else QColor("#2b3f63"))
            painter.drawEllipse(QRect(780, top, 36, 36))
            painter.setPen(blue if active else QColor("#b9c4da"))
            painter.setFont(font(18, True))
            painter.drawText(QRect(780, top, 36, 36), Qt.AlignmentFlag.AlignCenter, str(index + 1))
            painter.setPen(QColor("white") if active else QColor("#8f9bb5"))
            painter.setFont(font(20, active))
            painter.drawText(832, top + 25, label)

    overlay = {"widget": None, "at": QPoint()}

    def window_scene(painter):
        side_panel(painter)
        painter.drawPixmap(DIALOG_AT, dialog.grab())
        if overlay["widget"] is not None:
            painter.fillRect(QRect(DIALOG_AT, dialog.size()), QColor(0, 0, 0, 110))
            pixmap = overlay["widget"].grab()
            box = QRect(overlay["at"] - QPoint(0, 34), pixmap.size() + pixmap.size() * 0)
            box.setHeight(pixmap.height() + 34)
            painter.fillRect(box, QColor("white"))
            painter.setPen(QColor("#222"))
            painter.setFont(font(15))
            painter.drawText(overlay["at"] - QPoint(-12, 11), overlay["widget"].windowTitle())
            painter.drawPixmap(overlay["at"], pixmap)

    def image_scene(name: str, max_width=1200, max_height=640, matte=None):
        picture = QImage(str(AIDE / name))
        assert not picture.isNull(), name
        picture = picture.scaled(max_width, max_height, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        left, top = (WIDTH - picture.width()) // 2, (STAGE - picture.height()) // 2

        def draw(painter):
            painter.fillRect(left - 6, top - 6, picture.width() + 12, picture.height() + 12,
                             QColor(matte or "white"))
            painter.drawImage(left, top, picture)

        return draw

    def title_scene(subtitle: str):
        def draw(painter):
            painter.setPen(QColor("white"))
            painter.setFont(font(64, True))
            painter.drawText(QRect(0, 220, WIDTH, 100), Qt.AlignmentFlag.AlignCenter, "GPF Extraction")
            painter.setFont(font(26))
            painter.setPen(QColor("#c9d3e8"))
            painter.drawText(QRect(0, 340, WIDTH, 120), Qt.AlignmentFlag.AlignHCenter, subtitle)

        return draw

    # -- gestes ---------------------------------------------------------------
    def move_to(point: QPoint, seconds=0.6):
        start, end = state["cursor"], QPointF(point)
        count = max(1, round(seconds * FPS))
        for i in range(1, count + 1):
            t = i / count
            t = t * t * (3 - 2 * t)
            state["cursor"] = start + (end - start) * t
            hold(1 / FPS)

    def click(point: QPoint, action=None, after=0.6):
        move_to(point)
        state["ring"] = True
        hold(0.2)
        state["ring"] = False
        if action:
            action()
        hold(after)

    def at(widget, x=None, y=None) -> QPoint:
        """Point d'un élément de la fenêtre principale, en coordonnées de l'image."""
        local = QPoint(widget.width() // 2 if x is None else x, widget.height() // 2 if y is None else y)
        return DIALOG_AT + widget.mapTo(dialog, local)

    def over(widget, x=None, y=None) -> QPoint:
        """Même chose pour un élément de la fenêtre posée par-dessus."""
        window = overlay["widget"]
        local = QPoint(widget.width() // 2 if x is None else x, widget.height() // 2 if y is None else y)
        return overlay["at"] + widget.mapTo(window, local)

    def scroll_to(widget, margin=20, seconds=0.9):
        bar = area.verticalScrollBar()
        wanted = widget.mapTo(area.widget(), QPoint(0, 0)).y() - margin
        start, end = bar.value(), max(0, min(bar.maximum(), wanted))
        count = max(1, round(seconds * FPS))
        for i in range(1, count + 1):
            t = i / count
            bar.setValue(round(start + (end - start) * t * t * (3 - 2 * t)))
            hold(1 / FPS)

    def type_text(widget, text, notify=True):
        for index in range(1, len(text) + 1):
            widget.blockSignals(True)
            widget.setText(text[:index])
            widget.blockSignals(False)
            hold(0.1)
        if notify:
            widget.textChanged.emit(text)

    # -- données simulées -------------------------------------------------------
    titles = [
        "Extraction Vecteur depuis BDTOPO_FRA_2026-09-15",
        "Extraction Vecteur depuis ADMIN EXPRESS COG - France entière (dont DOM) - millésime 01-01-2026",
        "Extraction Vecteur depuis BANPLUS® - France entière (dont DOM) - millésime 15-06-2026",
        "Extraction Vecteur depuis BDCARTO® - Tous thèmes - France entière (dont DOM) - millésime 15-09-2025",
        "Extraction Vecteur depuis BDFORET® - V2 - France entière (hors DOM) - millésime 01-04-2022",
    ]
    cases = json.loads((ROOT / "tests/fixtures/table_themes_cases.json").read_text(encoding="utf-8"))
    attributes = {"cleabs": "character varying", "nature": "character varying", "usage_1": "character varying",
                  "hauteur": "double precision", "etat_de_l_objet": "character varying",
                  "geometrie": "geometry(MultiPolygon,4326)"}
    stored = StoredDataDescription(
        id="s", name="BDTOPO_FRA_2026-09-15", srs="EPSG:4326",
        tables=[StoredDataTable(name=n, attributes=dict(attributes)) for n in cases["bdtopo_service_tables"]],
    )
    details = ProcessDetails(
        id="p0", title=titles[0], described_by_url="https://example.invalid", output_ids=["extractedData"],
        inputs=[ProcessInputField(id="relations", title="Tables", schema={"type": "array"}, required=True)],
    )
    client = mock.Mock()
    client.authcfg = "demo"
    client.list_processes.return_value = [ProcessSummary(id=f"p{i}", title=t) for i, t in enumerate(titles)]
    client.get_process.return_value = details

    patches = [
        mock.patch.object(dlg_main.PlgOptionsManager, "connected_auth_id", return_value="demo"),
        mock.patch.object(dlg_main, "ExtractionApiClient", return_value=client),
        mock.patch.object(dlg_main, "StoredDataClient"),
    ]
    mocks = [p.start() for p in patches]
    mocks[2].return_value.get.return_value = stored

    project = QgsProject.instance()
    dialog = dlg_main.GpfExtractionDialog(iface=Iface(), project=project)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.resize(700, 692)
    dialog.show()
    app.processEvents()
    area = dialog.findChildren(QScrollArea)[0]

    # -- le film ------------------------------------------------------------------
    state["scene"], state["cursor"] = title_scene(
        "Extraire la BD TOPO® et les autres produits de la Géoplateforme\nsans quitter QGIS"), None
    caption("GPF Extraction : extraire les données de la Géoplateforme, sans quitter QGIS.")
    hold(4)

    state["scene"], state["cursor"] = window_scene, QPointF(900, 600)
    caption("La fenêtre du plugin, connectée à votre compte Géoplateforme. Elle se remplit de haut en bas.")
    hold(4)

    state["step"] = 0
    caption("1. L'emprise : un rectangle, une couche de polygones ou, comme ici, une commune.")
    click(at(dialog.chk_admin, 9), lambda: dialog.chk_admin.setChecked(True), 1.2)
    click(at(dialog.txt_admin_search, 60), None, 0.3)
    type_text(dialog.txt_admin_search, "Vielle-Louron", notify=False)
    dialog._search_admin()
    app.processEvents()
    results = dialog.list_admin_results
    assert results.count(), "recherche de la commune sans résultat"
    hold(1.2)
    item = results.item(0)
    click(at(results.viewport(), 80, results.visualItemRect(item).center().y()),
          lambda: results.setCurrentItem(item), 0.8)
    caption("Le contour de la commune sert de filtre : le service ne renvoie que ce qui s'y trouve.")
    scroll_to(dialog.chk_admin, 8)
    hold(3.2)

    state["step"] = 1
    caption("2. Le produit : la liste est celle des produits auxquels votre compte donne accès.")
    scroll_to(dialog.txt_process_filter, 40)
    hold(1)
    products = dialog.list_processes
    first = products.visualItemRect(products.item(0))
    click(at(products.viewport(), 120, first.center().y()), lambda: products.setCurrentRow(0), 1.5)
    builder = dialog.findChildren(wdg_relations_builder.RelationsBuilderWidget)[0]
    tree = builder.list_tables
    scroll_to(builder, 12)
    caption("Les tables de la BD TOPO sont classées par thème : cochez celles qu'il vous faut.")
    hold(2)

    def check(name):
        item = next(i for i in builder.table_items() if i.text(0) == name)
        theme = item.parent()
        if not theme.isExpanded():
            tree.scrollToItem(theme, tree.ScrollHint.PositionAtCenter)
            app.processEvents()
            rect = tree.visualItemRect(theme)
            click(at(tree.viewport(), rect.left() - 10, rect.center().y()), lambda: theme.setExpanded(True), 0.6)
        tree.scrollToItem(item, tree.ScrollHint.PositionAtCenter)
        app.processEvents()
        rect = tree.visualItemRect(item)

        def tick():
            tree.setCurrentItem(item)
            item.setCheckState(0, Qt.CheckState.Checked)

        click(at(tree.viewport(), rect.left() + 9, rect.center().y()), tick, 0.8)
        return item

    check("batiment")
    check("troncon_de_route")
    check("pylone")
    hold(1.5)

    state["step"] = 2
    building = next(i for i in builder.table_items() if i.text(0) == "batiment")
    tree.scrollToItem(building, tree.ScrollHint.PositionAtCenter)
    app.processEvents()
    caption("3. Pour chaque table, « Colonnes et filtre » choisit les colonnes et les objets demandés.")
    click(at(tree.viewport(), tree.visualItemRect(building).left() + 60, tree.visualItemRect(building).center().y()),
          lambda: tree.setCurrentItem(building), 0.5)

    options = TableOptionsDialog(stored.tables[[t.name for t in stored.tables].index("batiment")])
    options.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    options.resize(640, 560)
    options.show()

    def open_options():
        overlay["widget"] = options
        overlay["at"] = DIALOG_AT + QPoint(30, 90)

    click(at(builder.btn_table_options), open_options, 2)
    add = next(b for b in options.conditions.findChildren(QPushButton) if b.text() == "Ajouter une condition")
    click(over(add), lambda: options.conditions.add(None), 0.8)
    row = options.conditions.children_widgets[-1]
    caption("Par exemple : garder les bâtiments de plus de 10 mètres de haut.")
    click(over(row.cmb_column), lambda: row.cmb_column.setCurrentIndex(row.cmb_column.findData("hauteur")), 0.8)
    greater = row.cmb_operator.findData("gt")
    assert greater >= 0
    click(over(row.cmb_operator), lambda: row.cmb_operator.setCurrentIndex(greater), 0.8)
    click(over(row.txt_value, 30), None, 0.2)
    type_text(row.txt_value, "10")
    hold(2.5)
    caption("Ici, on garde tous les bâtiments : on annule.")
    cancel = options.button_box.button(options.button_box.StandardButton.Cancel)

    def close_options():
        overlay["widget"] = None

    click(over(cancel), close_options, 1.2)

    state["step"] = 3
    caption("4. Le résultat : un dossier de sortie et, si vous le souhaitez, le nom du GeoPackage.")
    scroll_to(dialog.chk_add_to_project, 200)
    click(at(dialog.txt_output_folder, 60), lambda: dialog.txt_output_folder.setText(r"C:\Donnees\extractions"), 1)
    click(at(dialog.txt_gpkg_name, 60), None, 0.2)
    type_text(dialog.txt_gpkg_name, "vielle-louron")
    hold(2)
    caption("En bas, le résumé rappelle ce qui va être demandé.")
    move_to(at(dialog.lbl_summary, 200))
    hold(3)

    state["step"] = 4
    ok = dialog.button_box.button(dialog.button_box.StandardButton.Ok)
    assert ok.isEnabled(), "le bouton OK devrait être actif"
    caption("5. OK lance l'extraction sur le serveur.")
    click(at(ok), None, 2.5)  # montré, jamais cliqué : aucun job n'est lancé

    state["cursor"] = None
    state["scene"] = image_scene("qgis-suivi.png", 900, 520)
    caption("La fenêtre de suivi peut être fermée : l'extraction continue sur le serveur.")
    hold(4)
    state["scene"] = image_scene("qgis-jobs.png")
    caption("Le menu « Jobs en cours » permet de suivre, télécharger ou relancer une extraction.")
    hold(5)
    state["step"] = 5
    state["scene"] = image_scene("qgis-carte.png")
    caption("6. Le résultat est ajouté au projet : ici les bâtiments, les routes et les pylônes.")
    hold(5)
    state["scene"] = title_scene("Extension expérimentale pour QGIS\nTutoriel détaillé sur la page d'aide")
    caption("Le pas-à-pas détaillé est sur la page d'aide.")
    hold(3.5)
    caption("")

    def stamp(seconds):
        return f"00:{int(seconds // 60):02d}:{seconds % 60:06.3f}"

    vtt = ["WEBVTT", ""]
    for start, end, text in cues:
        vtt += [f"{stamp(start)} --> {stamp(end)}", text, ""]
    (AIDE / "demo.vtt").write_text("\n".join(vtt), encoding="utf-8", newline="\n")
    (folder / "timeline.json").write_text(json.dumps(timeline), encoding="utf-8")
    print(f"{len(timeline)} images, {frames[1] / FPS:.0f} s, {len(cues)} sous-titres")
    dialog._cleanup_map_tool()
    for patch in patches:
        patch.stop()


if __name__ == "__main__":
    command, directory = sys.argv[1], Path(sys.argv[2])
    {"render": render, "encode": encode}[command](directory)
