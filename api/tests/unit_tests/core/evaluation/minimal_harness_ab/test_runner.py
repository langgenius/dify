"""Recorded-run runner boundary for the A/B validation."""

import pytest

from core.evaluation.minimal_harness_ab.models import (
    EvalTask,
    HarnessProfile,
    ModelSpec,
    ModelTier,
    RunOutcome,
)
from core.evaluation.minimal_harness_ab.runner import MissingRunError, RecordedRunner


def _task() -> EvalTask:
    return EvalTask(id="t", prompt="p")


def _model() -> ModelSpec:
    return ModelSpec(name="m", tier=ModelTier.FRONTIER)


def test_recorded_runner_replays_cell() -> None:
    outcome = RunOutcome(task_id="t", profile=HarnessProfile.MINIMAL, model="m", output="ok")
    runner = RecordedRunner([outcome])
    assert runner.run(_task(), profile=HarnessProfile.MINIMAL, model=_model()) is outcome


def test_recorded_runner_raises_for_missing_cell() -> None:
    runner = RecordedRunner([])
    with pytest.raises(MissingRunError):
        runner.run(_task(), profile=HarnessProfile.STANDARD, model=_model())


def test_recorded_runner_rejects_duplicates() -> None:
    outcome = RunOutcome(task_id="t", profile=HarnessProfile.MINIMAL, model="m")
    with pytest.raises(ValueError, match="Duplicate recorded outcome"):
        RecordedRunner([outcome, outcome])
