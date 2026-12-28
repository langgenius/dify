"""Compact UTF-8 JSON with exact integers across HTTP, SSE and storage."""

import json
import math
from collections.abc import Callable
from typing import Any

import meteorjson


def _finite_number(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("JSON numbers must be finite")
    return value


def loads(payload: str | bytes) -> Any:
    # meteorjson silently converts integers outside its native range to floats.
    text = payload.decode("utf-8") if isinstance(payload, bytes) else payload
    try:
        return json.loads(text, parse_float=_finite_number, parse_constant=_finite_number)
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc


def dumps(value: object, *, default: Callable[[Any], Any] | None = None, option: int = 0) -> bytes:
    try:
        return meteorjson.dumps(value, default=default, option=option)
    except meteorjson.JSONEncodeError as exc:
        # The library exposes no separate exception type for integer overflow.
        if str(exc) != "Integer exceeds 64-bit range":
            raise
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=default).encode()
