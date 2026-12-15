"""Offline tests for the QA fixes and for how they work together with the credential guards."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dify_api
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

    def set_key(self, saved, *args):
        buf = io.StringIO()
        with patch.object(sys, "argv", ["dify_api.py", "key", "set", *args]), patch.object(sys, "stdin", Pipe("app-fixture\n")), \
             patch.object(dify_api, "load_keys", return_value=saved), patch.object(dify_api, "save_keys"), \
             patch.object(dify_api, "try_key", return_value=("unknown", "not checked in tests")), \
             contextlib.redirect_stdout(buf), contextlib.suppress(SystemExit):
            dify_api.main()
        return saved

    def test_piped_key_needs_stdin_flag_and_keeps_binding(self):
        with self.assertRaises(dify_api.Failure):
            self.set_key({}, "a")
        saved = self.set_key({}, "a", "--stdin", "--base-url", "http://localhost", "--workspace-id", "W")
        self.assertEqual(saved["a"], {"key": "app-fixture", "base_url": "http://localhost/v1", "workspace_id": "W"})

    def test_piped_key_cannot_overwrite(self):
        old = {"a": {"key": "old", "base_url": "http://localhost/v1"}}
        with self.assertRaises(dify_api.Failure):
            self.set_key(old, "a", "--stdin", "--base-url", "http://localhost")
        self.assertEqual(old["a"]["key"], "old")
        self.set_key(old, "a", "--stdin", "--base-url", "http://localhost", "--replace")
        self.assertEqual(old["a"]["key"], "app-fixture")

    def test_guard_accepts_host_without_v1(self):
        cfg = {"base_url": "http://localhost/v1"}
        with patch.object(dify_api, "resolve", return_value=cfg):
            self.assertEqual(dify_api.checked_key(Mock(expect_base_url="http://localhost", expect_workspace_id=None)), cfg)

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

    def test_gbk_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_bytes("退款政策：七天内可退。".encode("gbk"))
            self.assertEqual(dify_api.read_text_file(p)[0], "退款政策：七天内可退。")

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
