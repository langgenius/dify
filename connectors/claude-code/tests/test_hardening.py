"""Offline tests for the pinned difyctl install, the server check and the shared skill rules.

No network, no real difyctl, no account: downloads and subprocesses are faked.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import add_mcp_server
import dify_api
import difyctl_setup
import dify_server


def capture(func, *args):
    buf = io.StringIO()
    code, returned = 0, None
    with contextlib.redirect_stdout(buf):
        try:
            returned = func(*args)
        except SystemExit as e:
            code = e.code or 0
    return (json.loads(buf.getvalue()) if buf.getvalue() else returned), code


class Install(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)
        env = patch.dict(os.environ, {"PATH": ""})
        env.start()
        self.addCleanup(env.stop)

    def fake_fetch(self, body):
        def fetch(url, dest, progress=True):
            self.urls.append(url)
            Path(dest).write_bytes(body)
        self.urls = []
        return patch.object(difyctl_setup, "fetch", side_effect=fetch)

    def install(self, body, target="linux-x64", hashes=None):
        hashes = hashes or {target: hashlib.sha256(b"good build").hexdigest()}
        with self.fake_fetch(body), patch.object(difyctl_setup, "target", return_value=target), \
             patch.dict(difyctl_setup.HASHES, hashes), \
             patch.object(difyctl_setup, "status", return_value={"path": None}):
            return capture(difyctl_setup.install, difyctl_setup.PIN, str(self.folder))

    def test_pinned_build_is_installed_from_the_release(self):
        report, code = self.install(b"good build")
        self.assertEqual(code, 0)
        dest = self.folder / difyctl_setup.EXE
        self.assertEqual(dest.read_bytes(), b"good build")
        self.assertEqual(self.urls, [f"{difyctl_setup.RELEASES}/{difyctl_setup.PIN}/difyctl-v{difyctl_setup.PIN}-linux-x64"])
        self.assertEqual([p.name for p in self.folder.iterdir()], [dest.name])  # no staging file left

    def test_wrong_checksum_installs_nothing(self):
        report, code = self.install(b"tampered build")
        self.assertEqual(code, 1)
        self.assertIn("checksum mismatch", report["error"])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_wrong_checksum_keeps_the_old_difyctl(self):
        dest = self.folder / difyctl_setup.EXE
        dest.write_bytes(b"old build")
        self.install(b"tampered build")
        self.assertEqual(dest.read_bytes(), b"old build")

    def test_windows_asset_name(self):
        self.install(b"good build", target="windows-x64")
        self.assertTrue(self.urls[-1].endswith(f"difyctl-v{difyctl_setup.PIN}-windows-x64.exe"))

    def test_other_version_uses_that_release_checksums(self):
        body = b"other build"
        sums = f"{hashlib.sha256(body).hexdigest()}  difyctl-v9.9.9-linux-x64\n".encode()
        calls = []

        def fetch(url, dest, progress=True):
            calls.append(url)
            Path(dest).write_bytes(sums if url.endswith("checksums.txt") else body)
        with patch.object(difyctl_setup, "fetch", side_effect=fetch), \
             patch.object(difyctl_setup, "target", return_value="linux-x64"), \
             patch.object(difyctl_setup, "status", return_value={"path": None}):
            report, code = capture(difyctl_setup.install, "9.9.9", str(self.folder))
        self.assertEqual(code, 0)
        self.assertTrue(calls[0].endswith("/9.9.9/difyctl-v9.9.9-checksums.txt"))

    def test_unsupported_platform(self):
        with patch.object(difyctl_setup.platform, "system", return_value="Windows"), \
             patch.object(difyctl_setup.platform, "machine", return_value="ARM64"):
            report, code = capture(difyctl_setup.target)
        self.assertEqual(code, 1)
        self.assertIn("no difyctl build", report["error"])

    def test_every_supported_platform_has_a_pinned_hash(self):
        for system, machine in (("Darwin", "arm64"), ("Darwin", "x86_64"), ("Linux", "aarch64"),
                                ("Linux", "x86_64"), ("Windows", "AMD64")):
            with patch.object(difyctl_setup.platform, "system", return_value=system), \
                 patch.object(difyctl_setup.platform, "machine", return_value=machine):
                self.assertIn(difyctl_setup.target(), difyctl_setup.HASHES)


class Status(unittest.TestCase):
    def run_result(self, stdout, code=0, stderr=""):
        return subprocess.CompletedProcess([], code, stdout, stderr), None

    def test_versions_old_and_new_formats(self):
        for stdout, want in (('{"client": {"version": "1.21.0", "commit": "x"}}', "1.21.0"),
                             ('{"version": "v1.19.0"}', "1.19.0"),
                             ("difyctl 0.3.1\n", "difyctl 0.3.1")):
            with patch.object(difyctl_setup, "run", return_value=self.run_result(stdout)):
                self.assertEqual(difyctl_setup.version_of("difyctl"), (want, None))

    def test_a_difyctl_that_cannot_run_reports_why(self):
        with patch.object(difyctl_setup, "run", return_value=self.run_result("", 1, "EPERM: config folder")):
            version, error = difyctl_setup.version_of("difyctl")
        self.assertIsNone(version)
        self.assertIn("EPERM", error)

    def test_not_installed(self):
        with patch.object(difyctl_setup, "find", return_value=(None, False)):
            report = difyctl_setup.status()
        self.assertFalse(report["installed"])
        self.assertEqual(report["pinned"], difyctl_setup.PIN)

    def test_windows_finds_the_official_installer_folder(self):
        with tempfile.TemporaryDirectory() as d, \
             patch.object(difyctl_setup, "WINDOWS", True), patch.object(difyctl_setup, "EXE", "difyctl.exe"), \
             patch.dict(os.environ, {"LOCALAPPDATA": d, "PATH": "", "HOME": d, "USERPROFILE": d}, clear=True), \
             patch.object(difyctl_setup.shutil, "which", return_value=None):
            exe = Path(d) / "difyctl" / "bin" / "difyctl.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            self.assertEqual(difyctl_setup.find(), (str(exe), False))


class Detect(unittest.TestCase):
    def detect(self, openapi, features):
        def probe(url):
            return openapi if "/openapi/" in url else features
        with patch.dict(os.environ, {}, clear=True), patch.object(dify_server, "probe", side_effect=probe):
            return capture(dify_server.cmd_detect, Mock(server="http://localhost"))[0]

    def test_official_api(self):
        result = self.detect((200, {"version": "1.21.0"}), (200, {}))
        self.assertEqual(result["path"], "difyctl")

    def test_old_server_is_told_to_upgrade(self):
        result = self.detect((404, None), (200, {"deployment_edition": "SELF_HOSTED"}))
        self.assertEqual(result["path"], "upgrade")
        self.assertIn("OPENAPI_ENABLED=true", result["next"])
        self.assertNotIn("login_methods", result)

    def test_nothing_answers(self):
        self.assertIsNone(self.detect((None, None), (None, None))["path"])


class TesterReport(unittest.TestCase):
    """Fixes from an external tester's run on Dify Cloud (v0.6.6)."""
    URL = "https://api.dify.ai/mcp/server/AbC123xyz_-9/mcp"

    def test_mcp_url_is_hidden_from_the_agents_output(self):
        said = f"Added HTTP MCP server dify-x with URL: {self.URL} to local config"
        self.assertNotIn("AbC123xyz", add_mcp_server.hide(said, self.URL))
        self.assertNotIn("AbC123xyz", add_mcp_server.hide("see https://h/mcp/server/AbC123xyz/mcp", None))

    def test_mcp_url_shape(self):
        self.assertTrue(add_mcp_server.URL_SHAPE.match(self.URL))
        self.assertTrue(add_mcp_server.URL_SHAPE.match("http://localhost/mcp/server/abc/mcp"))
        for bad in ("https://api.dify.ai/v1", "app-123", self.URL + " && rm -rf ~"):
            self.assertFalse(add_mcp_server.URL_SHAPE.match(bad), bad)

    def test_mcp_add_refuses_without_a_terminal(self):
        with patch.object(sys, "argv", ["add_mcp_server.py", "dify-x"]), \
             patch.object(sys.stdin, "isatty", return_value=False), \
             patch.object(add_mcp_server.getpass, "getpass") as prompt, \
             patch.object(add_mcp_server.subprocess, "run") as run:
            with self.assertRaises(SystemExit) as stop:
                add_mcp_server.main()
        self.assertIn("STOPPED", str(stop.exception.code))
        prompt.assert_not_called()
        run.assert_not_called()

    def test_mcp_add_output_never_shows_the_url(self):
        done = subprocess.CompletedProcess([], 0, f"Added HTTP MCP server dify-x with URL: {self.URL}", "")
        buf = io.StringIO()
        with patch.object(sys, "argv", ["add_mcp_server.py", "dify-x", "--bin", "claude"]), \
             patch.object(add_mcp_server.shutil, "which", return_value="/usr/local/bin/claude"), \
             patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(add_mcp_server.getpass, "getpass", return_value=self.URL), \
             patch.object(add_mcp_server.subprocess, "run", return_value=done) as run, \
             contextlib.redirect_stdout(buf):
            add_mcp_server.main()
        self.assertIn(self.URL, run.call_args[0][0])
        self.assertNotIn("AbC123xyz", buf.getvalue())
        self.assertIn("Added MCP server dify-x", buf.getvalue())

    def http_error(self, code, body):
        import urllib.error
        return urllib.error.HTTPError("https://api.dify.ai/v1/x", code, "x", {}, io.BytesIO(json.dumps(body).encode()))

    def test_knowledge_rate_limit_is_named(self):
        err = self.http_error(403, {"code": "forbidden", "message": "Sorry, you have reached the knowledge base "
                                    "request rate limit of your subscription."})
        with patch.object(dify_api.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(dify_api.Failure) as f:
                dify_api.request({"base_url": "https://api.dify.ai/v1", "key": "dataset-x"}, "POST", "/datasets/a/retrieve")
        self.assertTrue(f.exception.detail["rate_limited"])
        self.assertIn("rate limited", f.exception.detail["message"])

    def test_plain_403_is_not_a_rate_limit(self):
        with patch.object(dify_api.urllib.request, "urlopen", side_effect=self.http_error(403, {"code": "forbidden"})):
            with self.assertRaises(dify_api.Failure) as f:
                dify_api.request({"base_url": "https://api.dify.ai/v1", "key": "app-x"}, "GET", "/info")
        self.assertNotIn("rate_limited", f.exception.detail)

    def test_chunking(self):
        auto = Mock(chunk_separator=None, chunk_size=None, chunk_overlap=None)
        self.assertEqual(dify_api.process_rule(auto), {"mode": "automatic"})
        rule = dify_api.process_rule(Mock(chunk_separator="\\n## ", chunk_size=None, chunk_overlap=None))
        self.assertEqual(rule["mode"], "custom")
        self.assertEqual(rule["rules"]["segmentation"], {"separator": "\\n## ", "max_tokens": 500, "chunk_overlap": 0})

    def test_kb_delete_needs_the_right_name(self):
        calls = []

        def request(cfg, method, path, *a, **k):
            calls.append(method)
            return {"name": "plugin-test-faq", "document_count": 3} if method == "GET" else {}
        args = ["dify_api.py", "kb", "delete", "kb", "D1", "--confirm-name", "other"]
        with patch.object(sys, "argv", args), patch.object(dify_api, "request", side_effect=request), \
             patch.object(dify_api, "resolve", return_value={"base_url": "https://api.dify.ai/v1", "key": "dataset-x"}):
            with self.assertRaises(dify_api.Failure):
                dify_api.main()
            self.assertEqual(calls, ["GET"])
            args[-1] = "plugin-test-faq"
            result, code = capture(dify_api.main)
        self.assertEqual(calls, ["GET", "GET", "DELETE"])
        self.assertEqual(result["deleted"], "D1")

    def test_key_check_verdicts(self):
        for side_effect, want in ((None, "ok"),
                                  (dify_api.Failure("HTTP 401", http_status=401), "refused"),
                                  (dify_api.Failure("HTTP 404", http_status=404), "refused"),
                                  (dify_api.Failure("rate limited", http_status=403, rate_limited=True), "unknown"),
                                  (dify_api.Failure("cannot reach"), "unknown")):
            with patch.object(dify_api, "request", side_effect=side_effect, return_value={}):
                self.assertEqual(dify_api.try_key({"key": "app-x", "base_url": "https://api.dify.ai/v1"})[0], want)

    def save(self, typed, verdict):
        saved = {}
        buf = io.StringIO()
        with patch.object(sys, "argv", ["dify_api.py", "key", "set", "a"]), \
             patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(dify_api.getpass, "getpass", return_value=typed), \
             patch.object(dify_api, "load_keys", return_value=saved), \
             patch.object(dify_api, "save_keys") as save_keys, \
             patch.object(dify_api, "try_key", return_value=(verdict, "fixture")), \
             contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            try:
                dify_api.main()
            except (dify_api.Failure, SystemExit):
                pass
        return save_keys.called

    def test_rejected_or_junk_keys_are_not_saved(self):
        self.assertFalse(self.save("app-abcdef123456", "refused"))
        self.assertFalse(self.save("asdf", "ok"))
        self.assertTrue(self.save("app-abcdef123456", "ok"))
        self.assertTrue(self.save("dataset-abcdef123456", "unknown"))  # offline: kept, and said so

    def test_chunk_size_is_checked_before_any_upload(self):
        for extra in (["--chunk-size", "10"], ["--chunk-size", "5000"], ["--chunk-overlap", "600"],
                      ["--chunk-separator", ""]):
            args = ["dify_api.py", "kb", "add", "kb", "D1", __file__, *extra]
            with patch.object(sys, "argv", args), patch.object(dify_api, "request") as request, \
                 patch.object(dify_api, "resolve", return_value={"base_url": "https://api.dify.ai/v1", "key": "dataset-x"}):
                with self.assertRaises(dify_api.Failure, msg=extra):
                    dify_api.main()
                request.assert_not_called()

    def test_wrong_bin_fails_before_asking_for_the_url(self):
        with patch.object(sys, "argv", ["add_mcp_server.py", "dify-x", "--bin", "/no/such/codex"]), \
             patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(add_mcp_server.getpass, "getpass") as prompt:
            with self.assertRaises(SystemExit) as stop:
                add_mcp_server.main()
        self.assertIn("/no/such/codex", str(stop.exception.code))
        prompt.assert_not_called()


class Rules(unittest.TestCase):
    def test_skills_that_call_difyctl_handle_an_expired_sign_in(self):
        for skill in ("new-app", "knowledge", "test-app"):
            text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("auth_expired", text, skill)
            self.assertIn("`setup` skill to sign in again", text, skill)

    def test_sign_out_waits_for_a_yes(self):
        logout = (ROOT / "skills/logout/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("end your turn", logout)
        self.assertIn("including the difyctl skill", logout)
        self.assertIn("`logout` skill", (ROOT / "skills/setup/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("`logout` skill", (ROOT / "skills/setup/references/codex.md").read_text(encoding="utf-8"))

    def test_language_survives_a_refused_command(self):
        for skill in ("setup", "new-app", "knowledge", "test-app", "connect-app", "doctor", "logout"):
            text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("refused or blocked command", text, skill)

    def test_no_console_sign_in_left(self):
        for path in list((ROOT / "skills").rglob("*.md")) + list((ROOT / "scripts").glob("*")) + [ROOT / "README.md"]:
            if "skills/difyctl" in path.as_posix() or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for gone in ("dify_console", "browser_login", "install-difyctl.sh", "difyctl-status.sh", "Path B"):
                self.assertNotIn(gone, text, f"{path.relative_to(ROOT)} still mentions {gone}")

    def test_manifests_agree(self):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "check_manifests.py")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
