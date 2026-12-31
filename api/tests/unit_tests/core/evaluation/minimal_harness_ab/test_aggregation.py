"""Per ``(profile, model)`` aggregation for the A/B validation report."""

from core.evaluation.minimal_harness_ab.aggregation import summarize
from core.evaluation.minimal_harness_ab.models import (
    HarnessProfile,
    ModelTier,
    RunOutcome,
    TaskResult,
)


def _result(
    profile: HarnessProfile,
    model: str,
    tier: ModelTier,
    score: float,
    *,
    turns: int = 1,
    tokens_in: int = 100,
    tokens_out: int = 10,
    peak: int = 50,
    window: int | None = 1000,
    cost: float = 0.1,
) -> TaskResult:
    outcome = RunOutcome(
        task_id="t",
        profile=profile,
        model=model,
        turns=turns,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        context_peak_tokens=peak,
        context_window_tokens=window,
        cost_usd=cost,
    )
    return TaskResult(task_id="t", profile=profile, model=model, tier=tier, score=score, outcome=outcome)


def test_summarize_groups_by_profile_and_model() -> None:
    results = [
        _result(HarnessProfile.STANDARD, "m1", ModelTier.FRONTIER, 1.0),
        _result(HarnessProfile.STANDARD, "m1", ModelTier.FRONTIER, 0.0),
        _result(HarnessProfile.MINIMAL, "m1", ModelTier.FRONTIER, 0.5),
    ]
    summaries = summarize(results)
    assert [summary.profile for summary in summaries] == [HarnessProfile.MINIMAL, HarnessProfile.STANDARD]
    standard = next(summary for summary in summaries if summary.profile is HarnessProfile.STANDARD)
    assert standard.task_count == 2
    assert standard.mean_score == 0.5
    assert standard.total_tokens == 2 * 110
    assert standard.mean_context_peak_fraction == 0.05


def test_summarize_reports_unknown_context_peak_as_none() -> None:
    results = [_result(HarnessProfile.MINIMAL, "m1", ModelTier.WEAK, 1.0, window=None)]
    summaries = summarize(results)
    assert summaries[0].mean_context_peak_fraction is None
