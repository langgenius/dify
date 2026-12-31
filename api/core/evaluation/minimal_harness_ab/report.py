"""Render an ``EvalReport`` to Markdown and JSON for offline review."""

from __future__ import annotations

from typing import Any

from .models import EvalReport


def render_markdown(report: EvalReport) -> str:
    """Return the Markdown comparison report.

    Postcondition: the output starts with a level-1 title, states the weak-tier
    guard result, and includes summary and per-task tables. A failing guard also
    renders a violations table.
    """
    lines: list[str] = ["# Minimal Harness A/B Validation", ""]
    status = "PASS" if report.threshold.passed else "FAIL"
    lines.append(f"Weak-tier guard: **{status}** (allowed drop = {report.threshold.allowed_drop:.3f})")

    if report.threshold.violations:
        lines.extend(
            [
                "",
                "## Threshold violations",
                "",
                "| Model | Standard | Minimal | Allowed drop |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for violation in report.threshold.violations:
            lines.append(
                f"| {violation.model} | {violation.standard_score:.3f} | "
                f"{violation.minimal_score:.3f} | {violation.allowed_drop:.3f} |"
            )

    lines.extend(
        [
            "",
            "## Summary",
            "",
            "| Model | Tier | Profile | Tasks | Mean score | Mean turns | Tokens | Cost (USD) | Context peak |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for summary in report.summaries:
        peak = (
            "n/a" if summary.mean_context_peak_fraction is None else f"{summary.mean_context_peak_fraction * 100:.1f}%"
        )
        cost = f"{summary.total_cost_usd:.4f}"
        lines.append(
            f"| {summary.model} | {summary.tier.value} | {summary.profile.value} | "
            f"{summary.task_count} | {summary.mean_score:.3f} | {summary.mean_turns:.2f} | "
            f"{summary.total_tokens} | {cost} | {peak} |"
        )

    lines.extend(
        [
            "",
            "## Per-task results",
            "",
            "| Task | Model | Profile | Score | Turns |",
            "| --- | --- | --- | ---: | ---: |",
        ]
    )
    for result in report.results:
        lines.append(
            f"| {result.task_id} | {result.model} | {result.profile.value} | "
            f"{result.score:.3f} | {result.outcome.turns} |"
        )
    lines.append("")
    return "\n".join(lines)


def to_json_dict(report: EvalReport) -> dict[str, Any]:
    """Return a JSON-serializable projection of ``report``."""
    return report.model_dump(mode="json")
