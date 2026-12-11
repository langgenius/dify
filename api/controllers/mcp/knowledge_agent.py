"""Knowledge MCP for personal agents: `/openapi/v1/mcp/knowledge`, also served at its original `/mcp/knowledge`.

Stateless Streamable HTTP (POST only, JSON responses). Bearers are `dfoa_` tokens bound to a
knowledge connection (grant); the general openapi authenticator never resolves them, and this
endpoint resolves nothing else.

The Origin allow-list (the DNS-rebinding defence) holds configured origins only. With no public
URL configured it admits only loopback origins, which a rebinding page, whose origin is its own
host name, cannot present. The request's host is never added to it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from http import HTTPStatus
from urllib.parse import urlsplit

from flask import Response, request
from flask_restx import Resource

from controllers.common.authorization_server import status_for
from controllers.common.bearer_rate_limit import enforce_bearer_rate_limit
from controllers.mcp import api, mcp_ns, shared_bp
from controllers.mcp._http import BodyTooLargeError, json_response, read_body, too_large
from core.mcp import types as mcp_types
from core.mcp.types import negotiate_protocol_version
from extensions.ext_application_services import application_services
from libs.token import extract_bearer_token
from services.authorization_server.contracts import (
    AuthorizationUrls,
    AuthorizationUrlSettings,
    ChallengeError,
    challenge,
    is_loopback_url,
)
from services.authorization_server.errors import CONNECTIONS_UNAVAILABLE
from services.knowledge_agent.errors import AgentAccessDisabledError, InvalidBearerError, KnowledgeAgentError
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE

_BEARER_REFUSALS: Mapping[type[KnowledgeAgentError], HTTPStatus] = {
    InvalidBearerError: HTTPStatus.UNAUTHORIZED,
    AgentAccessDisabledError: HTTPStatus.FORBIDDEN,
}


def _origin_allowed(origin: str | None, configured: AuthorizationUrlSettings) -> bool:
    """Whether a request carrying this ``Origin`` may reach the MCP endpoint (DNS-rebinding defence).

    Browsers send Origin; CLI agents do not, and are admitted. A browser origin must be one of the
    configured public origins. The request's own host is never consulted: a rebinding page makes
    that host equal to its origin. A deployment with no public URL configured admits loopback
    origins only, which keeps a local setup usable from a local browser tool.
    """
    if not origin:
        return True
    bases = (configured.console_web_url, configured.service_api_url)
    origins = {_origin_of(value) for value in bases if value}
    if origins:
        return origin.rstrip("/") in origins
    return is_loopback_url(origin)


def _bearer_refusal(refused: KnowledgeAgentError, urls: AuthorizationUrls) -> Response:
    """401 with a challenge to sign in again, or 403 while the workspace has agents turned off."""
    status = status_for(refused, _BEARER_REFUSALS)
    body = {"error": refused.code, "error_description": refused.message}
    if status is not HTTPStatus.UNAUTHORIZED:
        return json_response(body, status)
    refusal = challenge(KNOWLEDGE_RESOURCE, urls, served_path=request.path, error=ChallengeError.INVALID_TOKEN)
    return json_response(body, status, {"WWW-Authenticate": refusal})


def _origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


@mcp_ns.route("/knowledge")
class KnowledgeAgentMcpApi(Resource):
    @mcp_ns.doc("knowledge_agent_mcp")
    @mcp_ns.doc(description="Model Context Protocol endpoint for personal agents reading Agent Knowledge Bases")
    def post(self):
        # response-contract:ignore MCP route returns a Flask Response carrying JSON-RPC
        authorization_server = application_services().authorization_server
        knowledge_agent = application_services().knowledge_agent
        if not _origin_allowed(request.headers.get("Origin"), authorization_server.urls):
            return json_response({"error": "forbidden_origin", "error_description": "Origin not allowed"}, 403)
        urls = authorization_server.urls.for_request(request.host_url)
        if not knowledge_agent.policy.deployment_enabled():
            return json_response({"error": "not_found", "error_description": CONNECTIONS_UNAVAILABLE}, 404)
        token = extract_bearer_token(request)
        if not token:
            return json_response(
                {"error": "unauthorized", "error_description": "Sign in to use the knowledge base"},
                401,
                {"WWW-Authenticate": challenge(KNOWLEDGE_RESOURCE, urls, served_path=request.path)},
            )
        enforce_bearer_rate_limit(token)
        try:
            auth = knowledge_agent.authentication.authenticate(token)
        except (InvalidBearerError, AgentAccessDisabledError) as refused:
            return _bearer_refusal(refused, urls)

        try:
            message = json.loads(read_body() or "null")
        except BodyTooLargeError:
            return too_large()
        except ValueError:
            return json_response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": mcp_types.PARSE_ERROR, "message": "Parse error"}}, 400
            )
        if not isinstance(message, dict):
            return json_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": mcp_types.INVALID_REQUEST, "message": "Invalid request"},
                },
                400,
            )
        is_initialize = message.get("method") == "initialize"
        header_version = request.headers.get("MCP-Protocol-Version")
        if negotiate_protocol_version(header_version, is_initialize) is None:
            return json_response(
                {
                    "jsonrpc": "2.0",
                    "id": message.get("id"),
                    "error": {
                        "code": mcp_types.INVALID_REQUEST,
                        "message": f"Unsupported MCP-Protocol-Version: {header_version}",
                    },
                },
                400,
            )
        reply = knowledge_agent.create_mcp_server(request.host_url).handle(auth, message)
        if reply is None:
            return Response("", status=202)
        return json_response(reply)

    def get(self):
        # response-contract:ignore stateless MCP: no standalone SSE stream
        return json_response({"error": "method_not_allowed", "error_description": "Use POST"}, 405, {"Allow": "POST"})

    def delete(self):
        # response-contract:ignore stateless MCP: no sessions to end
        return json_response({"error": "method_not_allowed", "error_description": "Use POST"}, 405, {"Allow": "POST"})


shared_bp.add_url_rule("/mcp/knowledge", view_func=KnowledgeAgentMcpApi.as_view("knowledge_mcp", api))
