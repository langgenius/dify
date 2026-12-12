"""Offline standard-vs-minimal harness A/B validation module.

This package is an opt-in analysis tool (not part of CI). It replays recorded
Agent run outcomes for a fixed task set and produces the paper-style ablation
report, failing when a weak-tier model regresses past the agreed threshold.
"""

from __future__ import annotations

from .collect import (
    DEFAULT_PROFILES,
    AgentBackendRunner,
    collect_main,
    collect_runs,
    load_agent_runner,
    write_runs,
)
from .evaluate import evaluate
from .models import (
    CheckerKind,
    CheckerSpec,
    EvalReport,
    EvalTask,
    HarnessProfile,
    ModelSpec,
    ModelTier,
    ProfileModelSummary,
    RunOutcome,
    TaskResult,
    ThresholdResult,
    ThresholdViolation,
)
from .report import render_markdown, to_json_dict
from .runner import AgentRunner, MissingRunError, RecordedRunner
from .scoring import score_outcome
from .taskset import TaskSet, load_runs, load_taskset
from .threshold import DEFAULT_ALLOWED_DROP, check_weak_tier

__all__ = [
    "DEFAULT_ALLOWED_DROP",
    "DEFAULT_PROFILES",
    "AgentBackendRunner",
    "AgentRunner",
    "CheckerKind",
    "CheckerSpec",
    "EvalReport",
    "EvalTask",
    "HarnessProfile",
    "MissingRunError",
    "ModelSpec",
    "ModelTier",
    "ProfileModelSummary",
    "RecordedRunner",
    "RunOutcome",
    "TaskResult",
    "TaskSet",
    "ThresholdResult",
    "ThresholdViolation",
    "check_weak_tier",
    "collect_main",
    "collect_runs",
    "evaluate",
    "load_agent_runner",
    "load_runs",
    "load_taskset",
    "render_markdown",
    "score_outcome",
    "to_json_dict",
    "write_runs",
]
