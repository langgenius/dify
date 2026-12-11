"""OAuth endpoints every MCP server of this deployment shares: register, token and revoke.

Each is served at `/openapi/v1/oauth/...` and at the knowledge server's original path
(`/mcp/knowledge/oauth/...`), which registered clients have saved.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qsl

from flask import Response, request
from flask_restx import Resource

from controllers.common.authorization_server import authorization_server_status
from controllers.mcp import api, mcp_ns, shared_bp
from controllers.mcp._http import BodyTooLargeError, json_response, read_body, too_large
from extensions.ext_application_services import application_services
from libs.helper import extract_remote_ip
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.contracts import OAuthTokens, RegisteredClient
from services.authorization_server.errors import AuthorizationServerError, OAuthError, OAuthErrorCode


def _oauth_error(error: AuthorizationServerError) -> Response:
    """The RFC 6749 error body; rate-limit refusals also say when to retry (``Retry-After``)."""
    retry_after = error.retry_after if isinstance(error, OAuthError) else None
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    body = {"error": error.code, "error_description": error.message}
    return json_response(body, authorization_server_status(error), headers)


def _registration(client: RegisteredClient) -> dict[str, object]:
    """The RFC 7591 registration response of a public client."""
    return {
        "client_id": client.client_id,
        "client_id_issued_at": int(client.issued_at.timestamp()),
        "client_name": client.name,
        "redirect_uris": list(client.redirect_uris),
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def _token_response(tokens: OAuthTokens) -> dict[str, object]:
    """The RFC 6749 token response."""
    return {
        "access_token": tokens.access_token,
        "token_type": "Bearer",
        "expires_in": tokens.expires_in,
        "refresh_token": tokens.refresh_token,
        "scope": tokens.scope,
    }


def _body_too_large() -> Response:
    body = {"error": OAuthErrorCode.INVALID_REQUEST, "error_description": "The request body is too large"}
    return json_response(body, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)


def _form() -> dict[str, Any]:
    """Token and revocation bodies are form-encoded; JSON is tolerated. Raises ``BodyTooLargeError``."""
    raw = read_body()
    if (request.mimetype or "").endswith("json"):
        try:
            parsed = json.loads(raw or "{}")
        except ValueError as exc:
            raise OAuthError(OAuthErrorCode.INVALID_REQUEST, "Body must be a JSON object") from exc
        if not isinstance(parsed, dict):
            raise OAuthError(OAuthErrorCode.INVALID_REQUEST, "Body must be a JSON object")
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
                raise OAuthError(OAuthErrorCode.INVALID_CLIENT_METADATA, "Body must be a JSON object")
            registered = server.register_client(body, ip_address=extract_remote_ip(request))
            return json_response(_registration(registered), 201)
        except AuthorizationServerError as exc:
            return _oauth_error(exc)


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
        except BodyTooLargeError:
            return _body_too_large()
        except OAuthError as exc:
            return _oauth_error(exc)
        return json_response(_token_response(tokens), 200, {"Pragma": "no-cache"})


shared_bp.add_url_rule("/oauth/token", view_func=McpOAuthTokenApi.as_view("oauth_token", api))


@mcp_ns.route("/knowledge/oauth/revoke")
class McpOAuthRevokeApi(Resource):
    @mcp_ns.doc("mcp_oauth_revoke")
    def post(self):
        # response-contract:ignore RFC 7009 revocation response
        try:
            application_services().authorization_server.server.revoke_token(_form())
        except BodyTooLargeError:
            return _body_too_large()
        except OAuthError as exc:
            return _oauth_error(exc)
        return Response("", status=200)


shared_bp.add_url_rule("/oauth/revoke", view_func=McpOAuthRevokeApi.as_view("oauth_revoke", api))
