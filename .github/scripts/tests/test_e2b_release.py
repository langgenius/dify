"""Run with Python 3 and PyYAML via unittest discovery."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / "workflows/build-push.yml"


class E2BReleaseTests(unittest.TestCase):
    def test_only_commits_in_main_enable_publishing(self) -> None:
        jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
        check = jobs["verify-e2b-release"]["steps"][0]["run"]
        with tempfile.TemporaryDirectory() as directory:
            # Model the GitHub compare endpoint with a real local commit graph.
            repo = Path(directory)
            env = {
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.org",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.org",
                "PATH": f"{repo}:{os.environ['PATH']}",
                "GITHUB_REPOSITORY": "example/repo",
                "GITHUB_OUTPUT": str(repo / "output"),
            }

            def git(*args: str) -> str:
                return subprocess.check_output(["git", *args], cwd=repo, text=True, env=env).strip()

            git("init", "-b", "main")
            tree = git("write-tree")
            base = git("commit-tree", tree, "-m", "base")
            tip = git("commit-tree", tree, "-p", base, "-m", "main")
            other = git("commit-tree", tree, "-p", base, "-m", "unmerged")
            git("update-ref", "refs/heads/main", tip)
            gh = repo / "gh"
            gh.write_text(
                "#!/bin/sh\n"
                'test "$2" = "repos/example/repo/compare/$GITHUB_SHA...heads/main?per_page=1" || exit 1\n'
                'git merge-base "$GITHUB_SHA" refs/heads/main\n'
            )
            gh.chmod(0o755)
            output = repo / "output"
            missing = "0" * 40
            for sha, allowed in [(base, True), (tip, True), (other, False), (missing, False)]:
                with self.subTest(sha=sha):
                    output.write_text("")
                    result = subprocess.run(
                        ["bash", "-eo", "pipefail", "-c", check],
                        cwd=repo,
                        env={**env, "GITHUB_SHA": sha},
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode == 0, sha != missing, result.stderr)
                    self.assertEqual(output.read_text().strip() == "on_main=true", allowed)
