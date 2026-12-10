#! python3  # noqa E265

"""
    Traduction d'une expression QGIS en filtre SQL pour le service d'extraction.

    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_expression_sql
"""

from qgis.testing import start_app, unittest

from gpf_extraction.core.expression_sql import expression_to_sql
from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.relations import table_attribute_filter

start_app()

TYPES = {
    "hauteur": "double precision",
    "nature": "character varying",
    "etat": "character varying",
    "nom": "character varying",
    "Nb Logts": "integer",
    "geometrie": "geometry(MultiPolygon,2154)",
}


class TestExpressionSql(unittest.TestCase):
    def test_translations(self):
        cases = {
            '"hauteur" > 10': "hauteur > 10",
            '"hauteur" >= 2.5 AND "nom" IS NOT NULL': "(hauteur >= 2.5) AND (nom IS NOT NULL)",
            '("hauteur" > 10 OR "nature" ILIKE \'Égl%\') AND "etat" IN (\'En service\', \'En projet\')':
                "((hauteur > 10) OR (nature ILIKE 'Égl%')) AND (etat IN ('En service', 'En projet'))",
            '"etat" NOT IN (\'Ruine\')': "etat NOT IN ('Ruine')",
            '"nom" = \'L\'\'Haÿ-les-Roses\'': "nom = 'L''Haÿ-les-Roses'",
            'NOT ("hauteur" < 3)': "NOT (hauteur < 3)",
            '"hauteur" BETWEEN 3 AND 10': "hauteur BETWEEN 3 AND 10",
            '"hauteur" NOT BETWEEN 3 AND 10': "hauteur NOT BETWEEN 3 AND 10",
            'lower("nom") LIKE \'%gare%\'': "lower(nom) LIKE '%gare%'",
            'length("nom") > 3': "char_length(nom) > 3",
            '"nom" IS NULL': "nom IS NULL",
            '"etat" IS \'Ruine\'': "etat IS NOT DISTINCT FROM 'Ruine'",
            '"nature" || \' \' || "nom" = \'Église Saint-Paul\'': "((nature || ' ') || nom) = 'Église Saint-Paul'",
            '"Nb Logts" > 2': '"Nb Logts" > 2',
            '"hauteur" * 2 > 10': "(hauteur * 2) > 10",
        }
        for expression, sql in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(expression_to_sql(expression, TYPES), sql)

    def test_refusals(self):
        cases = {
            "": "vide",
            '"hauteur" >': "invalide",
            '"inconnue" = 1': "inconnue",
            "$area > 10": "non prise en charge",
            'to_date("nom") > \'2024-01-01\'': "to_date",
            '"nom" ~ \'^A\'': "expression régulière",
            'intersects($geometry, geom_from_wkt(\'POINT(0 0)\'))': "non prise en charge",
            '"geometrie" IS NULL': "géométrie",
            '"hauteur" % 2 = 0': "modulo",
        }
        for expression, message in cases.items():
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError) as ctx:
                    expression_to_sql(expression, TYPES)
                self.assertIn(message, str(ctx.exception))

    def test_table_option_expression_wins_over_conditions(self):
        table = StoredDataTable(name="batiment", attributes=TYPES)
        options = {
            "expression": '"hauteur" > 10',
            "conditions": [{"column": "hauteur", "op": "lt", "value": "3"}],
        }
        self.assertEqual(table_attribute_filter(table, options), "hauteur > 10")
        self.assertEqual(
            table_attribute_filter(table, {"conditions": options["conditions"] * 2, "match": "or"}),
            "(hauteur < 3) OR (hauteur < 3)",
        )


if __name__ == "__main__":
    unittest.main()
