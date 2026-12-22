"""Bound the content stored and returned by the Agent Call log projection."""

import json
import math
import re
from collections.abc import Iterable
from os.path import commonprefix

from pydantic import JsonValue

_MAX_TEXT = 16_384
_MAX_DEPTH = 12
_MAX_MEMBERS = 128
_REDACTED = "[redacted]"
_MASKED_CREDENTIAL_TAIL = re.compile(r"(\[redacted\])[A-Za-z0-9._~+/%=-]+")
_SECRET_NAMES = frozenset(
    {
        "access_key_id",
        "access_token",
        "auth_header",
        "agent_call_authority",
        "api_key",
        "auth_token",
        "authorization",
        "bearer",
        "bearer_token",
        "capability",
        "client_secret",
        "connection_credentials",
        "cookie",
        "credential",
        "credentials",
        "dispatch_token",
        "inner_api_key",
        "password",
        "private_key",
        "raw",
        "refresh_token",
        "secret",
        "secret_key",
        "secret_access_key",
        "set_cookie",
        "signature",
        "signed_url",
        "storage_key",
        "ticket",
        "token",
        "x_api_key",
        "x_inner_api_key",
    }
)
_SECRET_ALIASES = frozenset(name.replace("_", "") for name in _SECRET_NAMES)
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)[ \t]+[A-Za-z0-9._~+/%=-]+")
_URL_USERINFO = re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@")
_KEY_VALUE = re.compile(
    r"""(?i)(\b(?:access[_-]?token|refresh[_-]?token|auth[_-]?token|dispatch[_-]?token|token|"""
    r"""x[_-]?api[_-]?key|x[_-]?inner[_-]?api[_-]?key|api[_-]?key|secret[_-]?key|secret[_-]?access[_-]?key|"""
    r"""client[_-]?secret|private[_-]?key|secret|password|cookie|authorization|credentials?|"""
    r"""capability|signature|ticket)"""
    r"""["']?\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s&#,;{}<>]+)"""
)
_REASON = re.compile(r"[a-z][a-z0-9_:-]{0,95}\Z")


def _name(key: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).replace("-", "_").casefold()


def _safe_text(value: str, depth: int) -> str:
    bounded = value[:_MAX_TEXT]
    if len(value) <= _MAX_TEXT and bounded.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(bounded)
        except (ValueError, RecursionError):
            pass
        else:
            if isinstance(parsed, (dict, list)):
                return json.dumps(sanitize_log_payload(parsed, depth=depth + 1), ensure_ascii=False)
    return _redact_text(bounded) + ("[truncated]" if len(value) > _MAX_TEXT else "")


def _redact_text(bounded: str) -> str:
    """Apply the same credential patterns to a complete reply and streaming text."""
    result = _URL_USERINFO.sub(r"\1\2:[redacted]@", bounded)
    result = _BEARER.sub(r"\1 [redacted]", result)
    result = _KEY_VALUE.sub(r"\1[redacted]", result)
    return result


def sanitize_log_payload(value: JsonValue, *, depth: int = 0) -> JsonValue:
    """Create a bounded log value without mutating the private execution payload."""
    if depth > _MAX_DEPTH:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            _safe_text(key, depth): _REDACTED
            if _name(key).replace("_", "") in _SECRET_ALIASES
            else sanitize_log_payload(item, depth=depth + 1)
            for key, item in list(value.items())[:_MAX_MEMBERS]
        }
    if isinstance(value, list):
        return [sanitize_log_payload(item, depth=depth + 1) for item in value[:_MAX_MEMBERS]]
    if isinstance(value, str):
        return _safe_text(value, depth)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# The longest supported credential name is shorter than 32 characters. Keep
# bounded, already-public context across native event pages, never secret bytes.
_TAIL_LIMIT = 96
_NATIVE_TAIL = "_native_log_tail"
_NATIVE_LIMIT = "_native_log_remaining"


def native_log_progress(previous: JsonValue, fragment: str) -> dict[str, JsonValue]:
    """Project a delta against the last safe text of this Call, even across empty redacted pages.

    The previous projection is read under the Call lock. Its private cursor
    never enters a public event. Rendering the unconsumed suffix preserves
    the exact same text as redacting a complete reply once.
    """
    remaining = _MAX_TEXT + 1
    tail = ""
    if isinstance(previous, dict):
        if isinstance(prefix := previous.get(_NATIVE_TAIL), str):
            tail = prefix[-_TAIL_LIMIT:]
        left = previous.get(_NATIVE_LIMIT)
        if isinstance(left, int):
            remaining = max(0, min(_MAX_TEXT + 1, left))
    if remaining == 0:
        return {"text": "", _NATIVE_TAIL: "", _NATIVE_LIMIT: 0}
    part = _safe_text(fragment[: remaining - 1], 0)
    safe = _redact_text(tail + part) if tail else part
    safe = _MASKED_CREDENTIAL_TAIL.sub(r"\1", safe)
    # Never emit the overlap twice. Redactors that replace an existing
    # prefix (e.g. incomplete userinfo) cannot safely publish a new suffix.
    text = safe.removeprefix(tail) if safe.startswith(tail) else _REDACTED
    if len(fragment) >= remaining:
        text += "[truncated]"
    return {
        "text": text,
        _NATIVE_TAIL: re.sub(r"\s+", " ", safe)[-_TAIL_LIMIT:],
        _NATIVE_LIMIT: max(0, remaining - len(fragment)),
    }


