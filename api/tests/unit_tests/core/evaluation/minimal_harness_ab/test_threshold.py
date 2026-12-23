"""Weak-tier regression guard for the minimal harness."""

from core.evaluation.minimal_harness_ab.models import (
    HarnessProfile,
    ModelTier,
    ProfileModelSummary,
)
from core.evaluation.minimal_harness_ab.threshold import check_weak_tier


def _summary(profile: HarnessProfile, model: str, tier: ModelTier, score: float) -> ProfileModelSummary:
    return ProfileModelSummary(
        profile=profile,
        model=model,
        tier=tier,
        task_count=3,
        mean_score=score,
        mean_turns=1.0,
        total_tokens=100,
        total_cost_usd=0.0,
        mean_context_peak_fraction=None,
    )


def test_guard_passes_within_allowed_drop() -> None:
    summaries = [
        _summary(HarnessProfile.STANDARD, "weak", ModelTier.WEAK, 0.8),
        _summary(HarnessProfile.MINIMAL, "weak", ModelTier.WEAK, 0.78),
    ]
    result = check_weak_tier(summaries, allowed_drop=0.05)
    assert result.passed
    assert result.violations == []


def test_guard_fails_beyond_allowed_drop() -> None:
    summaries = [
        _summary(HarnessProfile.STANDARD, "weak", ModelTier.WEAK, 0.8),
        _summary(HarnessProfile.MINIMAL, "weak", ModelTier.WEAK, 0.5),
    ]
    result = check_weak_tier(summaries, allowed_drop=0.05)
    assert not result.passed
    assert result.violations[0].model == "weak"
    assert result.violations[0].standard_score == 0.8


def test_guard_ignores_frontier_models() -> None:
    summaries = [
        _summary(HarnessProfile.STANDARD, "frontier", ModelTier.FRONTIER, 1.0),
        _summary(HarnessProfile.MINIMAL, "frontier", ModelTier.FRONTIER, 0.0),
    ]
    result = check_weak_tier(summaries, allowed_drop=0.05)
    assert result.passed
