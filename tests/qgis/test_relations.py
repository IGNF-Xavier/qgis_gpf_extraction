#! python3  # noqa E265

"""
    Construction de `relations` avec colonnes choisies et filtre attributaire.

    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_relations
"""

from qgis.core import QgsGeometry, QgsRectangle
from qgis.testing import unittest

from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.relations import (
    build_relations,
    compute_fit,
    extent_sql_expression,
    other_bytes,
    table_attributes,
)

BATIMENT = StoredDataTable(
    name="batiment",
    attributes={"cleabs": "character varying", "nature": "character varying", "hauteur": "double precision",
                "geometrie": "geometry(MultiPolygonZ,2154)"},
)
COMMUNE = StoredDataTable(name="commune", attributes={"nom": "character varying", "geometrie": "geometry(MultiPolygon,2154)"})
SANS_GEOM = StoredDataTable(name="lien", attributes={"a": "integer", "b": "integer"})

ENVELOPE = "ST_MakeEnvelope(0.0, 0.0, 10.0, 10.0, 2154)"


class TestRelations(unittest.TestCase):
    def test_default_is_unchanged(self):
        """Sans options : toutes les colonnes et le seul filtre spatial, comme avant."""
        expr = extent_sql_expression(None, QgsRectangle(0, 0, 10, 10), 2154)
        self.assertEqual(expr, ENVELOPE)
        value = build_relations([BATIMENT, SANS_GEOM], expr, ["Intersects"])
        self.assertEqual(value["batiment"]["attributes"], ["cleabs", "nature", "hauteur", "geometrie"])
        self.assertEqual(value["batiment"]["filters"], f"ST_Intersects(geometrie, {ENVELOPE})")
        self.assertNotIn("filters", value["lien"])

    def test_columns_keep_geometry_and_order(self):
        options = {"attributes": ["hauteur", "cleabs"]}
        self.assertEqual(table_attributes(BATIMENT, options), ["cleabs", "hauteur", "geometrie"])

    def test_attribute_filter_is_anded(self):
        options = {"batiment": {"conditions": [{"column": "hauteur", "op": "gt", "value": "10"}]}}
        value = build_relations([BATIMENT, COMMUNE], ENVELOPE, ["Intersects"], options)
        self.assertEqual(value["batiment"]["filters"], f"(ST_Intersects(geometrie, {ENVELOPE})) AND (hauteur > 10)")
        self.assertEqual(value["commune"]["filters"], f"ST_Intersects(geometrie, {ENVELOPE})")

    def test_attribute_filter_without_geometry(self):
        options = {"lien": {"conditions": [{"column": "a", "op": "in", "value": "1;2"}]}}
        value = build_relations([SANS_GEOM], ENVELOPE, ["Intersects"], options)
        self.assertEqual(value["lien"]["filters"], "a IN (1, 2)")

    def test_invalid_filter_raises_or_is_skipped(self):
        options = {"batiment": {"conditions": [{"column": "hauteur", "op": "gt", "value": "haut"}]}}
        with self.assertRaisesRegex(ValueError, "^batiment — hauteur : "):
            build_relations([BATIMENT], ENVELOPE, ["Intersects"], options)
        errors = []
        value = build_relations([BATIMENT], ENVELOPE, ["Intersects"], options, on_error=lambda *a: errors.append(a))
        self.assertEqual(value["batiment"]["filters"], f"ST_Intersects(geometrie, {ENVELOPE})")
        self.assertEqual(len(errors), 1)

    def test_budget_counts_columns_and_filters(self):
        base = other_bytes([BATIMENT])
        fewer = other_bytes([BATIMENT], {"batiment": {"attributes": ["nature"]}})
        filtered = other_bytes([BATIMENT], {"batiment": {"conditions": [{"column": "nature", "op": "eq", "value": "Église"}]}})
        self.assertLess(fewer, base)
        self.assertEqual(filtered - base, len("nature = 'Église'"))

    def test_fit_expression_is_twkb(self):
        square = QgsGeometry.fromWkt("POLYGON((0 0, 1000 0, 1000 1000, 0 1000, 0 0))")
        fit = compute_fit(square, 2154, "auto", 50_000)
        expr = extent_sql_expression(fit, square.boundingBox(), 2154)
        self.assertTrue(expr.startswith("ST_SetSRID(ST_GeomFromTWKB(decode('"), expr)
        self.assertTrue(expr.endswith("','hex')), 2154)"), expr)


if __name__ == "__main__":
    unittest.main()
