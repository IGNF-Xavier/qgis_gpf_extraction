#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.unit.test_file_names
"""

import tempfile
import unittest
from pathlib import Path

from gpf_extraction.core.file_names import free_path


class TestFreePath(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.folder = Path(self._folder.name)

    def tearDown(self):
        self._folder.cleanup()

    def touch(self, name):
        (self.folder / name).write_bytes(b"x")

    def free(self, name, **options):
        return free_path(self.folder / name, **options).name

    def test_unused_name_is_kept(self):
        self.assertEqual(self.free("zone.gpkg"), "zone.gpkg")

    def test_taken_names_are_numbered(self):
        self.touch("zone.gpkg")
        self.touch("zone_2.gpkg")
        self.assertEqual(self.free("zone.gpkg"), "zone_3.gpkg")

    def test_server_names_keep_their_table(self):
        self.touch("schema.departement.gpkg")
        self.touch("data.gpkg")
        self.assertEqual(self.free("schema.departement.gpkg", keep_table=True), "schema_2.departement.gpkg")
        self.assertEqual(self.free("data.gpkg", keep_table=True), "data_2.gpkg")

    def test_file_being_renamed_does_not_count(self):
        self.touch("zone.gpkg")
        self.touch("zone_2.gpkg")
        self.assertEqual(self.free("zone.gpkg", own=self.folder / "zone_2.gpkg"), "zone_2.gpkg")


if __name__ == "__main__":
    unittest.main()
