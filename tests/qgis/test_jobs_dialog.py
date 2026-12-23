#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_jobs_dialog

« Relancer », le journal d'un job en échec et la détection d'une connexion périmée, avec un faux client et un registre en mémoire :
aucun appel réseau, aucun réglage QGIS modifié.
"""

from dataclasses import replace
from unittest import mock

from qgis.PyQt.QtWidgets import QApplication, QPushButton
from qgis.testing import start_app, unittest

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.job_registry import TrackedJob
from gpf_extraction.core.models import JobStatus
from gpf_extraction.toolbelt.preferences import PlgOptionsManager, PlgSettingsStructure

start_app()

from gpf_extraction.gui import dlg_job_monitor, dlg_jobs  # noqa: E402 - après start_app()
from gpf_extraction.gui.dlg_job_log import JobLogDialog  # noqa: E402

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


LOG = "Étape 1\nErreur : colonne inconnue"


class LogClient:
    def __init__(self, status="failed", log=LOG, error=None):
        self.status, self.log, self.error = status, log, error
        self.log_calls = 0

    def get_job(self, job_id):
        return JobStatus(job_id=job_id, status=self.status)

    def get_job_failure_log(self, job_id):
        self.log_calls += 1
        if self.error:
            raise self.error
        return self.log


class TestJobsDialogLog(unittest.TestCase):
    def dialog(self, status, client=None):
        job = replace(ORIGINAL, last_known_status=status, downloaded_path=None)
        registry = mock.patch.multiple(
            dlg_jobs.JobRegistry,
            list_jobs=mock.Mock(return_value=[job]),
            get_job=mock.Mock(return_value=job),
        )
        registry.start()
        self.addCleanup(registry.stop)
        dialog = dlg_jobs.JobsDialog()
        dialog._client = client
        dialog.table.selectRow(0)
        return dialog

    def test_button_only_for_a_failed_job(self):
        for status in ("failed", "successful", "running", "dismissed"):
            dialog = self.dialog(status)  # gardé en vie tant que le bouton est lu
            self.assertEqual(dialog.btn_log.isEnabled(), status == "failed", status)

    def test_log_is_shown(self):
        dialog = self.dialog("failed", LogClient())
        with mock.patch.object(dlg_jobs, "JobLogDialog") as log_dialog:
            dialog._show_log_selected()
        self.assertEqual(log_dialog.call_args[0], ("old", LOG))

    def test_no_log_or_refusal_is_explained(self):
        for client, box in (
            (LogClient(log=""), "information"),
            (LogClient(error=ApiRequestError("GET", "https://x", 410, b"")), "warning"),
        ):
            dialog = self.dialog("failed", client)
            with mock.patch.object(dlg_jobs, "JobLogDialog") as log_dialog, \
                    mock.patch.object(dlg_jobs.QMessageBox, box) as message:
                dialog._show_log_selected()
            message.assert_called_once()
            log_dialog.assert_not_called()

    def test_log_dialog_copies_the_log(self):
        dialog = JobLogDialog("old", LOG)
        self.assertTrue(dialog.txt_log.isReadOnly())
        dialog.btn_copy.click()
        self.assertEqual(QApplication.clipboard().text(), LOG)


class TestMonitorLog(unittest.TestCase):
    def monitor(self, client):
        # Ni réglages modifiés, ni lot suivant lancé, ni notification.
        for target, name in (
            (dlg_job_monitor.JobRegistry, "update_job"),
            (dlg_job_monitor.JobMonitorDialog, "_continue_batches"),
            (dlg_job_monitor.JobMonitorDialog, "_notify"),
        ):
            patcher = mock.patch.object(target, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        monitor = dlg_job_monitor.JobMonitorDialog(
            client, JobStatus(job_id="j1", status="accepted"), None, False, None
        )
        self.addCleanup(monitor.done, 0)
        return monitor

    def copy_buttons(self, monitor):
        return [b for b in monitor.findChildren(QPushButton) if b.text() == "Copier le journal"]

    def test_failed_job_shows_a_copyable_log(self):
        monitor = self.monitor(LogClient())
        self.assertIn(LOG, monitor.txt_logs.toPlainText())
        self.copy_buttons(monitor)[0].click()
        self.assertEqual(QApplication.clipboard().text(), LOG)

    def test_unavailable_log_is_said(self):
        monitor = self.monitor(LogClient(error=ConnectionError("coupure")))
        self.assertIn("coupure", monitor.txt_logs.toPlainText())
        self.assertEqual(self.copy_buttons(monitor), [])

    def test_cancelled_job_has_no_log(self):
        client = LogClient(status="dismissed")
        monitor = self.monitor(client)
        self.assertEqual(client.log_calls, 0)
        self.assertEqual(self.copy_buttons(monitor), [])


class TestConnectedAuthId(unittest.TestCase):
    def test_a_deleted_configuration_counts_as_not_connected(self):
        settings = PlgSettingsStructure(qgis_auth_id="gone123")
        with mock.patch.object(PlgOptionsManager, "get_plg_settings", return_value=settings):
            self.assertEqual(PlgOptionsManager.connected_auth_id(), "")


if __name__ == "__main__":
    unittest.main()
