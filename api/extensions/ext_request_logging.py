import json
import logging
import time

import flask
import werkzeug.http
from flask import Flask, g
from flask.signals import request_finished, request_started

from configs import dify_config
from constants import INNER_CALL_KEY
from core.helper.trace_id_helper import get_trace_id_from_otel_context

logger = logging.getLogger(__name__)

# Requests whose bodies are never read or logged here: a signed lookup and its sealed credential, and the MCP answers
# and one-shot calls that carry a command good for one run with the caller's login.
_PRIVATE_PATHS = ("/inner/api/knowledge-fs/tidb-binding", "/openapi/v1/mcp", "/openapi/v1/one-shot-calls/")


def _is_private(request: flask.Request) -> bool:
    if request.path.startswith(_PRIVATE_PATHS):
        return True
    return request.environ.get(INNER_CALL_KEY) is not None


def _is_content_type_json(content_type: str) -> bool:
    if not content_type:
        return False
    content_type_no_option, _ = werkzeug.http.parse_options_header(content_type)
    return content_type_no_option.lower() == "application/json"


def _log_request_started(_sender, **_extra):
    """Log the start of a request."""
    # Record start time for access logging
    g.__request_started_ts = time.perf_counter()

    if not logger.isEnabledFor(logging.DEBUG):
        return

    request = flask.request
    if _is_private(request):
        return
    if not (_is_content_type_json(request.content_type) and request.data):
        logger.debug("Received Request %s -> %s", request.method, request.path)
        return
    try:
        json_data = json.loads(request.data)
    except (TypeError, ValueError):
        logger.exception("Failed to parse JSON request")
        return
    formatted_json = json.dumps(json_data, ensure_ascii=False, indent=2)
    logger.debug(
        "Received Request %s -> %s, Request Body:\n%s",
        request.method,
        request.path,
        formatted_json,
    )


def _logged_path(request: flask.Request) -> str:
    """Postcondition: the request's path, or for a private one only its route: a value in the path may be a token."""
    if _is_private(request) and request.url_rule is not None:
        return request.url_rule.rule
    return request.path


def _log_request_finished(_sender, response, **_extra):
    """Log the end of a request.

    Safe to call with or without an active Flask request context.
    """
    if response is None:
        return

    # Always emit a compact access line at INFO with trace_id so it can be grepped
    has_ctx = flask.has_request_context()
    start_ts = getattr(g, "__request_started_ts", None) if has_ctx else None
    duration_ms = None
    if start_ts is not None:
        duration_ms = round((time.perf_counter() - start_ts) * 1000, 3)

    # Request attributes are available only when a request context exists
    if has_ctx:
        req_method = flask.request.method
        req_path = _logged_path(flask.request)
    else:
        req_method = "-"
        req_path = "-"

    trace_id = get_trace_id_from_otel_context() or response.headers.get("X-Trace-Id") or ""
    logger.info(
        "%s %s %s %s %s",
        req_method,
        req_path,
        getattr(response, "status_code", "-"),
        duration_ms if duration_ms is not None else "-",
        trace_id,
    )

    if not logger.isEnabledFor(logging.DEBUG):
        return

    if has_ctx and _is_private(flask.request):
        logger.debug("Response %s %s", response.status, response.content_type)
        return
    if not _is_content_type_json(response.content_type):
        logger.debug("Response %s %s", response.status, response.content_type)
        return

    response_data = response.get_data(as_text=True)
    try:
        json_data = json.loads(response_data)
    except (TypeError, ValueError):
        logger.exception("Failed to parse JSON response")
        return
    formatted_json = json.dumps(json_data, ensure_ascii=False, indent=2)
    logger.debug(
        "Response %s %s, Response Body:\n%s",
        response.status,
        response.content_type,
        formatted_json,
    )


def init_app(app: Flask):
    """Initialize the request logging extension."""
    if not dify_config.ENABLE_REQUEST_LOGGING:
        return
    request_started.connect(_log_request_started, app)
    request_finished.connect(_log_request_finished, app)
