"""Typed contracts for the minimal-harness A/B validation report.

The validation module is an offline analysis tool (not part of CI). It consumes
recorded ``standard``/``minimal`` run outcomes for a fixed task set and produces
a comparison report that mirrors the paper's ablation table.

Invariants owned here:
- Every recorded outcome identifies exactly one ``(task_id, profile, model)`` cell.
- A ``TaskResult`` couples a scored outcome with the model tier that the
  weak-tier regression guard needs.
- Report summaries aggregate only validated results.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class HarnessProfile(StrEnum):
    """The two harness profiles compared by the validation module."""

    STANDARD = "standard"
    MINIMAL = "minimal"


class ModelTier(StrEnum):
    """Model capability tier used for the weak-tier regression guard."""

    FRONTIER = "frontier"
    WEAK = "weak"


class CheckerKind(StrEnum):
    """Deterministic scoring strategies applied to a task's final output."""

    NONE = "none"
    EXACT = "exact"
    CONTAINS = "contains"
    REGEX = "regex"


class CheckerSpec(BaseModel):
    """One deterministic check applied to a run's final output.

    ``value`` is required for every kind except ``NONE``; a missing value scores
    the run as a failure rather than raising during report generation.
    """

    kind: CheckerKind = CheckerKind.NONE
    value: str | None = None


class EvalTask(BaseModel):
    """One task in the comparison task set."""

    id: str = Field(min_length=1)
    prompt: str
    checker: CheckerSpec = Field(default_factory=CheckerSpec)
    success_criteria: list[str] = Field(default_factory=list)


class ModelSpec(BaseModel):
    """One model under comparison and its capability tier."""

    name: str = Field(min_length=1)
    tier: ModelTier


class RunOutcome(BaseModel):
    """One recorded Agent run for a ``(task, profile, model)`` cell.

    ``context_window_tokens`` is ``None`` when the run did not report a window;
    such cells are excluded from the mean context-peak fraction rather than
    treated as zero occupancy.
    """

    task_id: str = Field(min_length=1)
    profile: HarnessProfile
    model: str = Field(min_length=1)
    output: str = ""
    turns: int = Field(default=0, ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    context_peak_tokens: int = Field(default=0, ge=0)
    context_window_tokens: int | None = Field(default=None, gt=0)
    elapsed_seconds: float = Field(default=0.0, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    error: str | None = None


class TaskResult(BaseModel):
    """A scored outcome bound to its model tier for threshold evaluation."""

    task_id: str
    profile: HarnessProfile
    model: str
    tier: ModelTier
    score: float = Field(ge=0, le=1)
    outcome: RunOutcome


class ProfileModelSummary(BaseModel):
    """Aggregate statistics for one ``(profile, model)`` group."""

    profile: HarnessProfile
    model: str
    tier: ModelTier
    task_count: int = Field(ge=1)
    mean_score: float = Field(ge=0, le=1)
    mean_turns: float = Field(ge=0)
    total_tokens: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0)
    mean_context_peak_fraction: float | None = Field(default=None, ge=0)


class ThresholdViolation(BaseModel):
    """One weak-tier model whose minimal score dropped past the allowance."""

    model: str
    standard_score: float
    minimal_score: float
    allowed_drop: float


class ThresholdResult(BaseModel):
    """Weak-tier guard outcome; ``passed`` is true only with no violations."""

    allowed_drop: float = Field(ge=0)
    passed: bool
    violations: list[ThresholdViolation] = Field(default_factory=list)


class EvalReport(BaseModel):
    """The complete comparison report consumed by the renderers."""

    tasks: list[EvalTask]
    models: list[ModelSpec]
    results: list[TaskResult]
    summaries: list[ProfileModelSummary]
    threshold: ThresholdResult
