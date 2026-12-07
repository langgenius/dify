"""Markdown and JSON report rendering."""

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
from core.evaluation.minimal_harness_ab.report import render_markdown, to_json_dict
from core.evaluation.minimal_harness_ab.runner import RecordedRunner


def _report():
    tasks = [EvalTask(id="t1", prompt="p", checker=CheckerSpec(kind=CheckerKind.CONTAINS, value="OK"))]
    models = [ModelSpec(name="weak", tier=ModelTier.WEAK)]
    outcomes = [
        RunOutcome(task_id="t1", profile=HarnessProfile.STANDARD, model="weak", output="OK"),
        RunOutcome(task_id="t1", profile=HarnessProfile.MINIMAL, model="weak", output="no"),
    ]
    return evaluate(tasks=tasks, models=models, runner=RecordedRunner(outcomes))


def test_render_markdown_includes_guard_and_tables() -> None:
    text = render_markdown(_report())
    assert text.startswith("# Minimal Harness A/B Validation")
    assert "Weak-tier guard: **FAIL**" in text
    assert "## Summary" in text
    assert "## Per-task results" in text
    assert "## Threshold violations" in text


def test_to_json_dict_is_serializable() -> None:
    payload = to_json_dict(_report())
    assert payload["threshold"]["passed"] is False
    assert payload["summaries"][0]["model"] == "weak"
