#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_jobs_dialog

« Relancer » et la détection d'une connexion périmée, avec un faux client et un registre en mémoire :
aucun appel réseau, aucun réglage QGIS modifié.
"""

from unittest import mock

from qgis.testing import start_app, unittest

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.job_registry import TrackedJob
from gpf_extraction.core.models import JobStatus
from gpf_extraction.toolbelt.preferences import PlgOptionsManager, PlgSettingsStructure

start_app()

from gpf_extraction.gui import dlg_jobs  # noqa: E402 - après start_app()

INPUTS = {"relations": {"batiment": {"attributes": ["fid"], "filters": "x"}}, "format": "GPKG", "append": True}
ORIGINAL = TrackedJob(
    job_id="old", process_id="p", comment="Commune A", output_dir="C:/sortie",
    downloaded_path="C:/sortie/a.gpkg", last_known_status="successful",
)


class FakeProcess:
    id = "p"
    title = "BD TOPO"
    output_ids = ["logs", "summary", "extractedData", "jobName"]


class FakeClient:
    def __init__(self, error=None):
        self.sent = []
        self.error = error

    def get_job(self, job_id):
        return JobStatus(job_id=job_id, status="successful", process_id="p")

    def get_job_inputs(self, job_id):
        return INPUTS

    def get_process(self, process_id):
        return FakeProcess()

    def execute_named(self, process_id, body, job_name=""):
        if self.error:
            raise self.error
        self.sent.append((process_id, body, job_name))
        return JobStatus(job_id="new", status="accepted")


class TestRelaunch(unittest.TestCase):
    def setUp(self):
        self.added = []
        registry = mock.patch.multiple(
            dlg_jobs.JobRegistry,
            list_jobs=mock.Mock(return_value=[ORIGINAL]),
            add_job=mock.Mock(side_effect=self.added.append),
        )
        registry.start()
        self.addCleanup(registry.stop)

    def relaunch(self, client, answer):
        dialog = dlg_jobs.JobsDialog()
        dialog._client = client
        dialog.table.selectRow(0)
        with mock.patch.object(dlg_jobs.QMessageBox, "question", return_value=answer), \
                mock.patch.object(dlg_jobs.QMessageBox, "warning") as warning:
            dialog._relaunch_selected()
        return warning

    def test_same_request_is_sent_and_tracked(self):
        client = FakeClient()
        self.relaunch(client, dlg_jobs.QMessageBox.StandardButton.Yes)
        process_id, body, name = client.sent[0]
        self.assertEqual((process_id, name), ("p", "Commune A"))
        self.assertEqual(body, {"inputs": INPUTS, "outputs": {"logs": {}, "summary": {}, "extractedData": {}}})
        job = self.added[0]
        self.assertEqual((job.job_id, job.output_dir, job.downloaded_path), ("new", "C:/sortie", None))

    def test_nothing_is_sent_without_confirmation(self):
        client = FakeClient()
        self.relaunch(client, dlg_jobs.QMessageBox.StandardButton.No)
        self.assertEqual((client.sent, self.added), ([], []))

    def test_busy_account_is_explained(self):
        client = FakeClient(error=ApiRequestError("POST", "https://x", 429, b"too-many-jobs"))
        warning = self.relaunch(client, dlg_jobs.QMessageBox.StandardButton.Yes)
        self.assertIn("déjà en cours", warning.call_args[0][2])
        self.assertEqual(self.added, [])


class TestConnectedAuthId(unittest.TestCase):
    def test_a_deleted_configuration_counts_as_not_connected(self):
        settings = PlgSettingsStructure(qgis_auth_id="gone123")
        with mock.patch.object(PlgOptionsManager, "get_plg_settings", return_value=settings):
            self.assertEqual(PlgOptionsManager.connected_auth_id(), "")


if __name__ == "__main__":
    unittest.main()
