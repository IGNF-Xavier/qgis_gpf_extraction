#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_alg_extract

Traitements d'extraction, avec un faux service : aucun appel réseau, aucun job réel.
"""

import sys
import tempfile
from pathlib import Path
from unittest import mock

from qgis.core import (
    QgsApplication,
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsGeometry,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.testing import start_app, unittest

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.job_registry import JobRegistry, TrackedJob
from gpf_extraction.core.models import JobResult, JobStatus, ProcessSummary, StoredDataTable

start_app()
sys.path.append(str(Path(QgsApplication.pkgDataPath()) / "python" / "plugins"))

from processing.core.Processing import Processing  # noqa: E402 - après start_app()

Processing.initialize()  # pour native:clip

from gpf_extraction.gui import dlg_job_monitor, dlg_jobs  # noqa: E402
from gpf_extraction.processing import common  # noqa: E402 - après start_app()
from gpf_extraction.processing.alg_admin import AdminBoundaryAlgorithm  # noqa: E402
from gpf_extraction.processing.alg_extract import ExtractAlgorithm  # noqa: E402
from gpf_extraction.processing.alg_retrieve import RetrieveAlgorithm, retrieve_parameters  # noqa: E402
from gpf_extraction.processing.alg_submit import SubmitAlgorithm, submit_job  # noqa: E402

LOG = "Étape 1\nErreur : colonne inconnue"
ATTRIBUTES = {"geometrie": "geometry(MultiPolygon,2154)", "nature": "character varying", "hauteur": "numeric"}
TABLE = StoredDataTable(name="batiment", attributes=ATTRIBUTES)
OTHER = StoredDataTable(name="cimetiere", attributes=ATTRIBUTES)
EXTENT = "2.3,2.4,48.8,48.9 [EPSG:4326]"


def write_gpkg(path: Path, name: str, wkt: str) -> None:
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=nom:string", name, "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt(wkt))
    layer.dataProvider().addFeatures([feature])
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", name
    QgsVectorFileWriter.writeAsVectorFormatV3(layer, str(path), QgsCoordinateTransformContext(), options)


class FakeClient:
    authcfg = "auth"

    def __init__(self, status="successful", log=LOG, error=None, refuse=None):
        self.status, self.log, self.error, self.refuse = status, log, error, list(refuse or [])
        self.log_calls = 0
        self.launched = []  # (corps, nom)
        self.deleted = []
        self.last_download_failures = []

    def list_processes(self):
        return [ProcessSummary(id="p", title="BD TOPO")]

    def get_process(self, process_id):
        return mock.Mock(title="BD TOPO", described_by_url="https://x", output_ids=["logs", "jobName"])

    def execute_named(self, process_id, body, job_name=""):
        if self.refuse:
            raise ApiRequestError("POST", "https://x/execution", self.refuse.pop(0), b"refus")
        self.launched.append((body, job_name))
        return JobStatus(job_id=f"j{len(self.launched)}", status=self.status)

    def get_job(self, job_id):
        return JobStatus(job_id=job_id, status=self.status)

    def get_job_failure_log(self, job_id):
        self.log_calls += 1
        if self.error:
            raise self.error
        return self.log

    def get_job_results(self, job_id):
        return JobResult(extract_data_href="https://x/data", logs='["10:00 ouverture","10:01 fin"]')

    def download_all_results(self, href, dest):
        path = Path(dest) / "data.gpkg"
        write_gpkg(path, "batiment", "POLYGON((2.31 48.81, 2.39 48.81, 2.39 48.89, 2.31 48.89, 2.31 48.81))")
        return [path]

    def delete_job(self, job_id):
        self.deleted.append(job_id)


class Feedback(common.GuiFeedback):
    def __init__(self, client):
        super().__init__(client=client)
        self.messages = []
        self._log = self.messages.append

    def reportError(self, error, fatalError=False):
        self.messages.append(error)

    def text(self):
        return "\n".join(self.messages)


class AlgorithmTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        JobRegistry._save([])
        self.addCleanup(JobRegistry._save, [])
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        stored = mock.Mock(srs="EPSG:2154", tables=[TABLE, OTHER])
        stored.name = ""
        styles = mock.patch("gpf_extraction.gui.job_result_loader.apply_styles")  # catalogue en ligne
        styles.start()
        self.addCleanup(styles.stop)
        patcher = mock.patch.object(common, "StoredDataClient")
        patcher.start().return_value.get.return_value = stored
        self.addCleanup(patcher.stop)

    def run_algorithm(self, algorithm, client, parameters, ok=True):
        algorithm.initAlgorithm()
        feedback = Feedback(client)
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        results, success = algorithm.run(parameters, context, feedback)
        self.assertEqual(success, ok, feedback.text() + str(feedback.error))
        return results, feedback


class TestSubmit(AlgorithmTest):
    def test_columns_filters_predicates_and_tracking(self):
        client = FakeClient(status="accepted")
        results, _ = self.run_algorithm(
            SubmitAlgorithm(),
            client,
            {
                "PROCESS_ID": "p", "TABLES": "batiment", "EXTENT": EXTENT, "JOB_NAME": "essai",
                "COLUMNS": "batiment: nature, hauteur", "FILTERS": 'batiment: "hauteur" > 10',
                "PREDICATES": [common.PREDICATES.index("Within")], "CLIP": True,
            },
        )
        self.assertEqual((results["JOB_ID"], results["STATUS"]), ("j1", "accepted"))
        body, name = client.launched[0]
        self.assertEqual(name, "essai")
        relation = body["inputs"]["relations"]["batiment"]
        self.assertEqual(sorted(relation["attributes"]), ["geometrie", "hauteur", "nature"])
        self.assertIn("ST_Within", relation["filters"])
        self.assertIn("hauteur", relation["filters"])
        self.assertNotIn("jobName", body["outputs"])
        job = JobRegistry.get_job("j1")
        self.assertEqual((job.clip_to_extent, job.requested_tables, job.comment), (True, 1, "essai"))
        self.assertTrue(job.extent_wkt.upper().startswith("POLYGON"))

    def test_a_table_line_must_be_readable_and_known(self):
        for columns, expected in (("batiment nature", "illisible"), ("route: nature", "inconnue"),
                                  ("batiment: taille", "Colonne"), ("cimetiere: nature", "non demandée")):
            client = FakeClient()
            _, feedback = self.run_algorithm(
                SubmitAlgorithm(), client,
                {"PROCESS_ID": "p", "TABLES": "batiment", "EXTENT": EXTENT, "COLUMNS": columns}, ok=False,
            )
            self.assertIn(expected, feedback.text())
            self.assertEqual(client.launched, [])

    def test_the_window_sends_its_request_unchanged_and_keeps_the_service_answer(self):
        body = {"inputs": {"relations": {"batiment": {}}, "format": "GPKG"}, "outputs": {"logs": {}}}
        client = FakeClient(status="accepted")
        job = submit_job(client, "p", body, "nom")
        self.assertEqual((job.job_id, client.launched), ("j1", [(body, "nom")]))
        self.assertEqual(JobRegistry.list_jobs(), [])  # la fenêtre inscrit elle-même le job
        with self.assertRaises(ApiRequestError) as raised:
            submit_job(FakeClient(refuse=[429]), "p", body)
        self.assertEqual((raised.exception.status_code, raised.exception.body), (429, b"refus"))
        with self.assertRaises(ConnectionError):
            broken = FakeClient()
            broken.execute_named = mock.Mock(side_effect=ConnectionError("coupure"))
            submit_job(broken, "p", body)

    def test_without_account_nothing_is_launched(self):
        algorithm = SubmitAlgorithm()
        algorithm.initAlgorithm()
        with mock.patch.object(common.PlgOptionsManager, "connected_auth_id", return_value=""):
            with self.assertRaises(QgsProcessingException) as raised:
                algorithm.processAlgorithm({"PROCESS_ID": "p"}, QgsProcessingContext(), mock.Mock(client=None))
        self.assertIn("compte", str(raised.exception))


class TestRetrieve(AlgorithmTest):
    def submit(self, client, **extra):
        self.run_algorithm(
            SubmitAlgorithm(), client, {"PROCESS_ID": "p", "TABLES": "batiment", "EXTENT": EXTENT, **extra}
        )

    def test_download_and_load(self):
        client = FakeClient()
        self.submit(client)
        results, feedback = self.run_algorithm(
            RetrieveAlgorithm(), client, {"JOB_ID": "j1", "OUTPUT_FOLDER": str(self.folder), "GPKG_NAME": "zone"}
        )
        self.assertEqual(results["FILES"], str(self.folder / "zone.gpkg"))
        self.assertFalse(results["EMPTY"])
        self.assertEqual(len(QgsProject.instance().mapLayers()), 1)
        self.assertEqual(JobRegistry.get_job("j1").downloaded_path, str(self.folder))
        self.assertIn("demandée", feedback.text())
        self.assertIn("10:00 ouverture\n10:01 fin", feedback.text())

    def test_clip_chosen_at_launch_is_applied_without_loading(self):
        client = FakeClient()
        self.submit(client, CLIP=True)
        self.run_algorithm(
            RetrieveAlgorithm(), client,
            {"JOB_ID": "j1", "OUTPUT_FOLDER": str(self.folder), "LOAD_RESULTS": False},
        )
        self.assertTrue((self.folder / "data_decoupe.gpkg").exists())
        self.assertEqual(QgsProject.instance().mapLayers(), {})

    def test_the_window_decides_the_clipping_itself(self):
        client = FakeClient()
        self.submit(client, CLIP=True)
        self.run_algorithm(
            RetrieveAlgorithm(), client, retrieve_parameters("j1", str(self.folder), False)
        )
        self.assertFalse((self.folder / "data_decoupe.gpkg").exists())

    def test_a_failed_job_writes_its_log_and_downloads_nothing(self):
        client = FakeClient(status="failed")
        _, feedback = self.run_algorithm(RetrieveAlgorithm(), client, {"JOB_ID": "j9"}, ok=False)
        self.assertIn(LOG, feedback.text())
        self.assertEqual(list(self.folder.iterdir()), [])


class TestWindow(AlgorithmTest):
    """La fenêtre de suivi et « Jobs en cours » récupèrent le résultat par le traitement."""

    ZONE = "POLYGON((2.3 48.8, 2.35 48.8, 2.35 48.85, 2.3 48.85, 2.3 48.8))"

    def monitor(self, client, add_to_project=True, clip=False):
        monitor = dlg_job_monitor.JobMonitorDialog(
            client, JobStatus(job_id="j1", status="accepted"), str(self.folder), add_to_project,
            QgsProject.instance(), 3600, "BD TOPO", 1, "zone", clip, self.ZONE, "EPSG:4326",
        )
        self.addCleanup(monitor.close)
        return monitor

    def test_the_monitor_downloads_renames_clips_and_loads(self):
        monitor = self.monitor(FakeClient(), clip=True)
        self.assertTrue((self.folder / "zone.gpkg").exists())
        self.assertTrue((self.folder / "zone_decoupe.gpkg").exists())
        self.assertEqual(len(QgsProject.instance().mapLayers()), 1)
        self.assertIn("demandée", monitor.txt_logs.toPlainText())

    def test_the_monitor_does_not_clip_when_nothing_is_added(self):
        self.monitor(FakeClient(), add_to_project=False, clip=True)
        self.assertTrue((self.folder / "zone.gpkg").exists())
        self.assertFalse((self.folder / "zone_decoupe.gpkg").exists())
        self.assertEqual(QgsProject.instance().mapLayers(), {})

    def test_the_monitor_says_when_the_download_fails(self):
        client = FakeClient()
        client.download_all_results = mock.Mock(side_effect=ConnectionError("coupure"))
        monitor = self.monitor(client)
        self.assertIn("coupure", monitor.txt_logs.toPlainText())
        self.assertEqual(QgsProject.instance().mapLayers(), {})

    def window(self, client):
        from qgis.gui import QgsMapCanvas
        from qgis.PyQt.QtWidgets import QMainWindow

        from gpf_extraction.gui.dlg_main import GpfExtractionDialog

        main_window, canvas = QMainWindow(), QgsMapCanvas()
        iface = mock.Mock()
        iface.mainWindow.return_value, iface.mapCanvas.return_value = main_window, canvas
        dialog = GpfExtractionDialog(project=QgsProject.instance(), iface=iface)
        self.addCleanup(dialog.close)
        dialog.client = client
        dialog.selected_process = mock.Mock(id="p", title="BD TOPO")
        dialog.params_widget.get_body = lambda: {
            "inputs": {"relations": {"batiment": {}}, "format": "GPKG"}, "outputs": {"logs": {}}
        }
        dialog.txt_output_folder.setText(str(self.folder))
        dialog.txt_comment.setText("essai")
        dialog.txt_gpkg_name.setText("zone")
        return dialog

    def test_the_window_launches_follows_and_loads(self):
        client = FakeClient()
        client.status = "successful"
        dialog = self.window(client)
        dialog._on_accept()
        self.addCleanup(lambda: [m.close() for m in list(dlg_job_monitor._ACTIVE_MONITORS)])
        self.assertEqual([n for _, n in client.launched], ["essai"])
        job = JobRegistry.get_job("j1")
        self.assertEqual((job.comment, job.requested_tables, job.downloaded_path), ("essai", 1, str(self.folder)))
        self.assertTrue((self.folder / "zone.gpkg").exists())
        self.assertEqual(len(QgsProject.instance().mapLayers()), 1)

    def test_the_window_shows_the_request_and_the_answer_of_a_refusal(self):
        from gpf_extraction.gui import dlg_main

        dialog = self.window(FakeClient(refuse=[500]))
        with mock.patch.object(dlg_main, "ApiErrorDialog") as error_dialog:
            dialog._on_accept()
        details = error_dialog.call_args.kwargs
        self.assertEqual((details["status_code"], details["method"], details["url"]),
                         (500, "POST", "https://x/execution"))
        self.assertEqual(details["response_body"], b"refus")
        self.assertIn("batiment", details["request_body"]["inputs"]["relations"])
        self.assertEqual(JobRegistry.list_jobs(), [])

    def test_download_from_the_jobs_list(self):
        JobRegistry.add_job(
            TrackedJob(job_id="j1", process_id="p", product_name="BD TOPO", output_dir=str(self.folder),
                       gpkg_name="zone", clip_to_extent=True, extent_wkt=self.ZONE, extent_crs="EPSG:4326",
                       last_known_status="successful", requested_tables=1)
        )
        dialog = dlg_jobs.JobsDialog(QgsProject.instance())
        self.addCleanup(dialog.close)
        dialog._client = FakeClient()
        yes = dlg_jobs.QMessageBox.StandardButton.Yes
        with mock.patch.object(dialog, "_selected_job", return_value=JobRegistry.get_job("j1")), \
                mock.patch.object(dlg_jobs.QMessageBox, "question", return_value=yes):
            dialog._download_selected()
        self.assertEqual(
            sorted(p.name for p in self.folder.iterdir() if p.suffix == ".gpkg"), ["zone.gpkg", "zone_decoupe.gpkg"]
        )
        self.assertEqual(len(QgsProject.instance().mapLayers()), 1)


    def jobs_dialog_without_folder(self, chosen):
        """« Jobs en cours » sur un job sans dossier (traitement, import) : ``chosen`` est la réponse."""
        JobRegistry.add_job(
            TrackedJob(job_id="j1", process_id="p", product_name="BD TOPO", output_dir="",
                       last_known_status="successful", requested_tables=1)
        )
        dialog = dlg_jobs.JobsDialog(QgsProject.instance())
        self.addCleanup(dialog.close)
        client = dialog._client = FakeClient()
        client.download_all_results = mock.Mock(wraps=client.download_all_results)
        no = dlg_jobs.QMessageBox.StandardButton.No
        with mock.patch.object(dialog, "_selected_job", return_value=JobRegistry.get_job("j1")), \
                mock.patch.object(dlg_jobs.QMessageBox, "question", return_value=no), \
                mock.patch.object(dlg_jobs.QFileDialog, "getExistingDirectory", return_value=chosen):
            dialog._download_selected()
        return client

    def test_the_jobs_list_asks_where_to_save_a_job_without_folder(self):
        self.jobs_dialog_without_folder(str(self.folder))
        self.assertTrue((self.folder / "data.gpkg").exists())
        self.assertEqual(JobRegistry.get_job("j1").downloaded_path, str(self.folder))

    def test_giving_up_the_folder_downloads_nothing(self):
        client = self.jobs_dialog_without_folder("")
        client.download_all_results.assert_not_called()
        self.assertFalse(JobRegistry.get_job("j1").downloaded_path)


class TestExtract(AlgorithmTest):
    def parameters(self, **extra):
        return {"PROCESS_ID": "p", "EXTENT": EXTENT, "OUTPUT_FOLDER": str(self.folder), **extra}

    def test_the_parameters_of_3_14_are_still_accepted(self):
        algorithm = ExtractAlgorithm()
        algorithm.initAlgorithm()
        names = [p.name() for p in algorithm.parameterDefinitions()]
        for name in ("PROCESS_ID", "TABLES", "ZONE", "EXTENT", "FORMAT", "MERGE", "SRS", "OUTPUT_FOLDER",
                     "LOAD_RESULTS"):
            self.assertIn(name, names)

    def test_batches_run_one_after_another_in_their_folders(self):
        client = FakeClient(refuse=[])
        results, _ = self.run_algorithm(
            ExtractAlgorithm(), client, self.parameters(BATCH_SIZE=1, GPKG_NAME="zone", JOB_NAME="essai")
        )
        self.assertEqual(results["JOB_ID"], "j1;j2")
        self.assertEqual([list(b["inputs"]["relations"]) for b, _ in client.launched], [["batiment"], ["cimetiere"]])
        self.assertEqual([n for _, n in client.launched], ["essai (lot 1/2)", "essai (lot 2/2)"])
        self.assertTrue((self.folder / "lot1" / "zone_lot1.gpkg").exists())
        self.assertTrue((self.folder / "lot2" / "zone_lot2.gpkg").exists())
        self.assertEqual(len(QgsProject.instance().mapLayers()), 2)

    def test_a_busy_service_is_waited_for_between_batches(self):
        client = FakeClient()
        real = client.execute_named
        refusals = [1]

        def busy_after_first(process_id, body, name=""):
            if client.launched and refusals:
                refusals.pop()
                raise ApiRequestError("POST", "https://x", 429, b"busy")
            return real(process_id, body, name)

        client.execute_named = busy_after_first
        with mock.patch.object(common, "_pause", return_value=True):
            results, _ = self.run_algorithm(ExtractAlgorithm(), client, self.parameters(BATCH_SIZE=1))
        self.assertEqual(results["JOB_ID"], "j1;j2")

    def test_log_of_a_failed_job(self):
        client = FakeClient(status="failed")
        _, feedback = self.run_algorithm(ExtractAlgorithm(), client, self.parameters(), ok=False)
        self.assertIn(LOG, feedback.text())
        _, feedback = self.run_algorithm(
            ExtractAlgorithm(), FakeClient(status="failed", log=""), self.parameters(), ok=False
        )
        self.assertIn("aucun journal", feedback.text())
        _, feedback = self.run_algorithm(
            ExtractAlgorithm(),
            FakeClient(status="failed", error=ApiRequestError("GET", "https://x", 410, b"")),
            self.parameters(), ok=False,
        )
        self.assertIn("indisponible", feedback.text())

    def test_a_dismissed_job_has_no_log(self):
        client = FakeClient(status="dismissed")
        self.run_algorithm(ExtractAlgorithm(), client, self.parameters(), ok=False)
        self.assertEqual(client.log_calls, 0)

    def test_cancelling_deletes_the_job(self):
        client = FakeClient(status="running")
        with mock.patch.object(common, "_pause", return_value=False):
            self.run_algorithm(ExtractAlgorithm(), client, self.parameters(), ok=False)
        self.assertEqual(client.deleted, ["j1"])
        self.assertEqual(JobRegistry.list_jobs(), [])

    def test_a_job_that_cannot_be_deleted_stays_followed(self):
        client = FakeClient(status="running")
        client.delete_job = mock.Mock(side_effect=ApiRequestError("DELETE", "https://x", 500, b""))
        with mock.patch.object(common, "_pause", return_value=False):
            self.run_algorithm(ExtractAlgorithm(), client, self.parameters(), ok=False)
        self.assertEqual([j.job_id for j in JobRegistry.list_jobs()], ["j1"])

    def test_a_refused_launch_is_not_sent_twice(self):
        client = FakeClient()
        client.execute_named = mock.Mock(side_effect=ApiRequestError("POST", "https://x", 500, b"boom"))
        self.run_algorithm(ExtractAlgorithm(), client, self.parameters(BATCH_SIZE=1), ok=False)
        client.execute_named.assert_called_once()

    def test_unknown_product_lists_the_products_and_launches_nothing(self):
        client = FakeClient()
        _, feedback = self.run_algorithm(
            ExtractAlgorithm(), client, self.parameters(PROCESS_ID="cadastre"), ok=False
        )
        self.assertIn("BD TOPO (p)", str(feedback.error))
        self.assertEqual(client.launched, [])


class TestAdminBoundary(AlgorithmTest):
    def run_search(self, parameters, ok=True):
        square = QgsGeometry.fromWkt("POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))")
        found = [
            mock.Mock(label="Loudun (86)", kind="Commune", code="86137", geometry=QgsGeometry(square)),
            mock.Mock(label="Loudenvielle (65)", kind="Commune", code="65282", geometry=QgsGeometry(square)),
            mock.Mock(label="Loudervielle (65)", kind="Commune", code="65283", geometry=QgsGeometry(square)),
        ]
        with mock.patch(
            "gpf_extraction.processing.alg_admin.AdminBoundaryClient.search",
            side_effect=lambda name: [r for r in found if r.label.lower().startswith(name.lower())],
        ):
            algorithm = AdminBoundaryAlgorithm()
            algorithm.initAlgorithm()
            feedback, context = Feedback(None), QgsProcessingContext()
            results, success = algorithm.run({"OUTPUT": "memory:", **parameters}, context, feedback)
        self.assertEqual(success, ok, feedback.text())
        return results, context, feedback

    def test_one_entity_gives_a_polygon_layer(self):
        results, context, _ = self.run_search({"NAME": "Loudun"})
        layer = context.takeResultLayer(results["OUTPUT"])
        feature = next(layer.getFeatures())
        self.assertEqual((feature["nom"], feature["code"]), ("Loudun", "86137"))

    def test_several_entities_are_listed(self):
        _, _, feedback = self.run_search({"NAME": "Loude"}, ok=False)
        self.assertIn("65282", feedback.text())
        results, _, _ = self.run_search({"NAME": "Loude", "CODE": "65283"})
        self.assertIn("OUTPUT", results)


if __name__ == "__main__":
    unittest.main()
