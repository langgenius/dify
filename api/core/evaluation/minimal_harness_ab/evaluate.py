"""Orchestrate scoring, aggregation, and the weak-tier guard."""

from __future__ import annotations

from collections.abc import Sequence

from .aggregation import summarize
from .models import EvalReport, EvalTask, HarnessProfile, ModelSpec, TaskResult
from .runner import AgentRunner
from .scoring import score_outcome
from .threshold import DEFAULT_ALLOWED_DROP, check_weak_tier


def evaluate(
    *,
    tasks: Sequence[EvalTask],
    models: Sequence[ModelSpec],
    runner: AgentRunner,
    allowed_drop: float = DEFAULT_ALLOWED_DROP,
) -> EvalReport:
    """Run every ``(task, profile, model)`` cell and build the report.

    Precondition: ``allowed_drop`` is non-negative; ``runner`` can serve every
    requested cell or raises ``MissingRunError``.
    Postcondition: ``results`` has exactly ``len(tasks) * len(models) * 2`` entries,
    one per profile in ``(standard, minimal)`` order, and ``summaries`` /
    ``threshold`` are derived from those results.
    """
    results: list[TaskResult] = []
    for task in tasks:
        for model in models:
            for profile in (HarnessProfile.STANDARD, HarnessProfile.MINIMAL):
                outcome = runner.run(task, profile=profile, model=model)
                results.append(
                    TaskResult(
                        task_id=task.id,
                        profile=profile,
                        model=model.name,
                        tier=model.tier,
                        score=score_outcome(task, outcome),
                        outcome=outcome,
                    )
                )
    summaries = summarize(results)
    threshold = check_weak_tier(summaries, allowed_drop=allowed_drop)
    return EvalReport(
        tasks=list(tasks),
        models=list(models),
        results=results,
        summaries=summaries,
        threshold=threshold,
    )
