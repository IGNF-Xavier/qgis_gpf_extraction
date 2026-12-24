"""La traduction anglaise couvre tous les textes, garde leurs champs et se charge."""

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTranslator
from qgis.testing import start_app

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from update_translations import QM_FILE, collect_messages, read_translations  # noqa: E402

start_app()
_FIELDS = re.compile(r"\{[^{}]*\}|\n")


class TestTranslations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.messages = [(context, source) for context, sources in collect_messages().items() for source in sources]
        cls.translations = read_translations()

    def test_every_text_has_an_english_version(self):
        missing = [m for m in self.messages if m not in self.translations]
        self.assertEqual(missing, [], "lancer tools/update_translations.py et compléter le .ts")

    def test_placeholders_are_kept(self):
        for key, english in self.translations.items():
            with self.subTest(text=key[1]):
                self.assertEqual(sorted(_FIELDS.findall(english)), sorted(_FIELDS.findall(key[1])))

    def test_compiled_file_matches(self):
        # par QCoreApplication, comme le plugin (QTranslator.translate de PyQt refuse les accents)
        translator = QTranslator()
        self.assertTrue(translator.load(str(QM_FILE)))
        app = QCoreApplication.instance()
        app.installTranslator(translator)
        try:
            wrong = [
                (context, source)
                for context, source in self.messages
                if QCoreApplication.translate(context, source) != self.translations[(context, source)]
            ]
        finally:
            app.removeTranslator(translator)
        self.assertEqual(wrong, [])
        self.assertEqual(QCoreApplication.translate("GpfExtraction", "Département"), "Département")

    def test_plugin_loads_english_outside_french(self):
        from gpf_extraction.plugin_main import GpfExtractionPlugin

        for locale, expected in (("fr_FR", "Commune"), ("en_US", "Municipality"), ("de_DE", "Municipality")):
            with self.subTest(locale=locale), mock.patch.object(QgsApplication, "locale", return_value=locale):
                plugin = GpfExtractionPlugin(mock.MagicMock())
                try:
                    self.assertEqual(QCoreApplication.translate("GpfExtraction", "Commune"), expected)
                finally:
                    if plugin.translator:
                        QCoreApplication.removeTranslator(plugin.translator)

    def test_theme_names_stay_translated_once_a_table_is_checked(self):
        from gpf_extraction.core.models import StoredDataTable
        from gpf_extraction.gui.wdg_relations_builder import RelationsBuilderWidget

        translator = QTranslator()
        self.assertTrue(translator.load(str(QM_FILE)))
        app = QCoreApplication.instance()
        app.installTranslator(translator)
        try:
            builder = RelationsBuilderWidget()
            builder.set_tables([StoredDataTable(name="batiment", attributes={})], product="BDTOPO_FRA")
            builder.table_items()[0].setCheckState(0, Qt.CheckState.Checked)
            self.assertEqual(builder.list_tables.topLevelItem(0).text(0), "Buildings (1/1)")
        finally:
            app.removeTranslator(translator)


if __name__ == "__main__":
    unittest.main()
