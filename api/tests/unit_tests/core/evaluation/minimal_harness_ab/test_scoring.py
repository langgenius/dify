"""Deterministic checker scoring for the A/B validation report."""

from core.evaluation.minimal_harness_ab.models import (
    CheckerKind,
    CheckerSpec,
    EvalTask,
    HarnessProfile,
    RunOutcome,
)
from core.evaluation.minimal_harness_ab.scoring import score_outcome


def _outcome(output: str = "", *, error: str | None = None) -> RunOutcome:
    return RunOutcome(task_id="t", profile=HarnessProfile.STANDARD, model="m", output=output, error=error)


def _task(kind: CheckerKind, value: str | None = None) -> EvalTask:
    return EvalTask(id="t", prompt="p", checker=CheckerSpec(kind=kind, value=value))


def test_exact_checker_passes_only_on_match() -> None:
    task = _task(CheckerKind.EXACT, "42")
    assert score_outcome(task, _outcome("42")) == 1.0
    assert score_outcome(task, _outcome(" 42 ")) == 1.0
    assert score_outcome(task, _outcome("41")) == 0.0


def test_contains_checker_detects_substring() -> None:
    task = _task(CheckerKind.CONTAINS, "DIFY_OK")
    assert score_outcome(task, _outcome("...DIFY_OK...")) == 1.0
    assert score_outcome(task, _outcome("nope")) == 0.0


def test_regex_checker_matches_pattern() -> None:
    task = _task(CheckerKind.REGEX, r"\d{4}-\d{2}-\d{2}")
    assert score_outcome(task, _outcome("2026-12-07")) == 1.0
    assert score_outcome(task, _outcome("07/12/2026")) == 0.0


def test_none_checker_requires_non_empty_output() -> None:
    task = _task(CheckerKind.NONE)
    assert score_outcome(task, _outcome("anything")) == 1.0
    assert score_outcome(task, _outcome("   ")) == 0.0


def test_recorded_error_always_scores_zero() -> None:
    task = _task(CheckerKind.EXACT, "42")
    assert score_outcome(task, _outcome("42", error="boom")) == 0.0


def test_missing_expected_value_scores_zero() -> None:
    task = _task(CheckerKind.EXACT, None)
    assert score_outcome(task, _outcome("42")) == 0.0
