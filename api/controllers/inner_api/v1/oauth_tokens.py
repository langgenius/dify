"""Generic inner API v1 endpoints for OAuth access tokens."""

from __future__ import annotations

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.schemas import (
    InnerOAuthAccessTokenResponse,
    InnerOAuthTokenLookupPayload,
    InnerOAuthTokenRevokeResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services

register_schema_models(inner_api_ns, InnerOAuthTokenLookupPayload)
register_response_schema_models(
    inner_api_ns,
    InnerOAuthAccessTokenResponse,
    InnerOAuthTokenRevokeResponse,
    SimpleMessageResponse,
)


@inner_api_ns.route("/v1/oauth-access-tokens:lookup")
class InnerV1OAuthTokenLookup(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_lookup_oauth_access_token")
    @inner_api_ns.expect(inner_api_ns.models[InnerOAuthTokenLookupPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerOAuthAccessTokenResponse.__name__])
    @inner_api_ns.response(HTTPStatus.NOT_FOUND, "Token not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    @model_validate(InnerOAuthTokenLookupPayload)
    def post(self, args: InnerOAuthTokenLookupPayload):
        """Resolve an active OAuth access token by its hash via request body."""
        record = application_services().authorization_server.inner_tokens.lookup_by_hash(args.token_hash)
        if record is None:
            return SimpleMessageResponse(message="oauth access token not found").model_dump(
                mode="json"
            ), HTTPStatus.NOT_FOUND
        return InnerOAuthAccessTokenResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/oauth-access-tokens/<uuid:token_id>:revoke")
class InnerV1OAuthTokenRevoke(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_revoke_oauth_access_token")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerOAuthTokenRevokeResponse.__name__])
    def post(self, token_id: UUID):
        """Idempotently revoke an active OAuth access token via CAS update."""
        revoked = application_services().authorization_server.inner_tokens.revoke(str(token_id))
        return InnerOAuthTokenRevokeResponse(revoked=revoked).model_dump(mode="json")
