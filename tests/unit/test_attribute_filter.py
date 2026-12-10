#! python3  # noqa: E265

"""Filtre attributaire : cas partagés avec l'interface web (tests/fixtures/attribute_filter_cases.json)."""

import json
import unittest
from pathlib import Path

from gpf_extraction.core.attribute_filter import (
    build_condition,
    category,
    combine_conditions,
    conditions_sql,
    count_conditions,
    merge_filters,
    operators_for,
)

CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "attribute_filter_cases.json").read_text(encoding="utf-8")
)


class TestAttributeFilter(unittest.TestCase):
    def test_categories(self):
        for pg_type, expected in CASES["categories"]:
            with self.subTest(pg_type=pg_type):
                self.assertEqual(category(pg_type), expected)

    def test_conditions(self):
        for case in CASES["conditions"]:
            with self.subTest(case=case):
                if case.get("error"):
                    with self.assertRaises(ValueError):
                        build_condition(case["column"], case["type"], case["op"], case["value"])
                else:
                    self.assertEqual(build_condition(case["column"], case["type"], case["op"], case["value"]), case["sql"])

    def test_combine_and_merge(self):
        for case in CASES["combine"]:
            self.assertEqual(combine_conditions(case["clauses"]), case["sql"])
        for case in CASES["merge"]:
            self.assertEqual(merge_filters(case["spatial"], case["attribute"]), case["sql"])

    def test_trees(self):
        for case in CASES["trees"]:
            with self.subTest(case=case):
                if case.get("error"):
                    with self.assertRaises(ValueError):
                        conditions_sql(case["items"], CASES["tree_types"], case["match"])
                else:
                    self.assertEqual(conditions_sql(case["items"], CASES["tree_types"], case["match"]), case["sql"])
        self.assertEqual(count_conditions(CASES["trees"][2]["items"]), 4)

    def test_operators_for_geometry_is_empty(self):
        self.assertEqual(operators_for("geometry(Point,2154)"), [])
        self.assertIn("contains", operators_for("text"))
        self.assertNotIn("contains", operators_for("integer"))

    def test_conditions_sql_names_the_column(self):
        types = {"hauteur": "double precision", "nom": "text"}
        self.assertEqual(
            conditions_sql([{"column": "hauteur", "op": "gt", "value": "10"}, {"column": "nom", "op": "notnull"}], types),
            "(hauteur > 10) AND (nom IS NOT NULL)",
        )
        with self.assertRaisesRegex(ValueError, "^hauteur : "):
            conditions_sql([{"column": "hauteur", "op": "gt", "value": "x"}], types)
        self.assertIsNone(conditions_sql([], types))


if __name__ == "__main__":
    unittest.main()
