# /// script
# requires-python = ">=3.13"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Reject workflow path patterns that match no tracked file.

A renamed or deleted file leaves its old path in `on.<event>.paths` and
`dorny/paths-filter` lists, and the jobs behind them silently stop running.
This check cannot find a path that a list should contain but does not.

Preconditions: Run from a Git checkout. `uv run --script` installs PyYAML.

Postconditions: `**/*.ext` patterns may match nothing, because they select a
file type wherever it appears. `**` spans directories only as a whole path
segment, as in picomatch: `**Dockerfile` does not match `api/Dockerfile`. A character set is negated
with `[^.]`; picomatch reads the `!` in `[!.]` literally.
Exit codes are 0 for success and 1 for violations.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = Path(".github/workflows")

_FILE_TYPE = re.compile(r"^!?\*\*/\*\.(?:\w|\[\w+\])+$")
_TOKEN = re.compile(
    r"(?P<dirs>(?:^|(?<=/))\*\*/)|(?P<rest>(?:^|(?<=/))\*\*$)|(?P<star>\*+)|(?P<set>\[\^?[\w.!-]+\])|\\(?P<escaped>.)|(?P<char>.)"
)


def compile_pattern(pattern: str) -> re.Pattern[str]:
    """Translate a glob, without its leading `!`, to a regex for a whole repository path."""

    def translate(glob: str) -> str:
        result = ""
        braces = 0
        for token in _TOKEN.finditer(glob):
            if token["dirs"]:
                result += "(?:.*/)?"
            elif token["rest"]:
                result += ".*"
            elif token["star"]:
                result += "[^/]*"
            elif token["set"]:
                result += token["set"]
            elif token["escaped"]:
                result += re.escape(token["escaped"])
            elif token["char"] == "?":
                result += "[^/]"
            elif token["char"] == "{":
                braces += 1
                result += "(?:"
            elif token["char"] == "}" and braces:
                braces -= 1
                result += ")"
            elif token["char"] == "," and braces:
                result += "|"
            else:
                result += re.escape(token["char"])
        return result

    return re.compile(translate(pattern.removeprefix("!")))


def matches(patterns: Sequence[str], path: str) -> bool:
    """Match like paths-filter's `some-with-excludes`: any pattern matches and no `!` pattern does."""
    included = any(compile_pattern(p).fullmatch(path) for p in patterns if not p.startswith("!"))
    return included and not any(compile_pattern(p).fullmatch(path) for p in patterns if p.startswith("!"))


def _flatten(patterns: object) -> Iterator[str]:
    if isinstance(patterns, str):
        yield patterns
    elif isinstance(patterns, list):
        for item in patterns:
            yield from _flatten(item)
    elif patterns is not None:
        raise TypeError(f"Unsupported path pattern: {patterns!r}")


def pattern_lists(workflow: str) -> Iterator[tuple[str, list[str]]]:
    """Yield every named path list in a workflow file's text."""
    document = yaml.load(workflow, Loader=yaml.BaseLoader)
    events = document.get("on")
    if isinstance(events, dict):
        for event, options in events.items():
            for key in ("paths", "paths-ignore"):
                if isinstance(options, dict) and key in options:
                    yield f"on.{event}.{key}", list(_flatten(options[key]))
    for job in document.get("jobs", {}).values():
        for step in job.get("steps", []):
            if step.get("uses", "").startswith("dorny/paths-filter@"):
                filters = yaml.load(step["with"]["filters"], Loader=yaml.BaseLoader)
                for name, patterns in filters.items():
                    yield name, list(_flatten(patterns))


def find_stale(workflow: str, files: Sequence[str]) -> list[tuple[str, str]]:
    """Return each `(list name, pattern)` that matches none of `files`."""
    return [
        (name, pattern)
        for name, patterns in pattern_lists(workflow)
        for pattern in patterns
        if not _FILE_TYPE.match(pattern) and not any(map(compile_pattern(pattern).fullmatch, files))
    ]


def main() -> int:
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    files = listing.stdout.rstrip("\0").split("\0")
    stale = 0
    for workflow in sorted((REPO_ROOT / WORKFLOWS_DIR).glob("*.y*ml")):
        source = workflow.read_text(encoding="utf-8")
        path = workflow.relative_to(REPO_ROOT).as_posix()
        for name, pattern in find_stale(source, files):
            stale += 1
            line = next((number for number, text in enumerate(source.splitlines(), 1) if pattern in text), 1)
            print(f"::error file={path},line={line}::`{pattern}` in `{name}` matches no file. Update or remove it.")
    if stale:
        return 1
    print("Every workflow path pattern matches a tracked file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
