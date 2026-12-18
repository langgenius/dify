"""Build the Dify Agent context-compaction capabilities for the effective model window.

``TieredCompaction`` owns the target-budget check and invokes child compactors
without evaluating their individual triggers. Each child constructor requires
at least one configured trigger (``max_messages``, ``max_tokens``, or
``max_fraction``) and validates the selected trigger. Dify uses the otherwise
unused ``max_tokens=1`` values below solely to satisfy that validation; they are
not one-token Dify policy thresholds.

``build_compaction_fallback`` backs the minimal harness ``compaction="off"``
profile. Automatic compaction is skipped entirely and a warn + hard-truncate
fallback is returned instead: ``WarnNearLimits`` warns the model as the run
approaches the window, and ``SlidingWindowCompaction`` discards the oldest
messages (emitting an observable receipt) once the run overflows the window.
Truncation is never silent.

``build_context_usage_capability`` adds the observability-only
``ReportContextUsage`` capability, which emits a ``ContextUsageMeasuredEvent``
before every model request so per-turn context occupancy can be reconciled with
provider usage.
"""

from __future__ import annotations

import logging

from dify_agent.runtime.context import Deps
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.settings import ModelSettings
from pydantic_ai_harness.compaction import (
    ClearToolResults,
    ReportContextUsage,
    SlidingWindowCompaction,
    SummarizingCompaction,
    TieredCompaction,
    WarnNearLimits,
)

logger = logging.getLogger(__name__)


def build_compaction_capability(
    *,
    context_window_tokens: int | None,
    model_settings: ModelSettings | None,
) -> TieredCompaction[Deps] | None:
    """Build standard automatic compaction for the effective model window, or disable it when unknown."""
    if context_window_tokens is None:
        return None

    input_budget = context_window_tokens * 4 // 5
    max_tokens = model_settings.get("max_tokens") if model_settings is not None else None
    if max_tokens is not None and max_tokens > 0:
        input_budget = min(input_budget, context_window_tokens - max_tokens)
    if input_budget <= 0:
        raise ValueError("Model max_tokens must leave a positive input context budget.")

    return TieredCompaction(
        tiers=[
            ClearToolResults(max_tokens=1, keep_pairs=3, clear_tool_inputs=False),
            SummarizingCompaction(
                max_tokens=1,
                keep_messages=20,
                preserve_first_user_message=True,
                incremental=True,
            ),
        ],
        target_tokens=input_budget,
    )


def build_compaction_fallback(*, context_window_tokens: int | None) -> list[AbstractCapability[Deps]]:
    """Build the warn + hard-truncate fallback for ``compaction="off"``, or nothing when the window is unknown.

    Warns at 90% of the window so the model can wind down, then hard-truncates
    (dropping the oldest messages, keeping a recent tail) once the run overflows
    the window. ``receipts=True`` makes truncation observable; it is never silent.
    """
    if context_window_tokens is None:
        # Without a window we cannot warn or truncate, so the fallback is disabled.
        # Log it: a minimal run that silently loses overflow protection is a real
        # configuration problem, not a no-op.
        logger.warning(
            "compaction='off' fallback disabled because context_window_tokens is unknown; "
            "no warning or truncation will be applied"
        )
        return []

    return [
        WarnNearLimits(max_context_tokens=context_window_tokens, warning_threshold=0.9),
        SlidingWindowCompaction(
            max_tokens=context_window_tokens,
            keep_messages=20,
            receipts=True,
            preserve_first_user_message=True,
        ),
    ]


def build_context_usage_capability(*, context_window_tokens: int | None) -> ReportContextUsage[Deps]:
    """Build the per-turn context-usage measurement capability for the effective model window.

    Emits one ``ContextUsageMeasuredEvent`` before every model request so the
    usage-dashboard can reconcile per-turn context occupancy against provider
    usage. The measured ``used_tokens`` is a pre-request estimate of the message
    token count (harness tokenizer) divided by ``window_tokens``; it reconciles
    with the provider's reported ``prompt_tokens`` up to tokenizer error, since
    the estimate runs before the request while the provider counts the exact
    serialized prompt. When ``context_window_tokens`` is ``None`` the harness
    resolves the window from the model and otherwise falls back to its default,
    marking the event ``resolved=False``.

    Register this AFTER the compaction capability so the measurement reflects the
    post-compaction history the model actually receives.

    Minimal-profile runs use ``ReceiptCapability`` instead, which performs the same
    estimate once and emits this same event alongside its status line, so the
    runner does not register this capability twice. It remains available for
    callers that want measurement without a receipt.
    """
    return ReportContextUsage(context_window=context_window_tokens)


__all__ = ["build_compaction_capability", "build_compaction_fallback", "build_context_usage_capability"]
