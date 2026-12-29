import hmac
import json
import logging
import time
from collections.abc import MutableMapping
from typing import NotRequired, TypedDict

import flask
import werkzeug.http
from flask import Flask, g
from flask.signals import request_finished, request_started
from opentelemetry import propagate, trace
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from configs import dify_config
from constants import INNER_CALL_KEY
from core.logging.context import (
    WireRequestID,
    clear_request_context,
    get_logging_context,
    get_trace_id,
    start_http_request,
)
from core.network_access.client_ip import is_trusted_proxy_peer
from extensions.otel.instrumentation import set_correlation_span_attributes

logger = logging.getLogger(__name__)

_PROOF_HEADER = "HTTP_X_DIFY_REQUEST_ID_PROOF"
# Requests whose bodies are never read or logged here: a signed lookup and its sealed credential, and the MCP answers
# and one-shot calls that carry a command good for one run with the caller's login.
_PRIVATE_PATHS = ("/inner/api/knowledge-fs/tidb-binding", "/openapi/v1/mcp", "/openapi/v1/one-shot-calls/")


def _is_private(request: flask.Request) -> bool:
    if request.path.startswith(_PRIVATE_PATHS):
        return True
    return request.environ.get(INNER_CALL_KEY) is not None


AccessLogAttributes = TypedDict(
    "AccessLogAttributes",
    {
        "request_id": NotRequired[str],
        "app_id": NotRequired[str],
        "workflow_run_id": NotRequired[str],
        "http.response.status_code": int,
        "http.request.method": NotRequired[str],
        "http.route": NotRequired[str],
        "duration_ms": NotRequired[float],
    },
)


def _is_content_type_json(content_type: str) -> bool:
    if not content_type:
        return False
    content_type_no_option, _ = werkzeug.http.parse_options_header(content_type)
    return content_type_no_option.lower() == "application/json"


class _RequestIDHeaders(BaseModel):
    """Read WSGI header aliases without exposing the environment on validation failure."""

    model_config = ConfigDict(hide_input_in_errors=True)
    request_id: WireRequestID = Field(alias="HTTP_X_REQUEST_ID")


class _SignedRequestIDHeaders(_RequestIDHeaders):
    proof: str = Field(alias=_PROOF_HEADER, strict=True, pattern=r"\Av1=[0-9a-f]{64}\z", repr=False, exclude=True)


def _consume_request_id(environ: MutableMapping[str, object]) -> str:
    """Consume the WSGI proof and return a safe ID only if every configured check passes.

    An empty result requires a fresh local ID. CIDR-only deployments ignore the proof entirely.
    """
    secret = dify_config.REQUEST_ID_TRUSTED_PROXY_SECRET.strip()
    cidrs = dify_config.REQUEST_ID_TRUSTED_PROXY_CIDRS.strip()
    try:
        if not secret and not cidrs:
            return ""
        if cidrs and not is_trusted_proxy_peer(environ, cidrs):
            return ""
        if not secret:
            return _RequestIDHeaders.model_validate(environ).request_id

        headers = _SignedRequestIDHeaders.model_validate(environ)
        message = f"dify-request-id-v1:{headers.request_id}".encode()
        digest = hmac.digest(secret.encode(), message, "sha256").hex()
        return headers.request_id if hmac.compare_digest(headers.proof, f"v1={digest}") else ""
    except (ValidationError, UnicodeEncodeError):
        return ""
    finally:
        # Flask instrumentation and webhook handlers can capture all remaining headers.
        environ.pop(_PROOF_HEADER, None)


def _start_request(_sender: Flask, **_extra: object) -> None:
    """Bind a verified gateway ID or a fresh UUID before Flask admission and logging."""
    request = flask.request
    request_id = _consume_request_id(request.environ)
    parent = trace.get_current_span(propagate.extract(request.headers)).get_span_context()
    # A trusted Gateway can still forward a caller's W3C/B3 trace ID.
    start_http_request(request_id, has_incoming_trace=bool(parent.trace_id))
    if dify_config.ENABLE_REQUEST_LOGGING:
        _log_request_started(_sender)


def _clear_request(_error: BaseException | None) -> None:
    """Drop all request values on normal teardown, failure or stream cancellation."""
    clear_request_context()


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


def _log_request_finished(_sender, response: flask.Response | None, **_extra):
    """Log the end of a request.

    Safe to call with or without an active Flask request context.
    """
    if response is None:
        return

    # request_finished reports the HTTP response, before any streaming body is consumed.
    attributes: AccessLogAttributes = {
        **get_logging_context().attributes(),
        "http.response.status_code": response.status_code,
    }
    duration_ms = None
    req_method = "-"
    route = "-"
    if flask.has_request_context():
        start_ts = g.get("__request_started_ts")
        if start_ts is not None:
            duration_ms = round((time.perf_counter() - start_ts) * 1000, 3)
            attributes["duration_ms"] = duration_ms
        req_method = flask.request.method
        attributes["http.request.method"] = req_method
        if flask.request.url_rule is not None:
            route = flask.request.url_rule.rule
            attributes["http.route"] = route

    logger.info(
        "%s %s %s %s %s",
        req_method,
        route,
        response.status_code,
        duration_ms if duration_ms is not None else "-",
        get_trace_id(),
        extra={"attributes": attributes},
    )

    if not logger.isEnabledFor(logging.DEBUG):
        return

    if flask.has_request_context() and _is_private(flask.request):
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
    """Install correlation even when optional request/response logs are disabled."""
    request_started.connect(_start_request, app)
    # The Flask instrumentor creates the SERVER span in an earlier before_request hook.
    app.before_request(set_correlation_span_attributes)
    app.teardown_request(_clear_request)
    if not dify_config.ENABLE_REQUEST_LOGGING:
        return
    request_finished.connect(_log_request_finished, app)
