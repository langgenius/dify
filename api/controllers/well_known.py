"""Root-level OAuth discovery for the knowledge MCP endpoint (RFC 9728 and RFC 8414).

MCP clients look these up at the API origin's root, so they cannot live under a blueprint prefix.

The documents are publicly cacheable only when every URL in them comes from configuration. When
one is derived from the request's ``Host`` header (no public URL configured), the answer is
``no-store``: a shared cache must not serve one caller's ``Host`` to another.
"""

from __future__ import annotations

import json

from flask import Blueprint, Response, request

from configs import dify_config
from services.knowledge_agent import (
    KnowledgeAgentAccessService,
    authorization_server_settings,
    knowledge_agent_urls,
    knowledge_agent_urls_configured,
)

bp = Blueprint("well_known", __name__)


def _metadata(body: dict) -> Response:
    response = Response(json.dumps(body), status=200, mimetype="application/json")
    response.headers["Cache-Control"] = "public, max-age=3600" if knowledge_agent_urls_configured() else "no-store"
    # Browser-based MCP inspectors read discovery documents cross-origin; they carry no secrets.
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response


def _not_found() -> Response:
    return Response(json.dumps({"error": "not_found"}), status=404, mimetype="application/json")


@bp.get("/.well-known/oauth-protected-resource")
@bp.get("/.well-known/oauth-protected-resource/mcp/knowledge")
def oauth_protected_resource() -> Response:
    if not dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED:
        return _not_found()
    return _metadata(KnowledgeAgentAccessService.protected_resource_metadata(knowledge_agent_urls(request.host_url)))


@bp.get("/.well-known/oauth-authorization-server")
def oauth_authorization_server() -> Response:
    if not dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED:
        return _not_found()
    return _metadata(
        KnowledgeAgentAccessService.authorization_server_metadata(
            knowledge_agent_urls(request.host_url), authorization_server_settings()
        )
    )
