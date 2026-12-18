"""Request-header context for MCP placeholder resolution.

MCP tools may declare headers such as ``{{request.headers.X-Api-Key}}``. On the Agent inner
tool-invocation path the original caller request is gone by the time the MCP client is built,
so dify-agent echoes the caller's headers on the inner call and the tool runtime carries them
down to the client.
"""

from __future__ import annotations

from dify_agent.layers.dify_core_tools.request_headers import (
    INNER_REQUEST_HEADERS_HEADER,
    decode_request_headers,
    encode_request_headers,
)
from flask import has_request_context, request


def current_request_headers() -> dict[str, str] | None:
    """Headers of the request in flight, or None when there is no request context."""
    if not has_request_context():
        return None
    return dict(request.headers.items())


__all__ = [
    "INNER_REQUEST_HEADERS_HEADER",
    "current_request_headers",
    "decode_request_headers",
    "encode_request_headers",
]
