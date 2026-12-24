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

    def relaunch(self, client, accepted=True, name=None):
        """`name` à None : la valeur préremplie est validée telle quelle."""
        dialog = dlg_jobs.JobsDialog()
        dialog._client = client
        dialog.table.selectRow(0)

        def answer(parent, title, label, mode, text):
            return (text if name is None else name), accepted

        with mock.patch.object(dlg_jobs.QInputDialog, "getText", side_effect=answer), \
                mock.patch.object(dlg_jobs.QMessageBox, "warning") as warning:
            dialog._relaunch_selected()
        return warning

    def test_same_request_is_sent_and_tracked(self):
        client = FakeClient()
        self.relaunch(client)
        process_id, body, name = client.sent[0]
        self.assertEqual((process_id, name), ("p", "Commune A"))
        self.assertEqual(body, {"inputs": INPUTS, "outputs": {"logs": {}, "summary": {}, "extractedData": {}}})
        job = self.added[0]
        self.assertEqual((job.job_id, job.output_dir, job.downloaded_path), ("new", "C:/sortie", None))
        self.assertEqual(job.relaunched_from, "old")

    def test_link_is_shown_on_both_rows(self):
        again = TrackedJob(job_id="new-job-id", relaunched_from="old")
        with mock.patch.object(dlg_jobs.JobRegistry, "list_jobs", return_value=[ORIGINAL, again]):
            dialog = dlg_jobs.JobsDialog()
        table = dialog.table
        notes = {table.item(r, 2).text(): table.item(r, 4) for r in range(table.rowCount())}
        self.assertEqual(notes["old"].text(), "Relancé : job new-job-")
        self.assertEqual(notes["old"].toolTip(), "Relancé : job new-job-id")
        self.assertEqual(notes["new-job-id"].text(), "Relance du job old")

    def test_new_name_is_sent_and_tracked(self):
        client = FakeClient()
        self.relaunch(client, name="  Commune A, deuxième essai ")
        self.assertEqual(client.sent[0][2], "Commune A, deuxième essai")
        self.assertEqual(self.added[0].comment, "Commune A, deuxième essai")

    def test_name_can_be_cleared(self):
        client = FakeClient()
        self.relaunch(client, name="")
        self.assertEqual((client.sent[0][2], self.added[0].comment), ("", ""))

    def test_nothing_is_sent_without_confirmation(self):
        client = FakeClient()
        self.relaunch(client, accepted=False)
        self.assertEqual((client.sent, self.added), ([], []))

    def test_busy_account_is_explained(self):
        client = FakeClient(error=ApiRequestError("POST", "https://x", 429, b"too-many-jobs"))
        warning = self.relaunch(client)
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


class CancelClient(LogClient):
    def __init__(self, delete_error=None):
        super().__init__(status="running")
        self.delete_error = delete_error

    def delete_job(self, job_id):
        if self.delete_error:
            raise self.delete_error


class TestMonitorCancel(unittest.TestCase):
    def cancel(self, delete_error=None, pending=0):
        mocks = {}
        for target, name in (
            (dlg_job_monitor.JobRegistry, "update_job"),
            (dlg_job_monitor.JobRegistry, "remove_job"),
            (dlg_job_monitor.JobRegistry, "ignore_job"),
            (dlg_job_monitor.BatchQueue, "clear"),
            (dlg_job_monitor.BatchQueue, "pending_count"),
        ):
            patcher = mock.patch.object(target, name)
            mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)
        mocks["pending_count"].return_value = pending
        monitor = dlg_job_monitor.JobMonitorDialog(
            CancelClient(delete_error), JobStatus(job_id="j1", status="accepted"), None, False, None
        )
        self.addCleanup(monitor.done, 0)
        monitor._cancel_or_close()
        return monitor, mocks

    def test_accepted_cancel_forgets_the_job(self):
        monitor, mocks = self.cancel()
        mocks["remove_job"].assert_called_once_with("j1")
        mocks["ignore_job"].assert_called_once_with("j1")
        self.assertFalse(monitor._timer.isActive())

    def test_refused_cancel_keeps_following_the_job(self):
        for error in (ApiRequestError("DELETE", "u", 500), ConnectionError("coupure")):
            monitor, mocks = self.cancel(error)
            mocks["remove_job"].assert_not_called()
            mocks["ignore_job"].assert_not_called()
            mocks["clear"].assert_not_called()
            self.assertTrue(monitor._timer.isActive())
            self.assertIn(str(error), monitor.txt_logs.toPlainText())

    def test_refused_cancel_drops_the_following_batches(self):
        monitor, mocks = self.cancel(ApiRequestError("DELETE", "u", 500), pending=2)
        mocks["clear"].assert_called_once_with()
        self.assertIn("lots suivants", monitor.txt_logs.toPlainText())

    def test_job_unknown_to_the_server_is_forgotten(self):
        monitor, mocks = self.cancel(ApiRequestError("DELETE", "u", 404))
        mocks["remove_job"].assert_called_once_with("j1")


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


class TestJobsList(unittest.TestCase):
    def test_newest_first_and_cancelled_is_not_failed(self):
        jobs = [
            TrackedJob(job_id="ancien", created_iso="2026-12-01T10:00:00Z", last_known_status="failed"),
            TrackedJob(job_id="récent", created_iso="2026-12-20T08:00:00+00:00", last_known_status="dismissed"),
            TrackedJob(job_id="sans-date", created_iso=""),
            TrackedJob(job_id="milieu", created_iso="2026-12-10T12:00:00.123456Z"),
        ]
        with mock.patch.object(dlg_jobs.JobRegistry, "list_jobs", return_value=jobs):
            dialog = dlg_jobs.JobsDialog()
        table = dialog.table
        self.assertEqual([table.item(r, 2).text() for r in range(4)], ["récent", "milieu", "ancien", "sans-date"])
        self.assertEqual((table.item(0, 3).text(), table.item(2, 3).text()), ("Annulé", "Échoué (failed)"))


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

    def test_a_repeated_server_message_is_written_once(self):
        monitor = self.monitor(LogClient())
        monitor.txt_logs.clear()
        for message in ("en file", "en file", "en cours", "en cours", "en file"):
            monitor._append_poll_message(message)
        self.assertEqual(monitor.txt_logs.toPlainText().split("\n"), ["en file", "en cours", "en file"])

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
