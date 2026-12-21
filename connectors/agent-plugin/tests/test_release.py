"""Offline tests for the release scripts: the difyctl release file, the build and the publish rules."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "release"))
import build
import difyctl_setup
import resolve
from resolve import Action, Kind

SHA = {t: hashlib.sha256(t.encode()).hexdigest() for t in difyctl_setup.TARGETS}


def checksums(version, targets=difyctl_setup.TARGETS):
    return "".join(f"{SHA[t]}  {difyctl_setup.asset_name(version, t)}\n" for t in targets)


class ReleaseFile(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "difyctl_release.json"
            if text is not None:
                path.write_text(text)
            return difyctl_setup.load_release(path)

    def test_valid(self):
        release, error = self.load(json.dumps({"version": "1.22.0", "sha256": SHA}))
        self.assertIsNone(error)
        self.assertEqual(release.version, "1.22.0")

    def test_missing_is_an_unbuilt_copy(self):
        self.assertEqual(self.load(None), (None, difyctl_setup.UNBUILT))

    def test_broken_files_say_what_is_wrong(self):
        missing = dict(SHA)
        missing.pop("windows-x64")
        for text, why in (
            ("{", "broken"),
            ("[]", "not a JSON object"),
            (json.dumps({"version": "1.22", "sha256": SHA}), "not X.Y.Z"),
            (json.dumps({"version": "1.22.0", "sha256": missing}), "exactly"),
            (json.dumps({"version": "1.22.0", "sha256": dict(SHA, **{"linux-x64": "zz"})}), "not a SHA-256"),
        ):
            release, error = self.load(text)
            self.assertIsNone(release, text)
            self.assertIn(why, error, text)


class Build(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.skill = self.tmp / "skills" / "difyctl"
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("---\nname: difyctl\n---\n")

    def test_checksums_for_every_platform(self):
        release = build.parse_checksums(checksums("1.22.0"), "1.22.0")
        self.assertEqual(release.sha256, SHA)

    def test_checksums_for_another_version_are_refused(self):
        with self.assertRaisesRegex(ValueError, "difyctl-v1.22.0-darwin-arm64"):
            build.parse_checksums(checksums("1.21.0"), "1.22.0")

    def test_checksums_missing_a_platform_are_refused(self):
        with self.assertRaisesRegex(ValueError, "windows-x64"):
            build.parse_checksums(checksums("1.22.0", difyctl_setup.TARGETS[:-1]), "1.22.0")

    def built(self, version="1.22.0+1"):
        release = build.parse_checksums(checksums("1.22.0"), "1.22.0")
        return build.build(self.skill, release, version, self.tmp / "out")

    def test_conflicting_checksums_are_refused(self):
        twice = checksums("1.22.0") + f"{'0' * 64}  {difyctl_setup.asset_name('1.22.0', 'linux-x64')}\n"
        with self.assertRaisesRegex(ValueError, "twice"):
            build.parse_checksums(twice, "1.22.0")

    def test_other_assets_in_the_checksums_file_are_ignored(self):
        extra = checksums("1.22.0") + f"{'0' * 64}  difyctl-v1.22.0-freebsd-x64\n"
        self.assertEqual(build.parse_checksums(extra, "1.22.0").sha256, SHA)

    def test_built_plugin(self):
        plugin = self.built()
        self.assertEqual(plugin, self.tmp / "out" / "connectors" / "agent-plugin")
        for rel in build.MANIFESTS:
            self.assertEqual(json.loads((plugin / rel).read_text())["version"], "1.22.0+1")
        self.assertTrue((plugin / "skills" / "difyctl" / "SKILL.md").is_file())
        self.assertFalse((plugin / "tests").exists())
        self.assertFalse((plugin / "release").exists())
        release, error = difyctl_setup.load_release(plugin / "scripts" / "difyctl_release.json")
        self.assertEqual((release.version, release.sha256, error), ("1.22.0", SHA, None))

    def test_the_skill_folder_itself_is_required(self):
        release = build.parse_checksums(checksums("1.22.0"), "1.22.0")
        with self.assertRaisesRegex(ValueError, "no SKILL.md"):
            build.build(self.skill.parent, release, "1.22.0", self.tmp / "out")

    def test_bad_plugin_version(self):
        for bad in ("1.22", "1.22.0-rc.1", "1.22.0+x"):
            with self.assertRaises(ValueError, msg=bad):
                build.write_version(self.tmp, bad)

    def test_rollback_changes_only_the_version(self):
        old = self.built("1.22.0")
        new = build.rebuild(old, "1.22.0+2", self.tmp / "rollback")
        self.assertEqual(json.loads((new / ".claude-plugin/plugin.json").read_text())["version"], "1.22.0+2")
        self.assertEqual(
            (new / "scripts/difyctl_release.json").read_bytes(), (old / "scripts/difyctl_release.json").read_bytes()
        )


class VersionRule(unittest.TestCase):
    def plan(self, kind, published, tag=None):
        return resolve.plan(kind, resolve.parse_published(published) if published else None, tag)

    def test_release(self):
        cases = (
            (None, "1.22.0", Action.PUBLISH, "1.22.0"),
            ("1.22.0+2", "1.23.0", Action.PUBLISH, "1.23.0"),
            ("1.22.0", "1.22.0", Action.SKIP, None),
            ("1.22.0+3", "1.22.0", Action.SKIP, None),
            ("1.23.0", "1.22.1", Action.SKIP, None),
            (None, "1.21.0", Action.SKIP, None),
        )
        for published, tag, action, version in cases:
            got = self.plan(Kind.RELEASE, published, tag)
            self.assertEqual((got.action, got.version), (action, version), (published, tag))

    def test_fix_always_targets_the_newest_release(self):
        cases = (
            (None, "1.22.0", Action.PUBLISH, "1.22.0"),
            ("1.22.0", "1.22.0", Action.PUBLISH, "1.22.0+1"),
            ("1.22.0+9", "1.22.0", Action.PUBLISH, "1.22.0+10"),
            ("1.22.0+1", "1.23.0", Action.PUBLISH, "1.23.0"),
            ("1.23.0", "1.22.0", Action.REFUSE, None),
            (None, "1.21.0", Action.REFUSE, None),
        )
        for published, tag, action, version in cases:
            got = self.plan(Kind.FIX, published, tag)
            self.assertEqual((got.action, got.version), (action, version), (published, tag))

    def test_dry_runs_build_before_the_first_plugin_release(self):
        got = resolve.plan(Kind.FIX, None, "1.21.0", dry_run=True)
        self.assertEqual((got.action, got.version), (Action.PUBLISH, "1.21.0"))

    def test_rollback_moves_the_version_forward(self):
        self.assertEqual(self.plan(Kind.ROLLBACK, "1.23.0+1").version, "1.23.0+2")
        self.assertIs(self.plan(Kind.ROLLBACK, None).action, Action.REFUSE)

    def test_check_builds_the_newest_release(self):
        self.assertEqual(self.plan(Kind.CHECK, "1.23.0", "1.23.0").version, "1.23.0")

    def test_bad_tags_and_versions(self):
        for tag in ("1.22", "v1.22.0", "1.22.0-rc.1", "", None):
            with self.assertRaises(ValueError, msg=tag):
                self.plan(Kind.RELEASE, None, tag)
        for version in ("1.22", "1.22.0+", "1.22.0-1"):
            with self.assertRaises(ValueError, msg=version):
                resolve.parse_published(version)


class PublishRule(unittest.TestCase):
    RELEASE = {
        "repository": "langgenius/dify",
        "ref": "refs/tags/1.22.0",
        "sha": "a",
        "action": "released",
        "event_tag": "1.22.0",
        "release_tag": "1.22.0",
        "main_head": None,
    }
    MANUAL = {
        "repository": "langgenius/dify",
        "ref": "refs/heads/main",
        "sha": "a",
        "action": None,
        "event_tag": None,
        "release_tag": "",
        "main_head": "a",
    }

    def may(self, kind, event, dry_run=False, **change):
        return resolve.may_publish(kind, dict(event, **change), dry_run)[0]

    def test_release_event(self):
        self.assertTrue(self.may(Kind.RELEASE, self.RELEASE))
        self.assertFalse(self.may(Kind.RELEASE, self.RELEASE, action="published"))
        self.assertFalse(self.may(Kind.RELEASE, self.RELEASE, ref="refs/heads/1.22.0"))
        self.assertFalse(self.may(Kind.RELEASE, self.RELEASE, event_tag="1.21.0"))
        self.assertFalse(self.may(Kind.RELEASE, self.RELEASE, repository="someone/dify"))
        self.assertFalse(self.may(Kind.RELEASE, self.RELEASE, dry_run=True))

    def test_run_by_hand(self):
        for kind in (Kind.FIX, Kind.ROLLBACK):
            self.assertTrue(self.may(kind, self.MANUAL))
            self.assertFalse(self.may(kind, self.MANUAL, ref="refs/heads/feature"))
            self.assertFalse(self.may(kind, self.MANUAL, ref="refs/tags/1.22.0"))
            self.assertFalse(self.may(kind, self.MANUAL, main_head="b"))

    def test_pull_requests_never_publish(self):
        self.assertFalse(self.may(Kind.CHECK, self.MANUAL))

    def test_a_skipped_run_gives_the_plan_reason(self):
        published = resolve.parse_published("1.22.0")
        skipped = resolve.plan(Kind.RELEASE, published, "1.22.0")
        self.assertEqual(resolve.publishes(skipped, True, "Dify release"), (False, skipped.reason))
        built = resolve.plan(Kind.RELEASE, None, "1.22.0")
        self.assertEqual(resolve.publishes(built, True, "Dify release"), (True, "Dify release"))
        self.assertEqual(resolve.publishes(built, False, "dry run"), (False, "dry run"))

    def test_kind_of_event(self):
        self.assertIs(resolve.kind_of("release", ""), Kind.RELEASE)
        self.assertIs(resolve.kind_of("workflow_dispatch", ""), Kind.FIX)
        self.assertIs(resolve.kind_of("workflow_dispatch", "1.22.0"), Kind.ROLLBACK)
        self.assertIs(resolve.kind_of("pull_request", ""), Kind.CHECK)


class NewestRelease(unittest.TestCase):
    def test_highest_stable_release_with_difyctl_files(self):
        def release(tag, files=True, **kw):
            assets = [{"name": f"difyctl-v{tag}-checksums.txt"}] if files else []
            return dict({"tag_name": tag, "draft": False, "prerelease": False, "assets": assets}, **kw)

        pages = [
            [
                release("1.22.0"),
                release("1.23.0", files=False),
                release("1.22.1"),
                release("1.24.0-rc.1", prerelease=True),
                release("1.10.0"),
            ]
        ]
        with patch.object(resolve, "sh", return_value=json.dumps(pages)):
            self.assertEqual(resolve.newest_release("langgenius/dify"), "1.22.1")


if __name__ == "__main__":
    unittest.main()
