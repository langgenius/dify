"""OAuth endpoints every MCP server of this deployment shares: register, token and revoke.

Each is served at `/openapi/v1/oauth/...` and at the knowledge server's original path
(`/mcp/knowledge/oauth/...`), which registered clients have saved.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qsl

from flask import Response, request
from flask_restx import Resource

from controllers.mcp import api, mcp_ns, shared_bp
from controllers.mcp._http import BodyTooLargeError, json_response, read_body, too_large
from extensions.ext_application_services import application_services
from libs.helper import extract_remote_ip
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.contracts import AccessError, OAuthError


def _oauth_error(exc: OAuthError) -> Response:
    """The RFC 6749 error body; rate-limit refusals also say when to retry (``Retry-After``)."""
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
    return json_response({"error": exc.error, "error_description": exc.description}, exc.status, headers)


def _form() -> dict[str, Any]:
    """Token and revocation bodies are form-encoded; JSON is tolerated."""
    try:
        raw = read_body()
    except BodyTooLargeError as exc:
        raise OAuthError("invalid_request", "The request body is too large", 413) from exc
    if (request.mimetype or "").endswith("json"):
        try:
            parsed = json.loads(raw or "{}")
        except ValueError as exc:
            raise OAuthError("invalid_request", "Body must be a JSON object") from exc
        if not isinstance(parsed, dict):
            raise OAuthError("invalid_request", "Body must be a JSON object")
        return parsed
    return dict(parse_qsl(raw, keep_blank_values=True))


@mcp_ns.route("/knowledge/oauth/register")
class McpOAuthRegisterApi(Resource):
    @mcp_ns.doc("mcp_oauth_register_client")
    def post(self):
        # response-contract:ignore RFC 7591 registration response
        server = application_services().authorization_server.server
        try:
            server.require_enabled()
            try:
                body = json.loads(read_body(CLIENT_METADATA_MAX_BYTES) or "null") if request.is_json else None
            except BodyTooLargeError:
                return too_large()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                raise OAuthError("invalid_client_metadata", "Body must be a JSON object")
            return json_response(server.register_client(body, ip_address=extract_remote_ip(request)), 201)
        except OAuthError as exc:
            return _oauth_error(exc)
        except AccessError as exc:
            return json_response(
                {"error": exc.code, "error_description": exc.message}, 404 if exc.status == 404 else 400
            )


shared_bp.add_url_rule("/oauth/register", view_func=McpOAuthRegisterApi.as_view("oauth_register", api))


@mcp_ns.route("/knowledge/oauth/token")
class McpOAuthTokenApi(Resource):
    @mcp_ns.doc("mcp_oauth_token")
    def post(self):
        # response-contract:ignore RFC 6749 token response
        try:
            authorization_server = application_services().authorization_server
            tokens = authorization_server.server.exchange_token(
                _form(), authorization_server.urls.for_request(request.host_url)
            )
        except OAuthError as exc:
            return _oauth_error(exc)
        return json_response(tokens, 200, {"Pragma": "no-cache"})


shared_bp.add_url_rule("/oauth/token", view_func=McpOAuthTokenApi.as_view("oauth_token", api))


@mcp_ns.route("/knowledge/oauth/revoke")
class McpOAuthRevokeApi(Resource):
    @mcp_ns.doc("mcp_oauth_revoke")
    def post(self):
        # response-contract:ignore RFC 7009 revocation response
        try:
            application_services().authorization_server.server.revoke_token(_form())
        except OAuthError as exc:
            return _oauth_error(exc)
        return Response("", status=200)


shared_bp.add_url_rule("/oauth/revoke", view_func=McpOAuthRevokeApi.as_view("oauth_revoke", api))
