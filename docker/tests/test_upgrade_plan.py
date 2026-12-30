"""Check the upgrade prompt against real tags in a disposable Git repository."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "dify-upgrade-plan.py"


class UpgradePlanTests(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.git("init", "-q")
        self.write("docker/docker-compose.yaml", "services: {}\n")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, check=True
        ).stdout

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def tag(self, version):
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--no-gpg-sign",
            "-qm",
            version,
        )
        self.git("tag", version)

    def plan(self, source="1.9.0", target="1.10.0"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), source, target],
            cwd=self.root / "docker",
            capture_output=True,
            text=True,
        )

    def test_prompt_uses_tags_and_keeps_local_configuration_private_and_unchanged(self):
        self.write("docker/.env.example", "OLD=old-value\nKEEP=\n")
        self.write("docker/envs/web.defaults", "URL=old-value\n")
        self.write("docker/README.md", "## Setup\n")
        self.tag("1.9.0")
        self.write("docker/.env.example", "NEW=new-value\nKEEP=\n# COMMENT=ignored\n")
        self.write("docker/envs/web.defaults", "URL=new-value\n")
        self.write("docker/README.md", "## Setup\n### Drain workers\n")
        self.write("api/migrations/versions/001.py", "pass\n")
        self.tag("1.10.0")

        self.write("docker/.env", "PRIVATE=local-value\n")
        self.write("docker/.env.example", "UNCOMMITTED=local-value\n")
        before = self.git("status", "--porcelain")
        result = self.plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        for item in (
            "1.9.0 to 1.10.0",
            "releases/tag/1.10.0",
            "Added: NEW",
            "Removed: OLD",
            "Changed: URL",
            "Drain workers",
            "README.md#L2",
            "migration files changed: 1",
            "api/migrations/versions/001.py",
            "operator approval",
        ):
            self.assertIn(item, result.stdout)
        for item in (
            "old-value",
            "new-value",
            "local-value",
            "PRIVATE",
            "UNCOMMITTED",
            "KEEP",
            "COMMENT",
            "Setup",
        ):
            self.assertNotIn(item, result.stdout + result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(
            (self.root / "docker/.env").read_text(), "PRIVATE=local-value\n"
        )
        self.assertEqual(
            (self.root / "docker/.env.example").read_text(), "UNCOMMITTED=local-value\n"
        )

    def test_moved_template_reports_keys_in_both_locations(self):
        self.write("docker/envs/shared.env.example", "TOKEN=example-value\n")
        self.tag("1.9.0")
        (self.root / "docker/envs/shared.env.example").rename(
            self.root / "docker/envs/web.defaults"
        )
        self.tag("1.10.0")
        result = self.plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "removed: `docker/envs/shared.env.example`\n  - Removed: TOKEN",
            result.stdout,
        )
        self.assertIn(
            "added: `docker/envs/web.defaults`\n  - Added: TOKEN", result.stdout
        )
        self.assertNotIn("example-value", result.stdout)

    def test_unchanged_deployment_still_requires_review(self):
        self.tag("1.9.0")
        self.write("docker/tests/test_config.py", "pass\n")
        self.tag("1.10.0")
        result = self.plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No changes detected", result.stdout)
        self.assertIn("migration files changed: 0", result.stdout)
        self.assertIn("intermediate release notes", result.stdout)
        self.assertFalse((self.root / "docker/.env").exists())

    def test_missing_or_invalid_releases_produce_no_partial_prompt(self):
        self.tag("1.9.0")
        for target in ("main", "1.8.0", "1.9.0", "1.10.0"):
            with self.subTest(target=target):
                result = self.plan(target=target)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn("error:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                if target == "1.10.0":
                    self.assertIn("Cannot read tag 1.10.0", result.stderr)
