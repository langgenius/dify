"""Load the comparison task set and recorded runs from JSON boundaries.

Both files are external inputs, so they are validated through Pydantic models
before any report logic runs.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from .models import EvalTask, ModelSpec, RunOutcome


class TaskSet(BaseModel):
    """The task set and the models to compare across it."""

    tasks: list[EvalTask] = Field(min_length=1)
    models: list[ModelSpec] = Field(min_length=1)


class RecordedRuns(BaseModel):
    """A container for recorded run outcomes."""

    runs: list[RunOutcome] = Field(min_length=1)


def load_taskset(path: str | Path) -> TaskSet:
    """Read and validate a task-set JSON file."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return TaskSet.model_validate(payload)


def load_runs(path: str | Path) -> list[RunOutcome]:
    """Read and validate a recorded-runs JSON file."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return RecordedRuns.model_validate(payload).runs
