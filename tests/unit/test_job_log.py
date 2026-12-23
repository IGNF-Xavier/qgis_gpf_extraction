#! python3  # noqa E265

"""
    Usage from the repo root folder:

    .. code-block:: bash

        python -m unittest tests.unit.test_job_log

Lecture du journal d'un job en échec dans la réponse d'erreur du service.
"""

import json
import unittest

from gpf_extraction.core.job_log import MASK, failure_log, redact_secrets

JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4In0.c2lnbmF0dXJl"


def body(payload) -> bytes:
    return json.dumps(payload).encode("utf-8")


class TestFailureLog(unittest.TestCase):
    def test_one_entry_per_line(self):
        entries = ["10:00 INFO ouverture", "10:01 ERROR conversion de pylone"]
        payload = {"detail": "Le job est en erreur\nLogs :\n" + json.dumps(entries)}
        self.assertEqual(failure_log(body(payload)), "Le job est en erreur\nLogs :\n" + "\n".join(entries))
        self.assertEqual(failure_log(body({"detail": "[1, 2]\n[incomplet"})), "[1, 2]\n[incomplet")

    def test_detail_of_the_error(self):
        payload = {"title": "Job en erreur", "status": 500, "detail": "Étape 1\nErreur SQL : « x »\n"}
        self.assertEqual(failure_log(body(payload)), "Étape 1\nErreur SQL : « x »")

    def test_body_without_detail_is_kept(self):
        self.assertEqual(failure_log(b"<html>Erreur</html>"), "<html>Erreur</html>")
        self.assertEqual(failure_log(body({"title": "Job en erreur"})), '{"title": "Job en erreur"}')
        self.assertEqual(failure_log(body({"detail": {"etape": "x"}})), '{\n  "etape": "x"\n}')
        self.assertEqual(failure_log(b""), "")

    def test_tokens_are_masked(self):
        detail = f"Authorization: Bearer abcdefgh12345678ijkl\n{JWT}\nurl?access_token=zzzzzzzzzzzz&x=1"
        log = failure_log(body({"detail": detail}))
        for secret in ("abcdefgh12345678ijkl", JWT, "zzzzzzzzzzzz"):
            self.assertNotIn(secret, log)
        self.assertIn(f"Authorization: Bearer {MASK}", log)
        self.assertIn(f"access_token={MASK}&x=1", log)

    def test_ordinary_text_is_untouched(self):
        text = "Erreur sur la table batiment : ST_GeomFromText(...)"
        self.assertEqual(redact_secrets(text), text)


if __name__ == "__main__":
    unittest.main()
