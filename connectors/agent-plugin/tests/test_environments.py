"""Offline tests. No real credentials, accounts, config files or network."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cli_result
import dify_server
import doctor
import model_status

CLOUD = "https://cloud.dify.ai"
LOCAL = "http://localhost:5000"


def capture(func, *args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            func(*args)
        except SystemExit:
            if not buf.getvalue():
                raise
    return json.loads(buf.getvalue())


class Environments(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.report = dict(server=CLOUD, detect={}, signed_in=False, problems=[], models={}, account=None)
        self.login = dict(email="test@example.org", server=CLOUD)

    def check(self):
        doctor.check_workspace(self.report, "difyctl", self.login, None)

    def test_unknown_or_different_host(self):
        with patch.object(doctor, "query") as query:
            for server in (None, LOCAL, CLOUD + "/other"):
                self.login["server"] = server
                self.check()
                self.assertFalse(self.report["signed_in"])
            query.assert_not_called()

    def test_environment_override(self):
        os.environ.update(DIFY_SERVER=LOCAL, DIFY_TOKEN="fixture")
        with patch.object(dify_server, "probe", return_value=(200, {})):
            detect = capture(dify_server.cmd_detect, Mock(server=CLOUD))
        self.assertTrue(detect["env_server_mismatch"])
        self.assertFalse(detect["env_token"])
        self.report["detect"] = detect
        with patch.object(doctor, "query") as query:
            self.check()
            query.assert_not_called()

    def test_valid_env_does_not_inherit_saved_account(self):
        self.report["detect"]["env_token"] = True
        with (
            patch.object(doctor, "query", return_value=({"id": "A", "name": "team"}, None)),
            patch.object(doctor, "py", return_value=({"complete": True, "active_count": 2}, None)),
        ):
            self.check()
        self.assertEqual(self.report["account"], "DIFY_TOKEN")
        self.assertTrue(self.report["signed_in"])
        self.assertEqual(self.report["models"]["active_count"], 2)

    def test_host_fallback_and_partial_results(self):
        self.login = {"host": CLOUD + "/", "email": "test@example.org"}
        with (
            patch.object(doctor, "query", return_value=({"id": "A"}, None)),
            patch.object(doctor, "py", return_value=({"complete": False, "active_count": 0}, None)),
        ):
            self.check()
        self.assertTrue(self.report["signed_in"])
        self.assertIsNone(self.report["models"].get("active_count"))
        self.assertTrue(self.report["problems"])

    def test_workspace_failures(self):
        for error in ("auth_expired (HTTP 401)", "EPERM", "timeout", "access_denied (HTTP 403)"):
            with patch.object(doctor, "query", return_value=(None, error)), patch.object(doctor, "py") as models:
                self.check()
                self.assertFalse(self.report["signed_in"])
                self.assertIn(error, self.report["problems"][-1])
                models.assert_not_called()

    def test_wrong_workspace(self):
        os.environ["DIFY_WORKSPACE_ID"] = "B"
        with patch.object(doctor, "query", return_value=({"id": "A"}, None)), patch.object(doctor, "py") as models:
            self.check()
            self.assertFalse(self.report["signed_in"])
            models.assert_not_called()

    def test_error_envelopes(self):
        err = json.dumps({"error": {"code": "auth_expired", "message": "private fixture", "http_status": 401}})
        for stdout, stderr, code in ((err, "", 0), (err, "", 4), ("", err, 4)):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, stdout, stderr)):
                self.assertEqual(cli_result.query([]), (None, "auth_expired (HTTP 401)"))

    def models(self, *responses):
        with (
            patch.object(sys, "argv", ["model_status.py", "--difyctl", "fake"]),
            patch.object(model_status, "query", side_effect=responses),
        ):
            return capture(model_status.main)

    def test_no_retry_auth_failure(self):
        result = self.models((None, "auth_expired (HTTP 401)"))
        self.assertIsNone(result["active_count"])
        self.assertFalse(result["complete"])

    def test_pagination(self):
        first = {"data": [{"status": "active"}], "has_more": True}
        last = {"data": [{"status": "active"}], "has_more": False}
        self.assertEqual(self.models((first, None), (last, None))["active_count"], 2)
        self.assertFalse(self.models((first, None), (None, "timeout"))["complete"])
        self.assertEqual(self.models((None, "exit 2"), (last, None))["active_count"], 1)

    def test_instructions(self):
        # Our own skills carry these rules; skills/difyctl is an unmodified upstream copy that a sync replaces.
        self.assertIn("references/build-workflow.md", (ROOT / "skills/new-app/SKILL.md").read_text())
        self.assertIn("difyctl describe workspace --json", (ROOT / "skills/setup/SKILL.md").read_text())

    def test_not_logged_in_and_wrong_server_are_named(self):
        doctor.check_workspace(self.report, "difyctl", None, "not_logged_in")
        self.assertIn("not signed in", self.report["problems"][-1])
        self.login["server"] = LOCAL
        self.check()
        self.assertIn(LOCAL, self.report["problems"][-1])

    def test_unexpected_model_response_is_unknown(self):
        self.assertIsNone(self.models(({"unexpected": []}, None))["active_count"])
        self.assertEqual(self.models(({"data": []}, None))["active_count"], 0)
        first = {"data": [], "has_more": True}
        self.assertFalse(self.models((first, None), ({}, None))["complete"])

    def test_isolated_model_helper(self):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(ROOT / "scripts/model_status.py"),
                "--difyctl",
                str(ROOT / "tests/missing-difyctl"),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["error"], "FileNotFoundError")

    def test_timeout_and_malformed_output(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired([], 1)):
            self.assertEqual(cli_result.query([]), (None, "timeout"))
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "invalid", "")):
            self.assertEqual(cli_result.query([]), (None, "invalid JSON"))
