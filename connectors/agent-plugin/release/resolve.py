#!/usr/bin/env python3
"""resolve.py: decide what one run of agent-plugin-release.yml builds and whether it publishes.

Run inside a checkout of langgenius/dify by the workflow's resolve job. Reads the GitHub
Actions environment, the agent-plugin-stable branch and the repository's releases, then
writes its decision to $GITHUB_OUTPUT and a summary to $GITHUB_STEP_SUMMARY.

usage: resolve.py [--release-tag X.Y.Z] [--rollback-to VERSION] [--dry-run]
"""

import argparse
import enum
import json
import os
import re
import subprocess
import sys
import typing

REPOSITORY = "langgenius/dify"
STABLE_BRANCH = "agent-plugin-stable"
MAIN_REF = "refs/heads/main"
MANIFEST = "connectors/agent-plugin/.claude-plugin/plugin.json"
RELEASE_FILE = "connectors/agent-plugin/scripts/difyctl_release.json"
# The first Dify release that ships the plugin. Publishing an older release is refused.
FIRST_PLUGIN_RELEASE = (1, 22, 0)
RELEASE_TAG = re.compile(r"(\d+)\.(\d+)\.(\d+)")
PUBLISHED_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:\+(\d+))?")


class Kind(enum.Enum):
    RELEASE = "release"  # a Dify release, from cli-release.yml
    FIX = "fix"  # a run by hand: build main with the newest release's difyctl
    ROLLBACK = "rollback"  # a run by hand: republish an earlier published version
    CHECK = "check"  # a pull request: build and test, never publish


class Action(enum.Enum):
    PUBLISH = "publish"
    SKIP = "skip"  # nothing to do; the run stays green
    REFUSE = "refuse"  # the request makes no sense; the run fails


class Plan(typing.NamedTuple):
    action: Action
    version: typing.Optional[str]
    reason: str


class Published(typing.NamedTuple):
    release: typing.Tuple[int, int, int]
    fixes: int


def parse_tag(tag):
    m = RELEASE_TAG.fullmatch(tag or "")
    if not m:
        raise ValueError(f"{tag!r} is not a stable Dify release tag (X.Y.Z)")
    return tuple(int(x) for x in m.groups())


def parse_published(version):
    m = PUBLISHED_VERSION.fullmatch(version or "")
    if not m:
        raise ValueError(f"the published plugin version {version!r} is not X.Y.Z or X.Y.Z+N")
    return Published(tuple(int(x) for x in m.groups()[:3]), int(m.group(4) or 0))


def fmt(release, fixes=0):
    core = ".".join(map(str, release))
    return f"{core}+{fixes}" if fixes else core


def plan(kind, published, tag=None, dry_run=False):
    """What a run of this kind does, given the published version (or None) and a release tag."""
    if kind is Kind.CHECK:
        return Plan(Action.PUBLISH, tag, "pull request check")
    if kind is Kind.ROLLBACK:
        if published is None:
            return Plan(Action.REFUSE, None, "nothing is published yet, so there is nothing to roll back to")
        return Plan(Action.PUBLISH, fmt(published.release, published.fixes + 1), "rollback")
    release = parse_tag(tag)
    if release < FIRST_PLUGIN_RELEASE:
        if dry_run:
            return Plan(
                Action.PUBLISH,
                tag,
                f"dry run: {tag} predates {fmt(FIRST_PLUGIN_RELEASE)}, so this run only builds and tests",
            )
        action = Action.SKIP if kind is Kind.RELEASE else Action.REFUSE
        return Plan(action, None, f"{tag} is older than {fmt(FIRST_PLUGIN_RELEASE)}, the first release with the plugin")
    if published is None or release > published.release:
        return Plan(Action.PUBLISH, tag, f"first plugin for Dify {tag}")
    if kind is Kind.RELEASE:
        why = "already published" if release == published.release else "an older release line"
        return Plan(Action.SKIP, None, f"{tag} is {why}; the branch has {fmt(published.release, published.fixes)}")
    if release == published.release:
        return Plan(Action.PUBLISH, fmt(published.release, published.fixes + 1), "fix")
    return Plan(Action.REFUSE, None, f"the newest release {tag} is older than the published plugin")


def may_publish(kind, event, dry_run):
    """(True, why) when this run may publish, else (False, why). event: GitHub context values."""
    if dry_run:
        return False, "dry run"
    if event["repository"] != REPOSITORY:
        return False, f"publishing only happens in {REPOSITORY}"
    if kind is Kind.RELEASE:
        if event["action"] != "released":
            return False, f"release action is {event['action']!r}, not 'released'"
        if event["ref"] != f"refs/tags/{event['release_tag']}" or event["event_tag"] != event["release_tag"]:
            return False, "the release event, its ref and release_tag name different tags"
        return True, "Dify release"
    if kind in (Kind.FIX, Kind.ROLLBACK):
        if event["ref"] != MAIN_REF:
            return False, "a run by hand publishes only when started from main"
        if event["sha"] != event["main_head"]:
            return False, "main has moved since this run started; start a new run"
        return True, "run by hand from main"
    return False, "pull request checks never publish"


