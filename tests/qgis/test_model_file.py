#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_model_file

Le modèle publié sur la page d'aide doit rester cohérent avec le traitement du plugin : aucun
appel réseau, aucun job lancé.
"""

import sys
from pathlib import Path

from qgis.core import QgsApplication, QgsProcessingModelAlgorithm
from qgis.testing import start_app, unittest

start_app()

sys.path.append(str(Path(QgsApplication.pkgDataPath()) / "python" / "plugins"))

from processing.core.Processing import Processing  # noqa: E402 - après start_app()

from gpf_extraction.processing.provider import GpfExtractionProvider  # noqa: E402

MODEL = Path(__file__).resolve().parents[2] / "web" / "aide" / "extraire_autour_d_une_zone.model3"


class TestModelFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Processing.initialize()
        cls.provider = None
        if QgsApplication.processingRegistry().providerById("gpf_extraction") is None:
            cls.provider = GpfExtractionProvider()
            QgsApplication.processingRegistry().addProvider(cls.provider)
        cls.model = QgsProcessingModelAlgorithm()
        assert cls.model.fromFile(str(MODEL))

    @classmethod
    def tearDownClass(cls):
        if cls.provider is not None:
            QgsApplication.processingRegistry().removeProvider(cls.provider)

    def test_every_step_is_valid(self):
        self.assertTrue(self.model.validate()[0])
        for child_id in self.model.childAlgorithms():
            valid, errors = self.model.validateChildAlgorithm(child_id)
            self.assertTrue(valid, f"{child_id} : {errors}")

    def test_inputs_are_documented(self):
        names = {p.name() for p in self.model.parameterDefinitions()}
        self.assertEqual(
            names, {"zone", "tampon", "produit", "tables", "projection", "scr_tampon", "charger", "dossier_de_sortie"}
        )
        help_content = self.model.helpContent()
        self.assertTrue(help_content["ALG_DESC"])
        self.assertFalse([n for n in names - {"dossier_de_sortie"} if not help_content.get(n)])


if __name__ == "__main__":
    unittest.main()
