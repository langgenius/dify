"""Knowledge MCP for personal agents: `/openapi/v1/mcp/knowledge`, also served at its original `/mcp/knowledge`.

Stateless Streamable HTTP (POST only, JSON responses). Bearers are `dfoa_` tokens bound to a
knowledge connection (grant); the general openapi authenticator never resolves them, and this
endpoint resolves nothing else.
"""

from __future__ import annotations

import json

from flask import Response, request
from flask_restx import Resource

from configs import dify_config
from controllers.mcp import api, mcp_ns, shared_bp
from controllers.mcp._http import BodyTooLargeError, json_response, read_body, too_large
from core.db.session_factory import session_factory
from core.mcp import types as mcp_types
from core.mcp.types import negotiate_protocol_version
from extensions.ext_application_services import application_services
from services.authorization_server.contracts import CONNECTIONS_UNAVAILABLE, ChallengeError, challenge
from services.knowledge_agent import KnowledgeAgentAuthFailure, knowledge_agent_origin_allowed
from services.knowledge_agent.mcp_server import KnowledgeAgentMcpServer
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.mcp_authorization import authorization_urls, knowledge_agent_access_service


@mcp_ns.route("/knowledge")
class KnowledgeAgentMcpApi(Resource):
    @mcp_ns.doc("knowledge_agent_mcp")
    @mcp_ns.doc(description="Model Context Protocol endpoint for personal agents reading Agent Knowledge Bases")
    def post(self):
        # response-contract:ignore MCP route returns a Flask Response carrying JSON-RPC
        if not knowledge_agent_origin_allowed(request.headers.get("Origin")):
            return json_response({"error": "forbidden_origin", "error_description": "Origin not allowed"}, 403)
        service = knowledge_agent_access_service()
        urls = authorization_urls(request.host_url)
        if not dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED:
            return json_response({"error": "not_found", "error_description": CONNECTIONS_UNAVAILABLE}, 404)
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return json_response(
                {"error": "unauthorized", "error_description": "Sign in to use the knowledge base"},
                401,
                {"WWW-Authenticate": challenge(KNOWLEDGE_RESOURCE, urls, served_path=request.path)},
            )
        auth = service.authenticate(token.strip())
        if isinstance(auth, KnowledgeAgentAuthFailure):
            if auth.status == 401:
                refusal = challenge(
                    KNOWLEDGE_RESOURCE, urls, served_path=request.path, error=ChallengeError.INVALID_TOKEN
                )
                return json_response(
                    {"error": auth.error, "error_description": "The access token is invalid or expired"},
                    401,
                    {"WWW-Authenticate": refusal},
                )
            return json_response(
                {"error": auth.error, "error_description": "Agent access is turned off for this workspace"}, auth.status
            )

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
        if not get_knowledge_fs_features().enabled:
            return json_response(
                {"error": "not_found", "error_description": "Agent Knowledge Base is not enabled"}, 404
            )
        runtime = get_knowledge_fs_runtime(session_factory.get_session_maker())
        server = KnowledgeAgentMcpServer(
            facade=runtime.facade,
            document_detail=application_services().knowledge_fs.document_detail,
            documents=application_services().knowledge_fs.documents,
            tidy=application_services().knowledge_fs.tidy,
            spaces=service,
            names=runtime.product,
            console_url=dify_config.CONSOLE_WEB_URL or request.host_url,
        )
        reply = server.handle(auth, message)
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
