"""Offline tests for the review fixes. No real difyctl, account or network."""

import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dify_server
import model_status
import set_model_key

INSTALLED = "/home/test/.local/bin/difyctl"
WORKSPACE = "ws-chosen"


def run_main(func):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            func()
        except SystemExit:
            pass
    return buf.getvalue()


class SetModelKey(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"DIFY_WORKSPACE_ID": "ws-saved-elsewhere"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def save(self, argv):
        shown_before_prompt = []
        done = subprocess.CompletedProcess([], 0, "{}", "")
        buf = io.StringIO()

        def prompt(_label):
            shown_before_prompt.append(buf.getvalue())
            return "sk-fixture"

        with (
            patch.object(sys, "argv", ["set_model_key.py", *argv]),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(set_model_key.getpass, "getpass", side_effect=prompt),
            patch.object(set_model_key.difyctl_setup, "find", return_value=(INSTALLED, False)),
            patch.object(set_model_key.subprocess, "run", return_value=done) as run,
            contextlib.redirect_stdout(buf),
        ):
            set_model_key.main()
        return run, shown_before_prompt

    def test_every_difyctl_call_uses_the_named_workspace(self):
        run, shown = self.save(
            ["--workspace", WORKSPACE, "--provider", "langgenius/openai/openai", "--secret", "openai_api_key"]
        )
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.kwargs["env"]["DIFY_WORKSPACE_ID"], WORKSPACE)
            self.assertEqual(call.args[0][0], INSTALLED)
        self.assertIn(WORKSPACE, shown[0])

    def test_workspace_is_required(self):
        with (
            patch.object(sys, "argv", ["set_model_key.py", "--provider", "p", "--secret", "k"]),
            patch.object(set_model_key.getpass, "getpass") as prompt,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as stop:
                set_model_key.main()
        self.assertEqual(stop.exception.code, 2)
        prompt.assert_not_called()


class ModelStatus(unittest.TestCase):
    def models(self, *responses):
        with (
            patch.object(sys, "argv", ["model_status.py"]),
            patch.object(model_status.difyctl_setup, "find", return_value=(INSTALLED, False)),
            patch.object(model_status, "query", side_effect=responses) as query,
        ):
            return json.loads(run_main(model_status.main)), query

    def test_finds_difyctl_installed_outside_path(self):
        _, query = self.models(({"data": []}, None))
        self.assertEqual(query.call_args[0][0][0], INSTALLED)

    def test_invalid_flag_retries_without_paging(self):
        result, query = self.models((None, "usage_invalid_flag"), ({"data": [{"status": "active"}]}, None))
        self.assertEqual(result["active_count"], 1)
        self.assertNotIn("--limit", query.call_args_list[1][0][0])


class Detect(unittest.TestCase):
    def detect(self, openapi, console):
        def probe(url):
            return openapi if dify_server.OPENAPI_PATH in url else console

        buf = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(dify_server, "probe", side_effect=probe),
            contextlib.redirect_stdout(buf),
        ):
            try:
                dify_server.cmd_detect(Mock(server="http://localhost"))
            except SystemExit:
                pass
        return json.loads(buf.getvalue())

    def test_only_a_dify_console_without_openapi_is_told_to_upgrade(self):
        self.assertEqual(self.detect((404, None), (200, {"deployment_edition": "SELF_HOSTED"}))["path"], "upgrade")

    def test_other_answers_are_not_told_to_upgrade(self):
        for openapi, console in (
            ((404, None), (200, None)),  # any website answering 200 with a page
            ((500, None), (200, {"deployment_edition": "SELF_HOSTED"})),  # a broken Dify
            ((404, None), (500, None)),
            ((200, None), (200, {})),
        ):
            result = self.detect(openapi, console)
            self.assertIsNone(result["path"], (openapi, console))
            self.assertNotEqual(result["next"], dify_server.UPGRADE)
            self.assertEqual(result["http_status"][dify_server.OPENAPI_PATH], openapi[0])
            self.assertEqual(result["http_status"][dify_server.CONSOLE_PATH], console[0])


class SkillText(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_model_key_command_names_the_workspace(self):
        self.assertIn('set_model_key.py" --workspace <workspace id>', self.read("skills/setup/references/models.md"))

    def test_new_app_retries_an_expired_sign_in_once(self):
        self.assertIn("run the same command once more", self.read("skills/new-app/SKILL.md"))

    def test_pointers_into_the_difyctl_skill_exist(self):
        root_skill = ROOT.parents[1] / "skills/difyctl"
        pages = set()
        for path in (ROOT / "skills").rglob("*.md"):
            pages.update(re.findall(r"skills/difyctl/([\w./-]+\.md)", path.read_text(encoding="utf-8")))
        self.assertLessEqual(
            {"SKILL.md", "references/setup.md", "references/app-mcp.md", "references/plugins.md"}, pages
        )
        for page in pages:
            self.assertTrue((root_skill / page).is_file(), page)
        setup = (root_skill / "references/setup.md").read_text(encoding="utf-8")
        for section in ("## Log in\n", "## Log out\n", "**With a token.**", "## Workspace\n"):
            self.assertIn(section, setup)

    def test_doctor_says_it_finishes_a_pending_sign_in(self):
        text = self.read("skills/doctor/SKILL.md")
        self.assertNotIn("Read-only", text)
        self.assertIn("difyctl login --resume", text)
        self.assertIn("finishes a pending sign-in", text.split("---")[1])


if __name__ == "__main__":
    unittest.main()
