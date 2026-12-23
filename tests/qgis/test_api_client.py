#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.qgis.test_api_client

Client de l'API d'extraction avec un réseau simulé : aucun appel réel, aucun job lancé.
"""

import json

from qgis.testing import start_app, unittest

from gpf_extraction.core.exceptions import ApiRequestError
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


if __name__ == "__main__":
    unittest.main()
