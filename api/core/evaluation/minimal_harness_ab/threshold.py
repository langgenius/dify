"""Weak-tier regression guard for the minimal harness.

The paper's cautionary result is that the minimal harness can regress weaker
models. The validation module therefore fails when a weak-tier model's minimal
mean score drops more than ``allowed_drop`` below its standard mean score.
"""

from __future__ import annotations

from collections.abc import Sequence

from .models import HarnessProfile, ModelTier, ProfileModelSummary, ThresholdResult, ThresholdViolation

DEFAULT_ALLOWED_DROP = 0.05


def check_weak_tier(
    summaries: Sequence[ProfileModelSummary],
    *,
    allowed_drop: float = DEFAULT_ALLOWED_DROP,
) -> ThresholdResult:
    """Evaluate the weak-tier guard.

    Precondition: ``allowed_drop`` is non-negative.
    Postcondition: ``passed`` is true iff no weak-tier model with both profiles
    present had ``minimal.mean_score < standard.mean_score - allowed_drop``.
    Frontier models and models missing a profile are not judged here.
    """
    by_key = {(summary.model, summary.profile): summary for summary in summaries}
    weak_models = sorted({summary.model for summary in summaries if summary.tier is ModelTier.WEAK})
    violations: list[ThresholdViolation] = []
    for model in weak_models:
        standard = by_key.get((model, HarnessProfile.STANDARD))
        minimal = by_key.get((model, HarnessProfile.MINIMAL))
        if standard is None or minimal is None:
            continue
        if minimal.mean_score < standard.mean_score - allowed_drop:
            violations.append(
                ThresholdViolation(
                    model=model,
                    standard_score=standard.mean_score,
                    minimal_score=minimal.mean_score,
                    allowed_drop=allowed_drop,
                )
            )
    return ThresholdResult(allowed_drop=allowed_drop, passed=not violations, violations=violations)
