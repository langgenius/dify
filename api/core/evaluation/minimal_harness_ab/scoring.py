"""Deterministic scoring of one recorded run against its task checker.

Scoring is intentionally judge-free so the offline report is reproducible with
no external model calls. A run that recorded an error always scores ``0.0``;
otherwise the task's checker decides pass (``1.0``) or fail (``0.0``).
"""

from __future__ import annotations

import re

from .models import CheckerKind, EvalTask, RunOutcome


def score_outcome(task: EvalTask, outcome: RunOutcome) -> float:
    """Return ``1.0`` for a satisfied checker and ``0.0`` otherwise.

    Precondition: ``outcome`` belongs to ``task`` (same ``task_id``) and describes
    one ``(profile, model)`` cell.
    Postcondition: the result is always in ``{0.0, 1.0}``; a recorded run error or
    a checker without an expected ``value`` scores ``0.0``.
    """
    if outcome.error:
        return 0.0
    checker = task.checker
    if checker.kind is CheckerKind.NONE:
        return 1.0 if outcome.output.strip() else 0.0
    if checker.value is None:
        return 0.0
    if checker.kind is CheckerKind.EXACT:
        return 1.0 if outcome.output.strip() == checker.value.strip() else 0.0
    if checker.kind is CheckerKind.CONTAINS:
        return 1.0 if checker.value in outcome.output else 0.0
    if checker.kind is CheckerKind.REGEX:
        # Patterns are authored in the trusted offline taskset, never user input;
        # catastrophic backtracking is therefore a review concern, not an attack.
        return 1.0 if re.search(checker.value, outcome.output) is not None else 0.0
    return 0.0
