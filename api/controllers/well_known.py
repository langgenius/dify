"""Root-level OAuth discovery for the deployment's MCP servers (RFC 9728 and RFC 8414).

MCP clients look these up at the API origin's root, so they cannot live under a blueprint prefix.

The documents are publicly cacheable only when every URL in them comes from configuration. When
one is derived from the request's ``Host`` header (no public URL configured), the answer is
``no-store``: a shared cache must not serve one caller's ``Host`` to another.
"""

from __future__ import annotations

import json

from flask import Blueprint, Response, request

from extensions.ext_application_services import application_services
from services.authorization_server.contracts import ResourceMetadata, ServerMetadata

bp = Blueprint("well_known", __name__)


def _resource_document(metadata: ResourceMetadata) -> dict[str, object]:
    return {
        "resource": metadata.resource,
        "authorization_servers": [metadata.issuer],
        "bearer_methods_supported": ["header"],
        "resource_name": metadata.name,
        "scopes_supported": list(metadata.scopes),
    }


def _server_document(metadata: ServerMetadata) -> dict[str, object]:
    """PKCE S256 only, public clients, metadata documents and, if enabled, registration."""
    urls = metadata.urls
    return {
        "issuer": urls.issuer,
        "authorization_endpoint": urls.authorize,
        "token_endpoint": urls.token,
        **({"registration_endpoint": urls.register} if metadata.registration_enabled else {}),
        "revocation_endpoint": urls.revocation,
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(metadata.scopes),
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


def _metadata(body: dict[str, object] | None) -> Response:
    if body is None:
        return Response(json.dumps({"error": "not_found"}), status=404, mimetype="application/json")
    response = Response(json.dumps(body), status=200, mimetype="application/json")
    configured = application_services().authorization_server.urls.configured
    response.headers["Cache-Control"] = "public, max-age=3600" if configured else "no-store"
    # Browser-based MCP inspectors read discovery documents cross-origin; they carry no secrets.
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response


def _resource_response(metadata: ResourceMetadata | None) -> Response:
    return _metadata(None if metadata is None else _resource_document(metadata))


@bp.get("/.well-known/oauth-protected-resource/<path:resource_path>")
def oauth_protected_resource(resource_path: str) -> Response:
    authorization_server = application_services().authorization_server
    urls = authorization_server.urls.for_request(request.host_url)
    return _resource_response(authorization_server.server.resource_metadata(f"/{resource_path}", urls))


@bp.get("/.well-known/oauth-protected-resource")
def oauth_protected_resource_root() -> Response:
    """The RFC 9728 document clients have saved at the root: the knowledge server at its original path.

    404 while the knowledge server is off.
    """
    authorization_server = application_services().authorization_server
    urls = authorization_server.urls.for_request(request.host_url)
    return _resource_response(authorization_server.server.root_resource_metadata(urls))


@bp.get("/.well-known/oauth-authorization-server")
def oauth_authorization_server() -> Response:
    authorization_server = application_services().authorization_server
    metadata = authorization_server.server.server_metadata(authorization_server.urls.for_request(request.host_url))
    return _metadata(None if metadata is None else _server_document(metadata))
