"""End-to-end orchestration of scoring, aggregation, and the guard."""

import pytest

from core.evaluation.minimal_harness_ab.evaluate import evaluate
from core.evaluation.minimal_harness_ab.models import (
    CheckerKind,
    CheckerSpec,
    EvalTask,
    HarnessProfile,
    ModelSpec,
    ModelTier,
    RunOutcome,
)
from core.evaluation.minimal_harness_ab.runner import MissingRunError, RecordedRunner


def _tasks() -> list[EvalTask]:
    return [EvalTask(id="t1", prompt="p", checker=CheckerSpec(kind=CheckerKind.EXACT, value="42"))]


def _models() -> list[ModelSpec]:
    return [
        ModelSpec(name="frontier", tier=ModelTier.FRONTIER),
        ModelSpec(name="weak", tier=ModelTier.WEAK),
    ]


def test_evaluate_builds_report_for_every_cell() -> None:
    outcomes = [
        RunOutcome(task_id="t1", profile=profile, model=model, output="42")
        for profile in (HarnessProfile.STANDARD, HarnessProfile.MINIMAL)
        for model in ("frontier", "weak")
    ]
    report = evaluate(tasks=_tasks(), models=_models(), runner=RecordedRunner(outcomes))
    assert len(report.results) == 4
    assert report.threshold.passed
    assert {summary.model for summary in report.summaries} == {"frontier", "weak"}


def test_evaluate_raises_when_matrix_incomplete() -> None:
    outcomes = [RunOutcome(task_id="t1", profile=HarnessProfile.STANDARD, model="frontier", output="42")]
    with pytest.raises(MissingRunError):
        evaluate(tasks=_tasks(), models=_models(), runner=RecordedRunner(outcomes))


def test_evaluate_flags_weak_tier_regression() -> None:
    outputs = {
        (HarnessProfile.STANDARD, "frontier"): "42",
        (HarnessProfile.MINIMAL, "frontier"): "42",
        (HarnessProfile.STANDARD, "weak"): "42",
        (HarnessProfile.MINIMAL, "weak"): "nope",
    }
    outcomes = [
        RunOutcome(task_id="t1", profile=profile, model=model, output=output)
        for (profile, model), output in outputs.items()
    ]
    report = evaluate(tasks=_tasks(), models=_models(), runner=RecordedRunner(outcomes), allowed_drop=0.05)
    assert not report.threshold.passed
