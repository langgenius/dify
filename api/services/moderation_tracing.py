"""OpenTelemetry span contracts and diagnostic helpers for moderation checks.

This module stays free of framework, configuration, and persistence imports so
application services and adapters can share one consistent span schema without
weakening import-boundary contracts. Span attributes never include credentials
or raw third-party gateway error payloads. Flagged segment text is gated by
``should_include_moderation_content()`` (default True for Cloud/Community,
aligned with ``ENTERPRISE_INCLUDE_CONTENT`` when OTel initializes).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from opentelemetry import trace
from opentelemetry.trace import Span, Tracer

TRACER_NAME = "dify.moderation"
MAX_FLAGGED_INDICES = 32
MAX_FLAGGED_SEGMENTS = 16
MAX_FLAGGED_TEXT_CHARS = 2000
FLAGGED_SCORE_THRESHOLD = 0.01
FLAGGED_TOP_SCORES_FALLBACK = 3

type SpanAttributeValue = str | int | float | bool | Sequence[str] | Sequence[int]

_include_content = True


def configure_moderation_tracing(*, include_content: bool) -> None:
    """Set whether flagged segment text may be written to moderation spans.

    Postconditions:
    - Subsequent calls to ``should_include_moderation_content()`` return ``include_content``.
    """
    global _include_content
    _include_content = include_content


def should_include_moderation_content() -> bool:
    """Return whether flagged segment text should be included on moderation spans."""
    return _include_content


class ModerationSpanName(StrEnum):
    """Stable span names emitted across moderation entry points."""

    LLM_CHECK = "moderation.llm.check"
    HOSTED_CHECK = "moderation.hosted.check"
    HOSTED_BATCH = "moderation.hosted.batch"
    EVALUATE = "moderation.evaluate"


class ModerationSpanScope(StrEnum):
    """Ownership scope of an LLM moderation guard."""

    PLATFORM = "platform"
    EXPLICIT = "explicit"


class ModerationCheckMode(StrEnum):
    """Execution mode for an LLM moderation guard check."""

    NON_STREAM = "non_stream"
    STREAM = "stream"


class ModerationOutcome(StrEnum):
    """Terminal classification recorded on moderation spans."""

    APPROVED = "approved"
    REJECTED = "rejected"
    FLAGGED = "flagged"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    EMPTY = "empty"
    CACHE_ONLY_APPROVED = "cache_only_approved"
    ERROR = "error"


class ModerationRejectionSource(StrEnum):
    """Whether a hosted moderation rejection came from cache or a live classification."""

    CACHE = "cache"
    LIVE = "live"


class ModerationSpanAttributes:
    """Attribute names for moderation spans, aligned with Dify OTel conventions."""

    TENANT_ID = "dify.tenant_id"
    APP_ID = "dify.app_id"
    SCOPE = "dify.moderation.scope"
    PHASE = "dify.moderation.phase"
    MODE = "dify.moderation.mode"
    SOURCE = "dify.moderation.source"
    RULE_TYPE = "dify.moderation.rule_type"
    MODEL = "dify.moderation.model"
    OUTCOME = "dify.moderation.outcome"
    ACTION = "dify.moderation.action"
    FLAGGED = "dify.moderation.flagged"
    FLAGGED_COUNT = "dify.moderation.flagged_count"
    FLAGGED_CATEGORIES = "dify.moderation.flagged_categories"
    FLAGGED_SEGMENTS = "dify.moderation.flagged_segments"
    FLAGGED_SEGMENT_INDICES = "dify.moderation.flagged_segment_indices"
    FLAGGED_MESSAGE_INDICES = "dify.moderation.flagged_message_indices"
    FLAGGED_MESSAGE_ROLES = "dify.moderation.flagged_message_roles"
    REJECTION_SOURCE = "dify.moderation.rejection_source"
    MESSAGE_COUNT = "dify.moderation.message_count"
    SEGMENT_COUNT = "dify.moderation.segment_count"
    UNIQUE_SEGMENT_COUNT = "dify.moderation.unique_segment_count"
    CACHE_ENABLED = "dify.moderation.cache_enabled"
    CACHE_ONLY = "dify.moderation.cache_only"
    CACHE_HIT_COUNT = "dify.moderation.cache_hit_count"
    CACHE_MISS_COUNT = "dify.moderation.cache_miss_count"
    BATCH_COUNT = "dify.moderation.batch_count"
    BATCH_ITEM_COUNT = "dify.moderation.batch_item_count"
    BATCH_TEXT_BYTES = "dify.moderation.batch_text_bytes"
    IN_BATCH_WORKER = "dify.moderation.in_batch_worker"
    RPM_WAIT_COUNT = "dify.moderation.rpm_wait_count"
    RPM_WAIT_MS = "dify.moderation.rpm_wait_ms"
    HTTP_STATUS_CODE = "dify.moderation.http_status_code"
    ERROR_CODE = "dify.moderation.error_code"
    ERROR_TYPE = "dify.moderation.error_type"
    UNAVAILABLE_REASON = "dify.moderation.unavailable_reason"


@dataclass(frozen=True, slots=True)
class ModerationClassificationDetail:
    """Normalized classifier categories and relevant scores for one flagged segment."""

    categories: tuple[str, ...] = ()
    category_scores: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True, slots=True)
class FlaggedSegmentDiagnostic:
    """Diagnostic record linking one flagged segment to its position and moderation details."""

    text: str
    source: str
    segment_index: int | None = None
    batch_index: int | None = None
    message_index: int | None = None
    message_role: str | None = None
    categories: tuple[str, ...] = ()
    category_scores: tuple[tuple[str, float], ...] = ()
    action: str | None = None
    preset_response: str | None = None


def extract_classification_detail(
    categories: Mapping[str, object] | None,
    category_scores: Mapping[str, object] | None,
) -> ModerationClassificationDetail:
    """Extract sorted true category names and relevant rounded scores from a provider payload.

    Preconditions:
    - ``categories`` and ``category_scores`` may be ``None`` or contain arbitrary JSON values.

    Postconditions:
    - Ignores non-boolean category flags and non-finite or boolean score values without raising.
    - Retains scores for all flagged categories plus scores ``>= FLAGGED_SCORE_THRESHOLD``
      (or top ``FLAGGED_TOP_SCORES_FALLBACK`` scores when none meet the threshold), ordered descending.
    """
    flagged_cats = tuple(sorted({name for name, active in (categories or {}).items() if active is True}))
    flagged_set = set(flagged_cats)
    numeric_scores: list[tuple[str, float]] = [
        (name, round(float(raw), 4))
        for name, raw in (category_scores or {}).items()
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw))
    ]
    numeric_scores.sort(key=lambda item: (-item[1], item[0]))
    selected_scores = [
        (name, score) for name, score in numeric_scores if name in flagged_set or score >= FLAGGED_SCORE_THRESHOLD
    ]
    if not selected_scores and numeric_scores:
        selected_scores = numeric_scores[:FLAGGED_TOP_SCORES_FALLBACK]
    return ModerationClassificationDetail(categories=flagged_cats, category_scores=tuple(selected_scores))


def serialize_flagged_segments(segments: Sequence[FlaggedSegmentDiagnostic]) -> str | None:
    """Serialize bounded flagged segment diagnostics as compact JSON for span attributes.

    Postconditions:
    - Returns ``None`` when ``segments`` is empty.
    - Caps entries at ``MAX_FLAGGED_SEGMENTS`` and truncates text at ``MAX_FLAGGED_TEXT_CHARS``.
    - Omits ``text`` when ``should_include_moderation_content()`` is ``False``.
    """
    if not segments:
        return None
    include_text = should_include_moderation_content()
    payload: list[dict[str, object]] = []
    for item in segments[:MAX_FLAGGED_SEGMENTS]:
        entry: dict[str, object] = {}
        if item.segment_index is not None:
            entry["segment_index"] = item.segment_index
        if item.batch_index is not None:
            entry["batch_index"] = item.batch_index
        if item.message_index is not None:
            entry["message_index"] = item.message_index
        if item.message_role is not None:
            entry["message_role"] = item.message_role
        entry["source"] = item.source
        if item.action is not None:
            entry["action"] = item.action
        if item.preset_response:
            entry["preset_response"] = item.preset_response
        entry["text_length"] = len(item.text)
        if include_text:
            if len(item.text) > MAX_FLAGGED_TEXT_CHARS:
                entry["text"] = item.text[:MAX_FLAGGED_TEXT_CHARS]
                entry["truncated"] = True
            else:
                entry["text"] = item.text
        if item.categories:
            entry["categories"] = list(item.categories)
        if item.category_scores:
            entry["category_scores"] = dict(item.category_scores)
        payload.append(entry)
    return json.dumps(payload, ensure_ascii=False)


def get_moderation_tracer() -> Tracer:
    """Return the OpenTelemetry tracer for moderation spans.

    Postconditions:
    - Returns a no-op tracer when OpenTelemetry is not configured.
    - Never performs I/O or mutates global tracer state.
    """
    return trace.get_tracer(TRACER_NAME)


def set_span_attributes(span: Span, attributes: Mapping[str, SpanAttributeValue | None]) -> None:
    """Set non-null attributes on a recording span without allocating when tracing is disabled.

    Preconditions:
    - ``attributes`` contains only safe diagnostic metadata (no credentials or raw third-party errors).

    Postconditions:
    - Non-recording spans are left untouched.
    - Entries whose value is ``None`` are omitted.
    """
    if not span.is_recording():
        return
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)
