#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_result_display

Affichage du résultat : après un style, tous les objets restent dessinés ; les couches découpées
sont enregistrées sur le disque. Aucun appel réseau.
"""

import sys
import tempfile
from pathlib import Path

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsRenderContext,
    QgsRuleBasedRenderer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.testing import start_app, unittest

start_app()
# La Boîte à outils (`native:clip`) n'est pas dans le chemin Python hors de QGIS.
sys.path.append(str(Path(QgsApplication.pkgDataPath()) / "python" / "plugins"))

from processing.core.Processing import Processing  # noqa: E402 - après start_app()

Processing.initialize()

from gpf_extraction.core.style_visibility import ensure_all_features_visible  # noqa: E402
from gpf_extraction.gui import job_result_loader  # noqa: E402

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c020000000b4944415478da63fcff"
    "1f0003030200efa1d4ff0000000049454e44ae426082"
)


def rule(value: str, far: int, near: int, image: str) -> str:
    return f"""<se:Rule><se:Name>{value}</se:Name>
<ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>nature</ogc:PropertyName>
<ogc:Literal>{value}</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
<se:MinScaleDenominator>{near}</se:MinScaleDenominator><se:MaxScaleDenominator>{far}</se:MaxScaleDenominator>
<se:PointSymbolizer><se:Graphic><se:ExternalGraphic>
<se:OnlineResource xlink:type="simple" xlink:href="{image}"/><se:Format>image/png</se:Format>
</se:ExternalGraphic><se:Size>10</se:Size></se:Graphic></se:PointSymbolizer></se:Rule>"""


SLD = """<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.1.0" xmlns="http://www.opengis.net/sld" xmlns:se="http://www.opengis.net/se"
 xmlns:ogc="http://www.opengis.net/ogc" xmlns:xlink="http://www.w3.org/1999/xlink">
<NamedLayer><se:Name>t</se:Name><UserStyle><se:Name>t</se:Name><se:FeatureTypeStyle>{}</se:FeatureTypeStyle>
</UserStyle></NamedLayer></StyledLayerDescriptor>"""


def point_layer(*values) -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=nature:string", "t", "memory")
    features = []
    for number, value in enumerate(values):
        feature = QgsFeature(layer.fields())
        feature["nature"] = value
        feature.setGeometry(QgsGeometry.fromWkt(f"Point ({number} 0)"))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    return layer


class TestStyleVisibility(unittest.TestCase):
    def styled(self, folder: Path) -> QgsVectorLayer:
        (folder / "png").mkdir()
        (folder / "png" / "Phare.png").write_bytes(PNG)
        sld = folder / "t.sld"
        rules = rule("Phare", 25000, 3000, "phare.png") + rule("Phare", 3000, 1000, "phare.png")
        rules += rule("Moulin", 25000, 1000, "png/moulin.png")
        sld.write_text(SLD.format(rules), encoding="utf-8")
        layer = point_layer("Phare", "Moulin", "Inconnu", None)
        _message, ok = layer.loadSldStyle(str(sld))
        self.assertTrue(ok, _message)
        return layer

    def drawn(self, layer, scale: float) -> list:
        """Valeurs effectivement dessinées à cette échelle."""
        context = QgsRenderContext()
        context.setRendererScale(scale)
        renderer = layer.renderer().clone()
        renderer.startRender(context, layer.fields())
        found = []
        for feature in layer.getFeatures():
            context.expressionContext().setFeature(feature)
            if renderer.willRenderFeature(feature, context):
                found.append(feature["nature"])
        renderer.stopRender(context)
        return found

    def test_every_feature_is_drawn_at_every_scale(self):
        with tempfile.TemporaryDirectory() as folder:
            layer = self.styled(Path(folder))
            self.assertEqual(self.drawn(layer, 500000), [])  # le style d'origine cache tout
            ensure_all_features_visible(layer, Path(folder))
            for scale in (100, 2000, 10000, 500000):
                self.assertEqual(len(self.drawn(layer, scale)), 4, scale)

    def test_images_are_embedded_or_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            layer = self.styled(Path(folder))
            ensure_all_features_visible(layer, Path(folder))
        self.assertIsInstance(layer.renderer(), QgsRuleBasedRenderer)
        kinds = {}
        for child in layer.renderer().rootRule().children():
            self.assertIsNotNone(child.symbol(), child.filterExpression())  # sinon rien n'est dessiné
            symbol_layer = child.symbol().symbolLayer(0)
            path = symbol_layer.path() if symbol_layer.layerType() == "RasterMarker" else ""
            kinds[child.filterExpression()] = (symbol_layer.layerType(), path[:7])
        if Qgis.QGIS_VERSION_INT == 34004:  # cette version ne lit aucune image d'un SLD
            self.assertEqual(kinds["nature = 'Phare'"][0], "SimpleMarker")
        else:
            self.assertEqual(kinds["nature = 'Phare'"], ("RasterMarker", "base64:"))
        self.assertEqual(kinds["nature = 'Moulin'"][0], "SimpleMarker")
        self.assertEqual(kinds["ELSE"][0], "SimpleMarker")


class TestClippedResult(unittest.TestCase):
    def test_clipped_layers_are_saved_beside_the_download(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            source = Path(folder) / "data.gpkg"
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = "GPKG"
            options.layerName = "t"
            QgsVectorFileWriter.writeAsVectorFormatV3(
                point_layer("a", "b", "c"), str(source), QgsCoordinateTransformContext(), options
            )
            project = QgsProject()
            wkt = "Polygon ((-0.5 -0.5, 1.5 -0.5, 1.5 0.5, -0.5 0.5, -0.5 -0.5))"
            first = job_result_loader.add_result_to_project(source, project, clip_wkt=wkt, clip_crs="EPSG:4326")
            second = job_result_loader.add_result_to_project(source, project, clip_wkt=wkt, clip_crs="EPSG:4326")

            self.assertEqual([(l.providerType(), l.featureCount()) for l in first + second], [("ogr", 2)] * 2)
            self.assertIn("data_decoupe.gpkg", first[0].source())
            self.assertIn("data_decoupe_2.gpkg", second[0].source())
            self.assertEqual(QgsVectorLayer(str(source), "s", "ogr").featureCount(), 3)
            project.clear()

    def test_renaming_never_replaces_an_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "zone.gpkg").write_bytes(b"precedent")
            downloaded = folder / "data.gpkg"
            downloaded.write_bytes(b"nouveau")

            renamed = job_result_loader.apply_gpkg_name([downloaded], "zone")

            self.assertEqual([p.name for p in renamed], ["zone_2.gpkg"])
            self.assertEqual((folder / "zone.gpkg").read_bytes(), b"precedent")
            self.assertEqual(renamed[0].read_bytes(), b"nouveau")


if __name__ == "__main__":
    unittest.main()
