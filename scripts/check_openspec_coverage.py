#!/usr/bin/env python3
"""Check that OpenSpec scenarios and the tests that verify them agree.

A test declares the scenario it verifies with a comment directly above it::

    // spec: knowledge-tidy/enable-duplicate-detection-only
    it('enables free duplicate detection without token consent', ...)

    # spec: knowledge-tidy/conflict-detection-requested-without-acknowledgment
    def test_conflict_detection_requires_cost_acknowledgment(): ...

The reference is ``<capability>/<scenario slug>``: the directory under
``openspec/specs/`` and the ``#### Scenario:`` title in lower case with every
run of other characters replaced by one hyphen.

A capability opts in by having ``openspec/specs/<capability>/coverage-gaps.md``,
a table of the scenarios that are knowingly not (fully) verified here:

    | Scenario | Status | Note |
    | <scenario title> | untested | why, or what test is missing |
    | <scenario title> | upstream | the test in another repository |
    | <scenario title> | partial  | what the linked tests do not assert |

The check fails when
  * a test references a capability or scenario that does not exist;
  * a ``spec:`` comment is not directly above a test;
  * two scenarios of one capability have the same slug;
  * a scenario of an opted-in capability has neither a test nor a gap entry;
  * a gap entry names a scenario that does not exist, is ``untested`` or
    ``upstream`` although a test references it, or is ``partial`` although no
    test references it.

``--report`` prints the scenario-to-test table instead of the summary.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SPECS_DIR = Path("openspec/specs")
GAPS_FILE = "coverage-gaps.md"
TEST_ROOTS = ("api/tests", "web", "e2e", "packages", "dify-agent", "cli", "sdks")
PRUNED_DIRS = frozenset(
    {
        "node_modules",
        ".next",
        "dist",
        "build",
        "coverage",
        ".venv",
        "__pycache__",
        ".git",
        ".turbo",
        "storage",
    }
)

# The check's own tests contain example references inside string fixtures.
EXCLUDED_FILES = frozenset(
    {"api/tests/e2e_tests/contracts/commands/test_check_openspec_coverage.py"}
)

_TEST_FILE = re.compile(
    r"(^test_.*\.py$)|(_test\.py$)|(\.(spec|test)\.(ts|tsx|js|jsx|mts)$)|(\.steps\.ts$)"
)
_MARKER = re.compile(r"^\s*(?://|#)\s*spec:\s*(\S+)\s*$")
_REFERENCE = re.compile(r"^([a-z0-9][a-z0-9-]*)/([a-z0-9][a-z0-9-]*)$")
_TEST_DECLARATION = re.compile(
    r"^\s*(?:(?:async\s+)?def\s+test\w*\s*\(|class\s+Test\w*|(?:it|test|describe|Scenario)\b[\w.]*\s*[(`])"
)
_SKIPPABLE = re.compile(r"^\s*(?:$|//|#|@|/\*|\*)")
_SCENARIO = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
_REQUIREMENT = re.compile(r"^###\s+Requirement:\s*(.+?)\s*$")
_TABLE_ROW = re.compile(r"^\|(.+)\|\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


class GapStatus(StrEnum):
    UNTESTED = "untested"
    UPSTREAM = "upstream"
    PARTIAL = "partial"


@dataclass(frozen=True)
class Scenario:
    capability: str
    requirement: str
    title: str
    slug: str

    @property
    def reference(self) -> str:
        return f"{self.capability}/{self.slug}"


@dataclass(frozen=True)
class TestReference:
    reference: str
    path: str
    line: int


@dataclass(frozen=True)
class Gap:
    capability: str
    title: str
    slug: str
    status: GapStatus
    note: str
    line: int


@dataclass
class Result:
    scenarios: list[Scenario] = field(default_factory=list)
    references: list[TestReference] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    opted_in: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)

    def tests_for(self, scenario: Scenario) -> list[TestReference]:
        return [ref for ref in self.references if ref.reference == scenario.reference]


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def _outside_fences(lines: Iterable[str]) -> Iterator[tuple[int, str]]:
    """Yield (line number, line) for lines that are not inside a fenced code block."""
    closing: re.Pattern[str] | None = None
    for number, line in enumerate(lines, start=1):
        if closing is not None:
            if closing.match(line):
                closing = None
            continue
        opening = _FENCE.match(line)
        if opening:
            fence = opening.group(1)
            closing = re.compile(
                rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$"
            )
            continue
        yield number, line


def read_scenarios(root: Path, result: Result) -> None:
    specs_dir = root / SPECS_DIR
    if not specs_dir.is_dir():
        return
    for directory in sorted(path for path in specs_dir.iterdir() if path.is_dir()):
        spec = directory / "spec.md"
        if not spec.is_file():
            continue
        capability = directory.name
        requirement = ""
        seen: dict[str, str] = {}
        for _, line in _outside_fences(spec.read_text(encoding="utf-8").splitlines()):
            heading = _REQUIREMENT.match(line)
            if heading:
                requirement = heading.group(1)
                continue
            match = _SCENARIO.match(line)
            if not match:
                continue
            title = match.group(1)
            slug = slugify(title)
            if slug in seen:
                result.errors.append(
                    f"{spec.relative_to(root)}: scenarios {seen[slug]!r} and {title!r} have the same reference "
                    f"{capability}/{slug}; rename one"
                )
                continue
            seen[slug] = title
            result.scenarios.append(Scenario(capability, requirement, title, slug))
        if (directory / GAPS_FILE).is_file():
            result.opted_in.add(capability)


def read_gaps(root: Path, result: Result) -> None:
    for capability in sorted(result.opted_in):
        path = root / SPECS_DIR / capability / GAPS_FILE
        relative = path.relative_to(root)
        seen: set[str] = set()
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            row = _TABLE_ROW.match(line)
            if not row:
                continue
            cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", row.group(1))]
            if (
                len(cells) < 3
                or cells[0].lower() == "scenario"
                or set(cells[0]) <= {"-", ":", " "}
            ):
                continue
            title, status_text, note = (
                cells[0],
                cells[1].lower(),
                " | ".join(cells[2:]).strip(),
            )
            try:
                status = GapStatus(status_text)
            except ValueError:
                allowed = ", ".join(status.value for status in GapStatus)
                result.errors.append(
                    f"{relative}:{number}: unknown status {cells[1]!r}; use one of {allowed}"
                )
                continue
            slug = slugify(title)
            if slug in seen:
                result.errors.append(
                    f"{relative}:{number}: scenario {title!r} is listed twice"
                )
                continue
            seen.add(slug)
            if not note or note in {"-", "—"}:
                result.errors.append(
                    f"{relative}:{number}: gap for {title!r} needs a note"
                )
            result.gaps.append(Gap(capability, title, slug, status, note, number))


def iter_test_files(root: Path) -> Iterator[Path]:
    for test_root in TEST_ROOTS:
        base = root / test_root
        if not base.is_dir():
            continue
        for current, directories, files in os.walk(base):
            directories[:] = sorted(
                name for name in directories if name not in PRUNED_DIRS
            )
            for name in sorted(files):
                if _TEST_FILE.search(name):
                    yield Path(current) / name


def read_references(root: Path, result: Result) -> None:
    for path in iter_test_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "spec:" not in text:
            continue
        lines = text.splitlines()
        relative = path.relative_to(root).as_posix()
        if relative in EXCLUDED_FILES:
            continue
        for index, line in enumerate(lines):
            marker = _MARKER.match(line)
            if not marker:
                continue
            reference = marker.group(1)
            location = f"{relative}:{index + 1}"
            if not _REFERENCE.match(reference):
                result.errors.append(
                    f"{location}: malformed spec reference {reference!r}; use <capability>/<slug>"
                )
                continue
            following = next(
                (later for later in lines[index + 1 :] if not _SKIPPABLE.match(later)),
                "",
            )
            if not _TEST_DECLARATION.match(following):
                result.errors.append(
                    f"{location}: spec reference {reference} is not directly above a test"
                )
                continue
            result.references.append(TestReference(reference, relative, index + 1))


def cross_check(result: Result) -> None:
    by_reference = {scenario.reference: scenario for scenario in result.scenarios}
    capabilities = {scenario.capability for scenario in result.scenarios}
    referenced: set[str] = set()
    for ref in result.references:
        capability, _, slug = ref.reference.partition("/")
        if ref.reference in by_reference:
            referenced.add(ref.reference)
        elif capability in capabilities:
            result.errors.append(
                f"{ref.path}:{ref.line}: no scenario {slug!r} in openspec/specs/{capability}/spec.md "
                "(was the scenario renamed or removed?)"
            )
        else:
            result.errors.append(
                f"{ref.path}:{ref.line}: no capability {capability!r} under openspec/specs/"
            )

    gaps = {f"{gap.capability}/{gap.slug}": gap for gap in result.gaps}
    for key, gap in gaps.items():
        location = f"{SPECS_DIR.as_posix()}/{gap.capability}/{GAPS_FILE}:{gap.line}"
        if key not in by_reference:
            result.errors.append(
                f"{location}: {gap.title!r} is not a scenario of {gap.capability}"
            )
        elif gap.status is GapStatus.PARTIAL and key not in referenced:
            result.errors.append(
                f"{location}: {gap.title!r} is 'partial' but no test references it"
            )
        elif gap.status is not GapStatus.PARTIAL and key in referenced:
            result.errors.append(
                f"{location}: {gap.title!r} is '{gap.status.value}' but a test references it; "
                "remove the entry or mark it 'partial'"
            )

    for scenario in result.scenarios:
        if scenario.capability not in result.opted_in:
            continue
        if scenario.reference not in referenced and scenario.reference not in gaps:
            result.errors.append(
                f"{SPECS_DIR.as_posix()}/{scenario.capability}/spec.md: scenario {scenario.title!r} has no test. "
                f"Add '# spec: {scenario.reference}' above the test that verifies it, "
                f"or list it in {GAPS_FILE} with a reason"
            )


def check(root: Path) -> Result:
    result = Result()
    read_scenarios(root, result)
    read_gaps(root, result)
    read_references(root, result)
    cross_check(result)
    return result


def render_summary(result: Result) -> str:
    lines = [
        "| Capability | Scenarios | Tested | Partial | Upstream | Untested |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for capability in sorted(result.opted_in):
        scenarios = [
            scenario
            for scenario in result.scenarios
            if scenario.capability == capability
        ]
        counts = {status: 0 for status in GapStatus}
        for gap in result.gaps:
            if gap.capability == capability:
                counts[gap.status] += 1
        tested = (
            sum(1 for scenario in scenarios if result.tests_for(scenario))
            - counts[GapStatus.PARTIAL]
        )
        lines.append(
            f"| {capability} | {len(scenarios)} | {tested} | {counts[GapStatus.PARTIAL]} "
            f"| {counts[GapStatus.UPSTREAM]} | {counts[GapStatus.UNTESTED]} |"
        )
    return "\n".join(lines)


def render_report(result: Result) -> str:
    gaps = {f"{gap.capability}/{gap.slug}": gap for gap in result.gaps}
    lines: list[str] = []
    for capability in sorted(result.opted_in):
        lines += [
            f"## {capability}",
            "",
            "| Requirement | Scenario | Tests | Gap |",
            "|---|---|---|---|",
        ]
        for scenario in result.scenarios:
            if scenario.capability != capability:
                continue
            tests = (
                "<br>".join(
                    f"`{ref.path}:{ref.line}`" for ref in result.tests_for(scenario)
                )
                or "—"
            )
            gap = gaps.get(scenario.reference)
            note = f"{gap.status.value}: {gap.note}" if gap else "—"
            lines.append(
                f"| {scenario.requirement} | {scenario.title} | {tests} | {note} |"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root (default: this checkout).",
    )
    parser.add_argument(
        "--report", action="store_true", help="Print the scenario-to-test table."
    )
    args = parser.parse_args(argv)

    result = check(args.root.resolve())
    sys.stdout.write(
        (render_report(result) if args.report else render_summary(result)) + "\n"
    )
    if result.errors:
        sys.stderr.write(f"\n{len(result.errors)} OpenSpec coverage problem(s):\n")
        for error in result.errors:
            sys.stderr.write(f"  {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
