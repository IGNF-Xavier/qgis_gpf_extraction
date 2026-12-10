#! python3  # noqa E265

"""
    Construction des fenêtres sans compte connecté ni réseau : emprise, sélection suivie,
    colonnes et filtre d'une table, résumé, algorithme de traitement.

    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_gui_smoke
"""

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialogButtonBox, QLineEdit, QMainWindow
from qgis.testing import start_app, unittest

from gpf_extraction.core.models import StoredDataTable

start_app()

TABLE = StoredDataTable(
    name="batiment",
    attributes={"cleabs": "character varying", "hauteur": "double precision", "geometrie": "geometry(MultiPolygon,2154)"},
)


class _FakeIface:
    def __init__(self):
        self._window = QMainWindow()
        self._canvas = QgsMapCanvas()
        self._canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))

    def mapCanvas(self):
        return self._canvas

    def mainWindow(self):
        return self._window


class TestGuiSmoke(unittest.TestCase):
    def test_table_options_dialog_roundtrip(self):
        from gpf_extraction.gui.dlg_table_options import TableOptionsDialog

        options = {"attributes": ["hauteur"], "conditions": [{"column": "hauteur", "op": "gt", "value": "10"}]}
        dlg = TableOptionsDialog(TABLE, options)
        self.assertTrue(dlg.button_box.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertIn("hauteur > 10", dlg.lbl_preview.text())
        self.assertEqual(dlg.get_options(), {"attributes": ["hauteur", "geometrie"], "conditions": options["conditions"]})
        row = dlg.conditions.children_widgets[0]
        row.txt_value.setText("haut")
        self.assertFalse(dlg.button_box.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        dlg.conditions.remove(row)
        dlg._set_all_columns(Qt.CheckState.Checked)
        self.assertEqual(dlg.get_options(), {})

    def test_table_options_groups(self):
        """(hauteur > 10 OU cleabs commence par BAT) ET hauteur < 50, aller-retour par le dialogue."""
        from gpf_extraction.gui.dlg_table_options import TableOptionsDialog

        group = {"match": "or", "items": [{"column": "hauteur", "op": "gt", "value": "10"},
                                          {"column": "cleabs", "op": "starts", "value": "BAT"}]}
        options = {"conditions": [group, {"column": "hauteur", "op": "lt", "value": "50"}]}
        dlg = TableOptionsDialog(TABLE, options)
        self.assertEqual(dlg.get_options(), options)
        self.assertIn("((hauteur > 10) OR (cleabs::text ILIKE 'BAT%')) AND (hauteur < 50)", dlg.lbl_preview.text())
        dlg.conditions.cmb_match.setCurrentIndex(dlg.conditions.cmb_match.findData("or"))
        self.assertEqual(dlg.get_options()["match"], "or")
        dlg.conditions.add({"match": "and", "items": [None]})
        self.assertEqual(len(dlg.get_options()["conditions"]), 3)
        frame = dlg.conditions.children_widgets[0]
        dlg.conditions.remove(frame)
        self.assertEqual(len(dlg.get_options()["conditions"]), 2)

    def test_table_options_expression(self):
        from gpf_extraction.gui.dlg_table_options import TAB_EXPRESSION, TableOptionsDialog, fields_layer

        layer = fields_layer(TABLE)
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.fields().names(), ["cleabs", "hauteur"])  # pas la géométrie

        dlg = TableOptionsDialog(TABLE, {"expression": "\"hauteur\" > 10 OR \"cleabs\" LIKE 'BAT%'"})
        self.assertEqual(dlg.tabs.currentIndex(), TAB_EXPRESSION)
        self.assertIn("(hauteur > 10) OR (cleabs LIKE 'BAT%')", dlg.lbl_preview.text())
        self.assertEqual(dlg.get_options(), {"expression": "\"hauteur\" > 10 OR \"cleabs\" LIKE 'BAT%'"})
        dlg.set_expression("$area > 10")
        self.assertFalse(dlg.button_box.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertIn("non prise en charge", dlg.lbl_preview.text())
        self.assertTrue(dlg.btn_builder.isEnabled())

    def test_relations_widget_options(self):
        from gpf_extraction.gui.wdg_relations_builder import RelationsBuilderWidget

        widget = RelationsBuilderWidget()
        widget.set_tables([TABLE])
        widget._table_options["batiment"] = {"conditions": [{"column": "hauteur", "op": "gt", "value": "x"}]}
        widget.table_items()[0].setCheckState(0, Qt.CheckState.Checked)
        widget._refresh_item(widget.table_items()[0])
        widget.set_extent(QgsRectangle(0, 0, 10, 10), 2154)
        self.assertIn("hauteur", widget.options_error())
        self.assertIn("1 condition", widget.table_items()[0].text(0))
        with self.assertRaises(ValueError):
            widget.get_value()
        self.assertEqual(
            widget.preview_value()["batiment"]["filters"],
            "ST_Intersects(geometrie, ST_MakeEnvelope(0.0, 0.0, 10.0, 10.0, 2154))",
        )
        widget._table_options["batiment"]["conditions"][0]["value"] = "12"
        self.assertEqual(widget.options_error(), "")
        self.assertEqual(widget.summary(), {"tables": 1, "filtered": 1, "reduced": 0})
        geometry, srid = widget.sent_geometry()
        self.assertEqual(srid, 2154)
        self.assertEqual(geometry.boundingBox(), QgsRectangle(0, 0, 10, 10))

    def test_relations_widget_themes(self):
        """BD TOPO : un nœud par thème, la case du thème coche ses tables, une table inconnue va dans « Autres »."""
        from gpf_extraction.gui.wdg_relations_builder import RelationsBuilderWidget

        geom = "geometry(MultiPolygon,2154)"
        tables = [StoredDataTable(name=n, attributes={"id": "integer", "geometrie": geom})
                  for n in ("troncon_de_route", "batiment", "commune", "nouvelle_table", "pylone")]
        widget = RelationsBuilderWidget()
        widget.set_tables(tables, product="BDTOPO_FRA_2026-09-15")
        themes = [widget.list_tables.topLevelItem(i) for i in range(widget.list_tables.topLevelItemCount())]
        self.assertEqual([t.text(0) for t in themes],
                         ["Administratif (0/1)", "Bâti (0/2)", "Transport (0/1)", "Autres (0/1)"])
        self.assertEqual([i.text(0) for i in widget.table_items()],
                         ["commune", "batiment", "pylone", "troncon_de_route", "nouvelle_table"])
        themes[1].setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(sorted(t.name for t in widget._all_checked_tables()), ["batiment", "pylone"])
        self.assertEqual(themes[1].text(0), "Bâti (2/2)")
        widget.table_items()[1].setCheckState(0, Qt.CheckState.Unchecked)
        self.assertEqual(themes[1].checkState(0), Qt.CheckState.PartiallyChecked)
        widget.txt_filter.setText("route")
        self.assertEqual([t.isHidden() for t in themes], [True, True, False, True])
        widget.txt_filter.setText("")
        widget._set_all_checked(True)
        self.assertEqual(widget.summary()["tables"], 5)

        flat = RelationsBuilderWidget()
        flat.set_tables(tables, product="BDCARTO")
        self.assertEqual(flat.list_tables.topLevelItemCount(), 5)

    def test_main_dialog_extent_modes(self):
        from gpf_extraction.gui.dlg_main import GpfExtractionDialog

        iface = _FakeIface()
        dlg = GpfExtractionDialog(iface=iface, project=QgsProject.instance())
        self.assertIsNotNone(dlg.extent_widget, "QgsExtentWidget attendu sur QGIS 3.44")
        self.assertIn("aucune emprise", dlg.lbl_summary.text())
        # Seul le mode choisi est déplié ; le rectangle vide n'affiche pas ±1,8e308.
        self.assertEqual([dlg.pnl_bbox.isHidden(), dlg.pnl_admin.isHidden(), dlg.pnl_layer.isHidden()], [False, True, True])
        self.assertFalse(dlg.extent_widget.isValid())
        self.assertNotIn("179769", " ".join(e.text() for e in dlg.extent_widget.findChildren(QLineEdit)))

        # Rectangle saisi dans le composant natif (EPSG:4326 en sortie).
        dlg.extent_widget.setOutputExtentFromUser(QgsRectangle(2.3, 48.8, 2.4, 48.9), QgsCoordinateReferenceSystem("EPSG:4326"))
        self.assertEqual(dlg.current_extent, QgsRectangle(2.3, 48.8, 2.4, 48.9))
        self.assertIn("rectangle", dlg.lbl_summary.text())
        self.assertIsNotNone(dlg._sent_band, "emprise envoyée dessinée sur la carte")

        # Couche, entités sélectionnées : l'emprise suit la sélection.
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "zones", "memory")
        features = []
        for i, wkt in enumerate(["POLYGON((0 0,1 0,1 1,0 1,0 0))", "POLYGON((5 5,6 5,6 6,5 6,5 5))"]):
            feature = QgsFeature()
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        QgsProject.instance().addMapLayer(layer)
        try:
            dlg.cmb_layer.setLayer(layer)
            dlg.chk_layer.setChecked(True)
            self.assertEqual([dlg.pnl_bbox.isHidden(), dlg.pnl_admin.isHidden(), dlg.pnl_layer.isHidden()], [True, True, False])
            dlg.rad_layer_selected.setChecked(True)
            self.assertIsNone(dlg.current_extent, "rien de sélectionné : pas d'emprise de l'ancien mode")
            self.assertIn("Aucune entité sélectionnée", dlg.lbl_extent_value.text())
            self.assertIs(dlg._watched_layer, layer)
            far = [f.id() for f in layer.getFeatures() if f.geometry().boundingBox().xMinimum() == 5]
            layer.selectByIds(far)
            dlg._on_layer_extent_changed()  # le minuteur regroupe les sélections : appel direct ici
            self.assertEqual(dlg.current_extent, QgsRectangle(5, 5, 6, 6))
            self.assertIn("1 entité(s) sélectionnée(s)", dlg.lbl_summary.text())

            # Retour au rectangle : on retrouve le rectangle, plus de suivi de sélection.
            dlg.chk_bbox.setChecked(True)
            self.assertEqual(dlg.current_extent, QgsRectangle(2.3, 48.8, 2.4, 48.9))
            self.assertIsNone(dlg._watched_layer)
        finally:
            dlg._cleanup_map_tool()
            QgsProject.instance().removeMapLayer(layer.id())
        self.assertIsNone(dlg._sent_band)

    def test_algorithm_parameters(self):
        from gpf_extraction.processing.alg_extract import ExtractAlgorithm

        alg = ExtractAlgorithm()
        alg.initAlgorithm()
        names = {p.name() for p in alg.parameterDefinitions()}
        self.assertTrue({"PROCESS_ID", "TABLES", "ZONE", "EXTENT", "FORMAT", "SRS", "OUTPUT_FOLDER"} <= names)
        alg.flags()  # FlagNoThreading ajouté sans erreur (nom d'énumération selon la version de QGIS)

    def test_error_hints(self):
        from gpf_extraction.core.api_errors import error_hint

        self.assertIn("Un seul job", error_hint(429))
        self.assertIn("fusion", error_hint(500, merge=True, tables=59).lower())
        self.assertNotIn("Fusionner", error_hint(500, merge=False, tables=59))
        self.assertIn("réseau", error_hint(0))


if __name__ == "__main__":
    unittest.main()
