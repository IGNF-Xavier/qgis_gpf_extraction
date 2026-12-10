#! python3  # noqa: E265

"""Classement des tables par thème : cas partagés avec l'interface web (tests/fixtures/table_themes_cases.json)."""

import json
import unittest
from pathlib import Path

from gpf_extraction.core.table_themes import group_tables, load_catalog, product_entry

CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "table_themes_cases.json").read_text(encoding="utf-8")
)


class TestTableThemes(unittest.TestCase):
    def test_cases(self):
        for case in CASES["cases"]:
            with self.subTest(product=case["product"]):
                groups = group_tables(case["tables"], case["product"])
                expected = case["groups"]
                self.assertEqual(groups, None if expected is None else [tuple(g) for g in expected])

    def test_every_bdtopo_service_table_has_a_theme(self):
        """Les 59 tables proposées par le service (BDTOPO_FRA, septembre 2026) sont toutes classées."""
        groups = group_tables(CASES["bdtopo_service_tables"], "BDTOPO_FRA_2026-09-15")
        self.assertNotIn("Autres", [name for name, _ in groups])
        self.assertEqual(sum(len(members) for _, members in groups), 59)
        self.assertEqual(len(groups), 9)

    def test_no_table_in_two_themes(self):
        for entry in load_catalog()["products"]:
            tables = [t for theme in entry["themes"] for t in theme["tables"]]
            self.assertEqual(len(tables), len(set(tables)), entry["name"])

    def test_product_entry(self):
        self.assertEqual(product_entry("BD TOPO®")["name"], "BD TOPO®")
        self.assertIsNone(product_entry("BD CARTO®"))


if __name__ == "__main__":
    unittest.main()
