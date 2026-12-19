"""Offline tests for the QA fixes and for how they work together with the credential guards."""
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dify_server
import doctor
import validate_dsl


class Pipe(io.StringIO):
    def isatty(self):
        return False


class QaFixes(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_pasted_addresses(self):
        for given, want in (("localhost", "http://localhost"), ("http://localhost/install", "http://localhost"),
                            ("https://cloud.dify.ai/app/x/workflow", "https://cloud.dify.ai"),
                            ("cloud.dify.ai", "https://cloud.dify.ai"), ("not a url", "")):
            self.assertEqual(dify_server.norm_server(given), want)

    def test_secret_patterns(self):
        def hit(text):
            return any(p.search(text) for p in validate_dsl.SECRET_PATTERNS)
        for name in ("risk-assessment-and-recommendation", "task-classification-and-routing"):
            self.assertFalse(hit(name))
        self.assertTrue(hit("sk-" + "a1B2" * 6))
        self.assertTrue(hit("app-" + "a1B2" * 6))

    def test_env_token_is_proved_by_listing_workspaces(self):
        for found, name in (([{"id": "A", "name": "one"}], "one"), ([{"id": "A"}, {"id": "B"}], None)):
            report = dict(server="https://cloud.dify.ai", detect={"env_token": True}, signed_in=False, problems=[], models={}, workspace=None)
            with patch.object(doctor, "query", return_value=({"data": found}, None)) as query, \
                 patch.object(doctor, "py", return_value=({"complete": True, "active_count": 1}, None)):
                doctor.check_workspace(report, "difyctl", None, None)
            self.assertEqual(query.call_args[0][0][1], "get")
            self.assertTrue(report["signed_in"])
            self.assertEqual((report["workspace"] or {}).get("name"), name)


if __name__ == "__main__":
    unittest.main()
