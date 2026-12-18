"""Carry the original caller's request headers across the inner core-tools boundary.

MCP tools may declare headers such as ``{{request.headers.X-Api-Key}}``.  When a tool runs
through the API-owned core tool runtime there is no request context for the original caller, so
dify-agent echoes the caller's headers on the inner ``/inner/api/agent/tools/invoke`` call and
the API resolves the placeholders from them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

INNER_REQUEST_HEADERS_HEADER = "X-Dify-Request-Headers"

# Never forwarded to a third-party MCP server: session credentials and the inner transport key.
_DENIED_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-inner-api-key",
    }
)

_MAX_HEADERS = 64
_MAX_NAME_LENGTH = 128
_MAX_VALUE_LENGTH = 8192


def encode_request_headers(headers: Mapping[str, str] | None) -> str | None:
    """Serialize caller headers for the inner tool call, or None when there is nothing to send."""
    normalized = _normalize(headers)
    if not normalized:
        return None
    return json.dumps(normalized, separators=(",", ":"), sort_keys=True)


def decode_request_headers(raw: str | None) -> dict[str, str] | None:
    """Parse headers echoed on an inner tool call. A malformed payload is ignored, not raised."""
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    return _normalize(payload) or None


def _normalize(headers: Mapping[str, object] | None) -> dict[str, str]:
    if not headers:
        return {}
    normalized: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        key = name.strip().lower()
        if not key or key in _DENIED_HEADERS:
            continue
        if len(key) > _MAX_NAME_LENGTH or len(value) > _MAX_VALUE_LENGTH:
            continue
        normalized[key] = value
        if len(normalized) >= _MAX_HEADERS:
            break
    return normalized


__all__ = ["INNER_REQUEST_HEADERS_HEADER", "decode_request_headers", "encode_request_headers"]
