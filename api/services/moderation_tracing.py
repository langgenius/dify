"""Minimal OpenTelemetry helpers for moderation spans.

Keeps framework, config, and persistence imports out of moderation services.
Flagged segment text follows ``configure_moderation_tracing(include_content=...)``
(default True for Cloud/Community, aligned with ``ENTERPRISE_INCLUDE_CONTENT``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence

from opentelemetry import trace
from opentelemetry.trace import Tracer

TRACER_NAME = "dify.moderation"
MAX_FLAGGED_SEGMENTS = 16
MAX_FLAGGED_TEXT_CHARS = 2000

_include_content = True


def configure_moderation_tracing(*, include_content: bool) -> None:
    """Configure whether flagged segment text is included on moderation spans."""
    global _include_content
    _include_content = include_content


def get_moderation_tracer() -> Tracer:
    """Return the OpenTelemetry tracer for moderation spans (no-op when OTel is off)."""
    return trace.get_tracer(TRACER_NAME)


def extract_flagged_scores(
    categories: Mapping[str, object] | None,
    category_scores: Mapping[str, object] | None,
) -> tuple[list[str], dict[str, float]]:
    """Return sorted true category names and relevant rounded scores from a moderation result."""
    flagged = sorted({name for name, active in (categories or {}).items() if active is True})
    flagged_set = set(flagged)
    numeric = sorted(
        (
            (name, round(float(raw), 4))
            for name, raw in (category_scores or {}).items()
            if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw))
        ),
        key=lambda item: (-item[1], item[0]),
    )
    selected = [(name, score) for name, score in numeric if name in flagged_set or score >= 0.01]
    return flagged, dict(selected or numeric[:3])


def serialize_flagged_segments(entries: Sequence[Mapping[str, object]]) -> str | None:
    """Serialize bounded flagged segment metadata (and gated text) as JSON for a span attribute."""
    if not entries:
        return None
    payload: list[dict[str, object]] = []
    for raw in entries[:MAX_FLAGGED_SEGMENTS]:
        entry = {key: value for key, value in raw.items() if key != "text" and value is not None}
        text = raw.get("text")
        if isinstance(text, str):
            entry["text_length"] = len(text)
            if _include_content:
                if len(text) > MAX_FLAGGED_TEXT_CHARS:
                    entry["text"] = text[:MAX_FLAGGED_TEXT_CHARS]
                    entry["truncated"] = True
                else:
                    entry["text"] = text
        payload.append(entry)
    return json.dumps(payload, ensure_ascii=False)
