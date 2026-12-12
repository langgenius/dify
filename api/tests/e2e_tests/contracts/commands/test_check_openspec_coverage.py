"""Contract tests for the OpenSpec scenario coverage check."""

from __future__ import annotations

import importlib.util
import sys
import textwrap
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_openspec_coverage.py"

SPEC = """
    # Notes

    ## Purpose

    Keep notes.

    ## Requirements

    ### Requirement: Save a note

    The system SHALL save a note.

    #### Scenario: Save succeeds

    - **WHEN** a member saves a note
    - **THEN** the note is stored

    #### Scenario: Save is refused (too long)

    - **WHEN** a member saves a note that is too long
    - **THEN** the note is refused
"""

GAPS_HEADER = """
    # Coverage gaps: Notes

    | Scenario | Status | Note |
    |---|---|---|
"""


def load_module() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("check_openspec_coverage_under_test", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


coverage = load_module()


def write(repo: Path, relative_path: str, content: str) -> None:
    path = repo / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")


def notes_repo(tmp_path: Path, *, gaps: str | None = "", python_test: str = "", web_test: str = "") -> Path:
    """A repository with one capability, ``notes``, that has two scenarios."""
    write(tmp_path, "openspec/specs/notes/spec.md", SPEC)
    if gaps is not None:
        write(tmp_path, "openspec/specs/notes/coverage-gaps.md", GAPS_HEADER + textwrap.indent(gaps, "    "))
    if python_test:
        write(tmp_path, "api/tests/unit_tests/test_notes.py", python_test)
    if web_test:
        write(tmp_path, "web/features/notes/__tests__/notes.spec.tsx", web_test)
    return tmp_path


BOTH_SCENARIOS_TESTED = """
    # spec: notes/save-succeeds
    def test_saves_a_note():
        pass


    # spec: notes/save-is-refused-too-long
    @pytest.mark.parametrize("length", [1001, 5000])
    def test_refuses_a_long_note(length):
        pass
"""


def test_slug_is_the_lower_case_title_with_other_characters_collapsed_to_hyphens() -> None:
    assert coverage.slugify("Save is refused (too long)") == "save-is-refused-too-long"
    assert coverage.slugify("EE - SSO-only app") == "ee-sso-only-app"


def test_passes_when_every_scenario_is_referenced_by_a_test(tmp_path: Path) -> None:
    result = coverage.check(notes_repo(tmp_path, python_test=BOTH_SCENARIOS_TESTED))

    assert result.errors == []
    assert [reference.reference for reference in result.references] == [
        "notes/save-succeeds",
        "notes/save-is-refused-too-long",
    ]


def test_web_tests_reference_scenarios_with_a_line_comment(tmp_path: Path) -> None:
    web_test = """
        describe('notes', () => {
          // spec: notes/save-succeeds
          it('saves a note', () => {})

          // spec: notes/save-is-refused-too-long
          it.each([1001, 5000])('refuses a note of %s characters', () => {})
        })
    """

    assert coverage.check(notes_repo(tmp_path, web_test=web_test)).errors == []


def test_gherkin_features_reference_scenarios_with_a_hash_comment(tmp_path: Path) -> None:
    repo = notes_repo(tmp_path)
    write(
        repo,
        "e2e/features/notes/notes.feature",
        """
            @notes @core
            Feature: Notes

              # spec: notes/save-succeeds
              @smoke
              Scenario: Save a note
                When I save a note
                Then the note is stored

              # spec: notes/save-is-refused-too-long
              Scenario Outline: Refuse an oversized note
                When I save a note of <length> characters
                Then the note is refused

                Examples:
                  | length |
                  | 1001   |
        """,
    )

    result = coverage.check(repo)

    assert result.errors == []
    assert [reference.reference for reference in result.references] == [
        "notes/save-succeeds",
        "notes/save-is-refused-too-long",
    ]


def test_a_scenario_without_a_test_or_a_gap_entry_fails(tmp_path: Path) -> None:
    python_test = """
        # spec: notes/save-succeeds
        def test_saves_a_note():
            pass
    """

    errors = coverage.check(notes_repo(tmp_path, python_test=python_test)).errors

    assert len(errors) == 1
    assert "scenario 'Save is refused (too long)' has no test" in errors[0]
    assert "# spec: notes/save-is-refused-too-long" in errors[0]


def test_a_listed_gap_accounts_for_an_untested_scenario(tmp_path: Path) -> None:
    python_test = """
        # spec: notes/save-succeeds
        def test_saves_a_note():
            pass
    """
    gaps = "| Save is refused (too long) | untested | The length limit is not asserted |\n"

    assert coverage.check(notes_repo(tmp_path, gaps=gaps, python_test=python_test)).errors == []


def test_a_reference_to_a_renamed_scenario_fails(tmp_path: Path) -> None:
    python_test = BOTH_SCENARIOS_TESTED.replace("notes/save-succeeds", "notes/saving-works")
    gaps = "| Save succeeds | untested | Not written yet |\n"

    errors = coverage.check(notes_repo(tmp_path, gaps=gaps, python_test=python_test)).errors

    assert len(errors) == 1
    assert errors[0].startswith("api/tests/unit_tests/test_notes.py:1: no scenario 'saving-works'")


def test_a_reference_to_an_unknown_capability_fails(tmp_path: Path) -> None:
    python_test = BOTH_SCENARIOS_TESTED + "\n\n# spec: memos/save-succeeds\ndef test_other():\n    pass\n"

    errors = coverage.check(notes_repo(tmp_path, python_test=python_test)).errors

    assert errors == ["api/tests/unit_tests/test_notes.py:12: no capability 'memos' under openspec/specs/"]


def test_a_reference_that_is_not_directly_above_a_test_fails(tmp_path: Path) -> None:
    python_test = """
        # spec: notes/save-succeeds
        LIMIT = 1000


        # spec: notes/save-is-refused-too-long
        def test_refuses_a_long_note():
            pass
    """
    gaps = "| Save succeeds | untested | Not written yet |\n"

    errors = coverage.check(notes_repo(tmp_path, gaps=gaps, python_test=python_test)).errors

    assert errors == [
        "api/tests/unit_tests/test_notes.py:1: spec reference notes/save-succeeds is not directly above a test"
    ]


def test_a_malformed_reference_fails(tmp_path: Path) -> None:
    python_test = BOTH_SCENARIOS_TESTED + "\n\n# spec: Notes/Save_Succeeds\ndef test_other():\n    pass\n"

    errors = coverage.check(notes_repo(tmp_path, python_test=python_test)).errors

    assert len(errors) == 1
    assert "malformed spec reference" in errors[0]


@pytest.mark.parametrize(
    ("gaps", "message"),
    [
        ("| Save succeeds | untested | Not written yet |\n", "is 'untested' but a test references it"),
        ("| Save succeeds | upstream | Checked in another repository |\n", "unknown status 'upstream'"),
        ("| Delete a note | untested | Not written yet |\n", "'Delete a note' is not a scenario of notes"),
        ("| Save succeeds | someday | Not written yet |\n", "unknown status 'someday'"),
        ("| Save succeeds | partial | — |\n", "needs a note"),
    ],
)
def test_a_stale_or_invalid_gap_entry_fails(tmp_path: Path, gaps: str, message: str) -> None:
    errors = coverage.check(notes_repo(tmp_path, gaps=gaps, python_test=BOTH_SCENARIOS_TESTED)).errors

    assert len(errors) == 1
    assert message in errors[0]


def test_a_partial_gap_needs_a_test_that_references_the_scenario(tmp_path: Path) -> None:
    gaps = (
        "| Save succeeds | partial | The stored text is not compared |\n"
        "| Save is refused (too long) | partial | The message is not asserted |\n"
    )
    python_test = """
        # spec: notes/save-succeeds
        def test_saves_a_note():
            pass
    """

    errors = coverage.check(notes_repo(tmp_path, gaps=gaps, python_test=python_test)).errors

    assert len(errors) == 1
    assert "'Save is refused (too long)' is 'partial' but no test references it" in errors[0]


def test_a_capability_without_a_gaps_file_is_not_required_to_be_covered(tmp_path: Path) -> None:
    python_test = """
        # spec: notes/save-succeeds
        def test_saves_a_note():
            pass


        # spec: notes/no-such-scenario
        def test_other():
            pass
    """

    result = coverage.check(notes_repo(tmp_path, gaps=None, python_test=python_test))

    assert result.opted_in == set()
    assert len(result.errors) == 1
    assert "no scenario 'no-such-scenario'" in result.errors[0]


def test_scenarios_inside_executable_blocks_are_not_markdown_scenarios(tmp_path: Path) -> None:
    repo = notes_repo(tmp_path, python_test=BOTH_SCENARIOS_TESTED)
    spec = repo / "openspec/specs/notes/spec.md"
    spec.write_text(
        spec.read_text(encoding="utf-8")
        + "\n#### Executable Scenario\n\n```gherkin\nFeature: Notes\n#### Scenario: In a block\n```\n",
        encoding="utf-8",
    )

    result = coverage.check(repo)

    assert result.errors == []
    assert [scenario.slug for scenario in result.scenarios] == ["save-succeeds", "save-is-refused-too-long"]


def test_two_scenarios_with_the_same_reference_fail(tmp_path: Path) -> None:
    repo = notes_repo(tmp_path, python_test=BOTH_SCENARIOS_TESTED)
    spec = repo / "openspec/specs/notes/spec.md"
    spec.write_text(spec.read_text(encoding="utf-8") + "\n#### Scenario: Save succeeds!\n", encoding="utf-8")

    errors = coverage.check(repo).errors

    assert len(errors) == 1
    assert "have the same reference notes/save-succeeds" in errors[0]


def test_command_reports_a_summary_and_exits_non_zero_on_problems(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = notes_repo(tmp_path, python_test=BOTH_SCENARIOS_TESTED)

    assert coverage.main(["--root", str(repo)]) == 0
    assert "| notes | 2 | 2 | 0 | 0 |" in capsys.readouterr().out

    (repo / "api/tests/unit_tests/test_notes.py").write_text("", encoding="utf-8")

    assert coverage.main(["--root", str(repo)]) == 1
    captured = capsys.readouterr()
    assert "2 OpenSpec coverage problem(s):" in captured.err


def test_report_lists_the_tests_of_every_scenario(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = notes_repo(tmp_path, python_test=BOTH_SCENARIOS_TESTED)

    assert coverage.main(["--root", str(repo), "--report"]) == 0

    out = capsys.readouterr().out
    assert "| Save a note | Save succeeds | `api/tests/unit_tests/test_notes.py:1` | — |" in out


def test_this_repository_passes() -> None:
    result = coverage.check(REPO_ROOT)

    assert result.errors == []
