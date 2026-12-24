#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_api_client

Client de l'API d'extraction avec un réseau simulé : aucun appel réel, aucun job lancé.
"""

import json
import tempfile
from pathlib import Path

from qgis.testing import start_app, unittest

from gpf_extraction.core.atom_feed import DownloadEntry
from gpf_extraction.core.exceptions import ApiRequestError, JobFailedError
from gpf_extraction.core.extraction_api_client import ExtractionApiClient
from gpf_extraction.network.http_client import HttpResponse

start_app()


def response(status, payload):
    return HttpResponse(status_code=status, body=json.dumps(payload).encode("utf-8"), headers={})


class FakeNetwork:
    def __init__(self, pages=(), post_statuses=()):
        self.pages = list(pages)
        self.post_statuses = list(post_statuses)
        self.gets = []
        self.posts = []

    def get(self, url, **_kwargs):
        self.gets.append(url)
        index = int(url.split("page=")[1].split("&")[0]) - 1
        links = [{"rel": "next"}] if index + 1 < len(self.pages) else []
        return response(200, {"jobs": self.pages[index], "links": links})

    def request_json(self, method, url, body):
        self.posts.append(body)
        status = self.post_statuses.pop(0) if self.post_statuses else 201
        return response(status, {"jobID": "j", "status": "accepted"})


def client(network):
    api = ExtractionApiClient(authcfg="")
    api._network = network
    return api


def job(number):
    return {"jobID": f"j{number}", "status": "successful", "created": f"2026-01-{number:02d}T00:00:00Z"}


BODY = {"inputs": {"format": "GPKG"}, "outputs": {"extractedData": {}}}


class AnsweringNetwork:
    """Répond toujours la même chose."""

    def __init__(self, status, payload):
        self.answer = response(status, payload)
        self.gets = []

    def get(self, url, **_kwargs):
        self.gets.append(url)
        return self.answer


FAILED_PAYLOAD = {"title": "Job en erreur", "status": 500, "detail": "Étape 1\nErreur : colonne inconnue\n"}


class TestJobFailureLog(unittest.TestCase):
    def test_log_is_the_detail_of_the_error(self):
        network = AnsweringNetwork(500, FAILED_PAYLOAD)
        self.assertEqual(client(network).get_job_failure_log("j1"), "Étape 1\nErreur : colonne inconnue")
        self.assertTrue(network.gets[0].endswith("/jobs/j1/results"))

    def test_results_of_a_failed_job_keep_the_log(self):
        with self.assertRaises(JobFailedError) as raised:
            client(AnsweringNetwork(500, FAILED_PAYLOAD)).get_job_results("j1")
        self.assertIn("colonne inconnue", raised.exception.log)

    def test_a_missing_job_is_an_error_not_a_log(self):
        for status in (401, 404, 410):
            with self.assertRaises(ApiRequestError) as raised:
                client(AnsweringNetwork(status, {"detail": "non"})).get_job_failure_log("j1")
            self.assertEqual(raised.exception.status_code, status)
        with self.assertRaises(JobFailedError) as raised:
            client(AnsweringNetwork(410, {"detail": "supprimé"})).get_job_results("j1")
        self.assertEqual(raised.exception.log, "")

    def test_successful_answer_gives_its_logs(self):
        self.assertEqual(client(AnsweringNetwork(200, {"logs": "fin"})).get_job_failure_log("j1"), "fin")


class TestApiClient(unittest.TestCase):
    def test_list_jobs_keeps_the_most_recent_across_pages(self):
        network = FakeNetwork(pages=[[job(1), job(2)], [job(3), {**job(4), "jobName": "ma zone"}]])
        jobs = client(network).list_jobs(limit=3)
        self.assertEqual([j.job_id for j in jobs], ["j4", "j3", "j2"])
        self.assertEqual(jobs[0].job_name, "ma zone")
        self.assertEqual(len(network.gets), 2)

    def test_list_jobs_stops_without_next_link(self):
        network = FakeNetwork(pages=[[job(1)]])
        self.assertEqual(len(client(network).list_jobs()), 1)
        self.assertEqual(len(network.gets), 1)

    def test_job_name_is_sent(self):
        network = FakeNetwork()
        client(network).execute_named("p", BODY, "  Ma zone  ")
        self.assertEqual(network.posts[0]["outputs"]["jobName"], "Ma zone")
        self.assertNotIn("jobName", BODY["outputs"])

    def test_no_name_or_typed_name_leaves_body_unchanged(self):
        network = FakeNetwork()
        client(network).execute_named("p", BODY, "")
        typed = {**BODY, "outputs": {**BODY["outputs"], "jobName": "saisi"}}
        client(network).execute_named("p", typed, "autre")
        self.assertEqual(network.posts, [BODY, typed])

    def test_refused_name_does_not_block_the_extraction(self):
        network = FakeNetwork(post_statuses=[400, 201])
        client(network).execute_named("p", BODY, "é / ?")
        self.assertEqual(network.posts[1], BODY)

    def test_other_errors_are_not_retried(self):
        network = FakeNetwork(post_statuses=[429])
        with self.assertRaises(ApiRequestError):
            client(network).execute_named("p", BODY, "nom")
        self.assertEqual(len(network.posts), 1)

class TestDownload(unittest.TestCase):
    def test_second_download_in_a_folder_keeps_the_first(self):
        api = client(FakeNetwork())
        api.resolve_download_files = lambda _href: [DownloadEntry(href="https://x/schema.commune.gpkg")]
        with tempfile.TemporaryDirectory() as folder:
            api.download_result = lambda _href, path: Path(path).write_bytes(b"premier")
            first = api.download_all_results("flux", folder)
            api.download_result = lambda _href, path: Path(path).write_bytes(b"second")
            second = api.download_all_results("flux", folder)

            self.assertEqual([p.name for p in first + second], ["schema.commune.gpkg", "schema_2.commune.gpkg"])
            self.assertEqual(first[0].read_bytes(), b"premier")


if __name__ == "__main__":
    unittest.main()