def native_log_text(payload: JsonValue) -> str | None:
    """Only the delta, never the internal lookbehind, is public on the wire."""
    if isinstance(payload, dict) and _NATIVE_TAIL in payload and isinstance(text := payload.get("text"), str):
        return text
    return None


def replay_native_log_progress(
    progress: Iterable[tuple[int, JsonValue]], wanted: set[int]
) -> tuple[dict[int, str], JsonValue]:
    """Rebuild a legacy page and its last public cursor without disclosing private payloads.

    The input starts at the first native delta of one admitted Call. A missing
    projection or an exhausted display budget must not expose an unverified suffix.
    """
    projected = dict.fromkeys(wanted, "")
    state: JsonValue = None
    for sequence, payload in progress:
        if not isinstance(payload, dict) or not isinstance(text := payload.get("text"), str):
            return projected, {"text": "", _NATIVE_TAIL: "", _NATIVE_LIMIT: 0}
        state = native_log_progress(state, text)
        if sequence in wanted:
            projected[sequence] = native_log_text(state) or ""
        if state[_NATIVE_LIMIT] == 0:
            return projected, state
    return projected, state


def partial_log_output(progress: Iterable[tuple[int, JsonValue]]) -> tuple[JsonValue, frozenset[int]]:
    """Recheck joined, already-filtered text and protect contributing fragments on every message page."""
    chunks: dict[int, str] = {}
    # Read one extra character so the standard redactor can flag truncation.
    remaining = _MAX_TEXT + 1
    for sequence, payload in progress:
        if isinstance(payload, dict) and isinstance(text := payload.get("text"), str) and text:
            chunks[sequence] = text[:remaining]
            remaining -= len(text)
            if remaining <= 0:
                return _redact_partial(chunks)
    return _redact_partial(chunks) if chunks else (None, frozenset())


def _redact_partial(chunks: dict[int, str]) -> tuple[JsonValue, frozenset[int]]:
    """Mask credentials split before or after a redacted prefix without returning the suffix on its own."""
    joined = "".join(chunks.values())
    protected = _MASKED_CREDENTIAL_TAIL.sub(r"\1", _safe_text(joined, 0))
    hidden: set[int] = set()
    if _REDACTED in protected and protected != joined:
        # Preserve intact messages around a secret even when the reader requests only a later page.
        left = len(commonprefix([joined, protected]))
        right = len(joined) - len(commonprefix([joined[::-1], protected[::-1]]))
        offset = 0
        for sequence, text in chunks.items():
            end = offset + len(text)
            if end > left and offset < right:
                hidden.add(sequence)
            offset = end
    return {"text": protected}, frozenset(hidden)


# Conversation.name is varchar(255). Log readers can recover a longer line
# from the initial Call's redacted log input without changing the schema.
CALL_CONVERSATION_NAME_LIMIT = 255


def call_task_title(value: JsonValue) -> str:
    """Return only a redacted task line, never arbitrary structured inputs or a caller's identity."""
    if isinstance(value, dict):
        value = value.get("task")
    if not isinstance(value, str):
        return ""
    text = value.replace("\x00", "").strip()
    if not text:
        return ""
    if text.startswith(("{", "[")):
        # A serialized task object must not surface sibling fields in a title.
        if len(text) > _MAX_TEXT:
            return ""
        try:
            payload = json.loads(text)
        except (ValueError, RecursionError):
            pass
        else:
            if not isinstance(payload, dict) or not isinstance(payload.get("task"), str):
                return ""
            text = payload["task"].replace("\x00", "").strip()
    safe = _safe_text(text, 0).strip()
    return safe.splitlines()[0].rstrip().encode("utf-8", errors="replace").decode("utf-8") if safe else ""


def temporary_task_name(value: str) -> str | None:
    """Protect a Parent-supplied display label and omit blank names from stored Call history."""
    name = value.replace("\x00", "").strip()
    # A partial JSON value or URL may lose the delimiters required for redaction.
    if len(name) > _MAX_TEXT and (name.startswith(("{", "[")) or "://" in name[:64]):
        return _REDACTED
    label = _safe_text(name, 0)[:64].rstrip()
    # JSON escape sequences may decode to unpaired surrogates.
    return label.encode("utf-8", errors="replace").decode("utf-8") or None


def log_reason(value: str | None) -> str | None:
    """Expose an internal reason code without interpreting provider text as status."""
    if value is None:
        return None
    return value if _REASON.fullmatch(value) else "execution_reason_unavailable"
