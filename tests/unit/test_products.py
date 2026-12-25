#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.unit.test_products
"""

import unittest
from types import SimpleNamespace

from gpf_extraction.core.products import resolve_product


def product(identifier, title):
    return SimpleNamespace(id=identifier, title=title)


FRA_JUIN = product("a_1", "Extraction Vecteur depuis BDTOPO_FRA_2026-06-15")
FRA_SEPT = product("a_2", "Extraction Vecteur depuis BDTOPO_FRA_2026-09-15")
DIFF = product("a_3", "Extraction Vecteur depuis BDTOPO® Différentielle - millésime 15-06-2026")
FORET = product("a_4", "Extraction Vecteur depuis BDFORET® - millésime 01-01-2026")
ALL = [FRA_JUIN, FRA_SEPT, DIFF, FORET]


class TestResolveProduct(unittest.TestCase):
    def test_identifier(self):
        self.assertEqual(resolve_product(ALL, " a_1 ")[0], FRA_JUIN)

    def test_part_of_the_title_without_the_trademark_sign(self):
        self.assertEqual(resolve_product(ALL, "bdforet")[0], FORET)

    def test_latest_edition_of_the_same_product(self):
        self.assertEqual(resolve_product(ALL, "BDTOPO_FRA")[0], FRA_SEPT)

    def test_ambiguous_name_proposes_the_matching_products(self):
        found, candidates = resolve_product(ALL, "BDTOPO")
        self.assertIsNone(found)
        self.assertEqual(candidates, [FRA_JUIN, FRA_SEPT, DIFF])

    def test_unknown_or_empty_name_proposes_everything(self):
        self.assertEqual(resolve_product(ALL, "cadastre"), (None, ALL))
        self.assertEqual(resolve_product(ALL, "  "), (None, ALL))


if __name__ == "__main__":
    unittest.main()
