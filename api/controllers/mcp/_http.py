"""Plain JSON requests and responses for the MCP and OAuth routes, with a capped request body.

Request bodies are capped at ``MAX_BODY`` while they are read: a declared ``Content-Length`` over
the cap is refused outright and at most one byte more than the cap is ever taken from the stream.
"""

from __future__ import annotations

import json
from typing import Any

from flask import Response, request

MAX_BODY = 1024 * 1024


class BodyTooLargeError(Exception):
    """The request body is larger than ``MAX_BODY``."""


def json_response(body: Any, status: int = 200, headers: dict[str, str] | None = None) -> Response:
    response = Response(json.dumps(body, ensure_ascii=False), status=status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    for name, value in (headers or {}).items():
        response.headers[name] = value
    return response


def read_body() -> str:
    """The request body as text, never holding more than the cap (plus one byte) in memory."""
    declared = request.content_length
    if declared is not None and declared > MAX_BODY:
        raise BodyTooLargeError
    raw = request.stream.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise BodyTooLargeError
    return raw.decode("utf-8", errors="replace")


def too_large() -> Response:
    return json_response({"error": "payload_too_large", "error_description": "The request body is too large"}, 413)