def publishes(decision, allowed, why):
    """(publish, why) for the run: a run that builds nothing publishes nothing, for the plan's reason."""
    if decision.action is not Action.PUBLISH:
        return False, decision.reason
    return allowed, why


def kind_of(event_name, rollback_to):
    if event_name == "release":
        return Kind.RELEASE
    if event_name == "workflow_dispatch":
        return Kind.ROLLBACK if rollback_to else Kind.FIX
    return Kind.CHECK


# ---------- reading GitHub and git ----------


def sh(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def remote_head(ref):
    line = sh("git", "ls-remote", "origin", ref)
    return line.split()[0] if line else None


def stable_history(head):
    """[(commit, version)] of agent-plugin-stable, newest first."""
    if not head:
        return []
    sh("git", "fetch", "--quiet", "origin", f"+refs/heads/{STABLE_BRANCH}:refs/remotes/origin/{STABLE_BRANCH}")
    history = []
    for commit in sh("git", "rev-list", head).splitlines():
        manifest = json.loads(sh("git", "show", f"{commit}:{MANIFEST}"))
        history.append((commit, manifest["version"]))
    return history


def newest_release(repository):
    """The highest stable Dify release that has difyctl checksums."""
    releases = json.loads(sh("gh", "api", "--paginate", "--slurp", f"repos/{repository}/releases"))
    best = None
    for r in (r for page in releases for r in page):
        tag = r.get("tag_name") or ""
        if r.get("draft") or r.get("prerelease") or not RELEASE_TAG.fullmatch(tag):
            continue
        if f"difyctl-v{tag}-checksums.txt" not in {a["name"] for a in r.get("assets") or []}:
            continue
        if best is None or parse_tag(tag) > parse_tag(best):
            best = tag
    if best is None:
        raise ValueError("no Dify release has difyctl files")
    return best


def write(path_env, lines):
    path = os.environ.get(path_env)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--release-tag", default="")
    p.add_argument("--rollback-to", default="")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    env = os.environ
    payload = {}
    if env.get("GITHUB_EVENT_PATH"):
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            payload = json.load(f)
    kind = kind_of(env["GITHUB_EVENT_NAME"], a.rollback_to)
    try:
        stable_head = remote_head(f"refs/heads/{STABLE_BRANCH}")
        history = stable_history(stable_head)
        published = parse_published(history[0][1]) if history else None
        tag = (
            a.release_tag
            if kind is Kind.RELEASE
            else (None if kind is Kind.ROLLBACK else newest_release(env["GITHUB_REPOSITORY"]))
        )
        rollback_commit = ""
        source_commit = env["GITHUB_SHA"]
        if kind is Kind.ROLLBACK:
            rollback_commit = next((c for c, v in history if v == a.rollback_to), "")
            if not rollback_commit:
                raise ValueError(f"{a.rollback_to} was never published on {STABLE_BRANCH}")
            # A rollback brings back that version's difyctl too.
            tag = json.loads(sh("git", "show", f"{rollback_commit}:{RELEASE_FILE}"))["version"]
            source_commit = rollback_commit
        decision = plan(kind, published, tag, a.dry_run)
        allowed, why = may_publish(
            kind,
            {
                "repository": env["GITHUB_REPOSITORY"],
                "ref": env["GITHUB_REF"],
                "sha": env["GITHUB_SHA"],
                "action": payload.get("action"),
                "event_tag": (payload.get("release") or {}).get("tag_name"),
                "release_tag": a.release_tag,
                "main_head": remote_head(MAIN_REF) if kind in (Kind.FIX, Kind.ROLLBACK) else None,
            },
            a.dry_run,
        )
    except (ValueError, KeyError, subprocess.CalledProcessError) as e:
        sys.exit(f"resolve failed: {e}")
    if decision.action is Action.REFUSE:
        sys.exit(f"refused: {decision.reason}")
    build = decision.action is Action.PUBLISH
    publish, why = publishes(decision, allowed, why)
    write(
        "GITHUB_OUTPUT",
        [
            f"build={str(build).lower()}",
            f"publish={str(publish).lower()}",
            f"version={decision.version or ''}",
            f"difyctl_tag={tag or ''}",
            f"rollback_commit={rollback_commit}",
            f"source_commit={source_commit}",
            f"stable_head={stable_head or ''}",
        ],
    )
    write(
        "GITHUB_STEP_SUMMARY",
        [
            "### Agent plugin",
            "",
            f"- Run: {kind.value}, {decision.action.value} ({decision.reason})",
            f"- New version: {decision.version or 'none'}",
            f"- difyctl from Dify release: {tag}",
            f"- Source commit: {source_commit}",
            f"- Published now: {fmt(published.release, published.fixes) if published else 'nothing yet'}",
            f"- Publishes: {'yes' if publish else 'no'} ({why})",
        ],
    )
    print(
        json.dumps(
            {
                "kind": kind.value,
                "action": decision.action.value,
                "version": decision.version,
                "difyctl_tag": tag,
                "publish": publish,
                "why": why,
            }
        )
    )


if __name__ == "__main__":
    main()
