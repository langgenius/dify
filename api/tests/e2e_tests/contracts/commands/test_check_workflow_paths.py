"""Check workflow path patterns, and that guard changes trigger the jobs that run them."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = REPO_ROOT / "scripts" / "check_workflow_paths.py"
MAIN_CI = REPO_ROOT / ".github/workflows/main-ci.yml"
STYLE = REPO_ROOT / ".github/workflows/style.yml"

WORKFLOW = """
on:
  pull_request:
    paths:
      - 'docs/**'
      - 'gone/**'
jobs:
  changes:
    steps:
      - uses: dorny/paths-filter@v4
        with:
          filters: |
            shared: &shared
              - 'shared.txt'
            api:
              - *shared
              - 'api/old.py'
              - '!api/**/*.md'
              - '**/*.cts'
"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_workflow_paths_under_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load()


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("api/**", "api/core/db/x.py", True),
        ("api/**", "apis/x.py", False),
        ("**/*.md", "README.md", True),
        ("api/**/tests/**", "api/tests/x.py", True),
        ("scripts/*.py", "scripts/rules/x.py", False),
        ("web/**/*.{spec,test}.*", "web/a/b.test.tsx", True),
        ("web/**/*.{spec,test}.*", "web/a/b.tsx", False),
        (r"web/\(console\)/**", "web/(console)/page.tsx", True),
        ("**/*.[pP][nN][gG]", "docs/a.PNG", True),
        ("**/*.[pP][nN][gG]", "docs/a.svg", False),
        ("api/**/[^.]*", "api/a/x.py", True),
        ("api/**/[^.]*", "api/a/.env.example", False),
        ("api/**/[!.]*", "api/a/.env.example", True),
        ("**/Dockerfile", "api/Dockerfile", True),
        ("**Dockerfile", "api/Dockerfile", False),
    ],
)
def test_patterns_match_like_picomatch(pattern: str, path: str, expected: bool) -> None:
    assert checker.matches([pattern], path) is expected


def test_an_exclusion_is_final() -> None:
    patterns = ["!api/**/*.md", "api/**"]
    assert checker.matches(patterns, "api/app.py")
    assert not checker.matches(patterns, "api/README.md")


def test_every_list_reports_the_patterns_without_files() -> None:
    files = ["docs/a.md", "shared.txt", "api/README.md"]
    assert checker.find_stale(WORKFLOW, files) == [("on.pull_request.paths", "gone/**"), ("api", "api/old.py")]


def test_repository_patterns_are_current(capsys: pytest.CaptureFixture[str]) -> None:
    assert checker.main() == 0, capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "path", "expected"),
    [
        ("api", "api/openapi/markdown/console-openapi.md", True),
        ("api", "api/AGENTS.md", False),
        ("e2e", "api/tests/e2e_tests/middleware/.env.example", True),
        ("e2e", "api/tests/unit_tests/test_app.py", False),
    ],
)
def test_exclusions_keep_files_that_the_jobs_read(name: str, path: str, expected: bool) -> None:
    filters = dict(checker.pattern_lists(MAIN_CI.read_text(encoding="utf-8")))
    assert checker.matches(filters[name], path) is expected


@pytest.mark.parametrize("name", ["api", "python-style"])
def test_guard_changes_trigger_their_jobs(name: str) -> None:
    """Every script the style job runs, and every ast-grep rule, selects the jobs that verify it."""
    filters = dict(checker.pattern_lists(MAIN_CI.read_text(encoding="utf-8")))
    guards = set(re.findall(r"scripts/\w+\.py", STYLE.read_text(encoding="utf-8")))
    rules = {path.relative_to(REPO_ROOT).as_posix() for path in (REPO_ROOT / "scripts/ast_grep_rules").iterdir()}
    assert guards
    assert rules
    paths = (
        guards | rules | {"scripts/ast_grep_guard.py", ".github/workflows/style.yml", ".github/workflows/main-ci.yml"}
    )
    assert [path for path in sorted(paths) if not checker.matches(filters[name], path)] == []


def test_every_checked_image_type_triggers_the_image_check() -> None:
    """The checker compares lower-cased extensions, so every case of each one must trigger it."""
    source = (REPO_ROOT / "packages/image-resources/check-image-resources.ts").read_text(encoding="utf-8")
    block = re.search(r"imageExtensions = new Set\(\[(.*?)\]\)", source, re.DOTALL)
    assert block is not None
    extensions = re.findall(r"'(\.\w+)'", block.group(1))
    assert extensions
    workflow = (REPO_ROOT / ".github/workflows/image-resources.yml").read_text(encoding="utf-8")
    patterns = dict(checker.pattern_lists(workflow))["on.pull_request.paths"]
    paths = [f"docs/a{variant}" for ext in extensions for variant in (ext, ext.upper(), ext.title())]
    assert [path for path in paths if not checker.matches(patterns, path)] == []
