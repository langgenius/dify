"""Aggregate scored task results into per ``(profile, model)`` summaries."""

from __future__ import annotations

from collections.abc import Sequence

from .models import HarnessProfile, ProfileModelSummary, TaskResult


def summarize(results: Sequence[TaskResult]) -> list[ProfileModelSummary]:
    """Group results by ``(profile, model)`` and compute the report statistics.

    Precondition: every result carries a non-empty group (one or more tasks).
    Postcondition: exactly one summary exists per distinct ``(profile, model)``
    pair, ordered by profile then model name. ``mean_context_peak_fraction`` is
    ``None`` when no run in the group reported a context window.
    """
    groups: dict[tuple[HarnessProfile, str], list[TaskResult]] = {}
    for result in results:
        groups.setdefault((result.profile, result.model), []).append(result)

    summaries: list[ProfileModelSummary] = []
    for profile, model in sorted(groups, key=lambda key: (key[0].value, key[1])):
        group = groups[(profile, model)]
        count = len(group)
        total_tokens = sum(result.outcome.tokens_in + result.outcome.tokens_out for result in group)
        total_cost = sum(result.outcome.cost_usd or 0.0 for result in group)
        fractions = [
            result.outcome.context_peak_tokens / result.outcome.context_window_tokens
            for result in group
            if result.outcome.context_window_tokens
        ]
        summaries.append(
            ProfileModelSummary(
                profile=profile,
                model=model,
                tier=group[0].tier,
                task_count=count,
                mean_score=sum(result.score for result in group) / count,
                mean_turns=sum(result.outcome.turns for result in group) / count,
                total_tokens=total_tokens,
                total_cost_usd=total_cost,
                mean_context_peak_fraction=(sum(fractions) / len(fractions)) if fractions else None,
            )
        )
    return summaries
