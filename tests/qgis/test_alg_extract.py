#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_alg_extract

Algorithme de traitement quand le job échoue, avec un faux client : aucun appel réseau, aucun job lancé.
"""

from unittest import mock

from qgis.core import QgsProcessingContext, QgsProcessingException
from qgis.testing import start_app, unittest

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.models import JobStatus, ProcessSummary, StoredDataTable

start_app()

from gpf_extraction.processing import alg_extract  # noqa: E402 - après start_app()

LOG = "Étape 1\nErreur : colonne inconnue"
TABLE = StoredDataTable(name="batiment", attributes={"geometrie": "geometry(MultiPolygon,2154)"})


class FakeClient:
    def __init__(self, status="failed", log=LOG, error=None):
        self.status, self.log, self.error = status, log, error
        self.log_calls = 0

    def list_processes(self):
        return [ProcessSummary(id="p", title="BD TOPO")]

    def get_process(self, process_id):
        return mock.Mock(title="BD TOPO", described_by_url="https://x", output_ids=["logs"])

    def execute(self, process_id, body):
        return JobStatus(job_id="j1", status=self.status)

    def get_job_failure_log(self, job_id):
        self.log_calls += 1
        if self.error:
            raise self.error
        return self.log


class TestFailedJob(unittest.TestCase):
    def run_algorithm(self, client):
        feedback = mock.Mock()
        stored = mock.Mock(srs="EPSG:2154", tables=[TABLE])
        algorithm = alg_extract.ExtractAlgorithm()
        algorithm.initAlgorithm()
        with mock.patch.object(alg_extract.PlgOptionsManager, "connected_auth_id", return_value="auth"), \
                mock.patch.object(alg_extract, "ExtractionApiClient", return_value=client), \
                mock.patch.object(alg_extract, "StoredDataClient") as stored_client:
            stored_client.return_value.get.return_value = stored
            with self.assertRaises(QgsProcessingException) as raised:
                algorithm.processAlgorithm(
                    {"PROCESS_ID": "p", "EXTENT": "2.3,2.4,48.8,48.9 [EPSG:4326]"},
                    QgsProcessingContext(),
                    feedback,
                )
        self.assertIn("échoué", str(raised.exception))
        return feedback

    def messages(self, method):
        return "\n".join(c.args[0] for c in method.call_args_list)

    def test_log_is_written_to_the_processing_log(self):
        feedback = self.run_algorithm(FakeClient())
        self.assertIn(LOG, self.messages(feedback.reportError))

    def test_missing_or_unavailable_log_is_said(self):
        feedback = self.run_algorithm(FakeClient(log=""))
        self.assertIn("aucun journal", self.messages(feedback.pushInfo))
        feedback = self.run_algorithm(FakeClient(error=ApiRequestError("GET", "https://x", 410, b"")))
        self.assertIn("indisponible", self.messages(feedback.pushWarning))

    def test_unknown_product_lists_the_products_and_launches_nothing(self):
        client = FakeClient()
        client.execute = mock.Mock()
        algorithm = alg_extract.ExtractAlgorithm()
        algorithm.initAlgorithm()
        with mock.patch.object(alg_extract.PlgOptionsManager, "connected_auth_id", return_value="auth"), \
                mock.patch.object(alg_extract, "ExtractionApiClient", return_value=client):
            with self.assertRaises(QgsProcessingException) as raised:
                algorithm.processAlgorithm({"PROCESS_ID": "cadastre"}, QgsProcessingContext(), mock.Mock())
        self.assertIn("BD TOPO (p)", str(raised.exception))
        client.execute.assert_not_called()

    def test_cancelled_job_has_no_log(self):
        client = FakeClient(status="dismissed")
        self.run_algorithm(client)
        self.assertEqual(client.log_calls, 0)


if __name__ == "__main__":
    unittest.main()
