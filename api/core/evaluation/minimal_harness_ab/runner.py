"""Runner boundary for the A/B validation.

The offline script replays recorded outcomes. A live collector can implement the
same ``AgentRunner`` protocol against a deployed backend to produce those
recordings, keeping report generation independent of how runs are obtained.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .models import EvalTask, HarnessProfile, ModelSpec, RunOutcome


class MissingRunError(LookupError):
    """A required ``(task, profile, model)`` cell was not recorded."""


class AgentRunner(Protocol):
    """Produce one run outcome for a task under a profile and model."""

    def run(self, task: EvalTask, *, profile: HarnessProfile, model: ModelSpec) -> RunOutcome:
        """Return the recorded outcome for exactly this cell."""
        ...


class RecordedRunner:
    """Replay recorded outcomes, failing fast on any missing matrix cell.

    Precondition: ``outcomes`` may contain any subset of cells; duplicates for the
    same ``(task_id, profile, model)`` are rejected.
    """

    def __init__(self, outcomes: Sequence[RunOutcome]) -> None:
        """Index outcomes by cell and reject duplicate cells."""
        self._index: dict[tuple[str, HarnessProfile, str], RunOutcome] = {}
        for outcome in outcomes:
            key = (outcome.task_id, outcome.profile, outcome.model)
            if key in self._index:
                raise ValueError(
                    f"Duplicate recorded outcome for task={outcome.task_id!r} "
                    f"profile={outcome.profile.value} model={outcome.model!r}"
                )
            self._index[key] = outcome

    def run(self, task: EvalTask, *, profile: HarnessProfile, model: ModelSpec) -> RunOutcome:
        """Return the recorded outcome for the requested cell or raise."""
        key = (task.id, profile, model.name)
        outcome = self._index.get(key)
        if outcome is None:
            raise MissingRunError(
                f"No recorded outcome for task={task.id!r} profile={profile.value} model={model.name!r}"
            )
        return outcome
