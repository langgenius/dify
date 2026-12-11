"""Root-level OAuth discovery for the deployment's MCP servers (RFC 9728 and RFC 8414).

MCP clients look these up at the API origin's root, so they cannot live under a blueprint prefix.

The documents are publicly cacheable only when every URL in them comes from configuration. When
one is derived from the request's ``Host`` header (no public URL configured), the answer is
``no-store``: a shared cache must not serve one caller's ``Host`` to another.
"""

from __future__ import annotations

import json
from typing import Any

from flask import Blueprint, Response, request

from extensions.ext_application_services import application_services
from services.knowledge_agent.profile import KNOWLEDGE_ORIGINAL_PATH

bp = Blueprint("well_known", __name__)


def _metadata(body: dict[str, Any] | None) -> Response:
    if body is None:
        return Response(json.dumps({"error": "not_found"}), status=404, mimetype="application/json")
    response = Response(json.dumps(body), status=200, mimetype="application/json")
    configured = application_services().authorization_server.urls.configured
    response.headers["Cache-Control"] = "public, max-age=3600" if configured else "no-store"
    # Browser-based MCP inspectors read discovery documents cross-origin; they carry no secrets.
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response


@bp.get("/.well-known/oauth-protected-resource/<path:resource_path>")
def oauth_protected_resource(resource_path: str) -> Response:
    authorization_server = application_services().authorization_server
    urls = authorization_server.urls.for_request(request.host_url)
    return _metadata(authorization_server.server.resource_metadata(f"/{resource_path}", urls))


@bp.get("/.well-known/oauth-protected-resource")
def oauth_protected_resource_root() -> Response:
    """The knowledge server's RFC 9728 document at its original path, which clients have saved at the root.

    404 while the knowledge server is off.
    """
    return oauth_protected_resource(KNOWLEDGE_ORIGINAL_PATH.removeprefix("/"))


@bp.get("/.well-known/oauth-authorization-server")
def oauth_authorization_server() -> Response:
    authorization_server = application_services().authorization_server
    return _metadata(
        authorization_server.server.server_metadata(authorization_server.urls.for_request(request.host_url))
    )
