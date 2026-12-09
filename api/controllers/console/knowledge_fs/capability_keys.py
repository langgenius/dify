"""The public keys KnowledgeFS fetches to verify the capability tokens Dify signs."""

from http import HTTPStatus
from typing import Literal

from flask import Response, jsonify
from flask_restx import Resource

from configs import dify_config
from controllers.common.schema import register_response_schema_models
from controllers.console import console_ns
from controllers.console.knowledge_fs.error import (
    KnowledgeFSCapabilityKeysUnavailableHTTPError,
    KnowledgeFSDisabledHTTPError,
)
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from services.knowledge_fs.capability_keys.errors import CapabilityKeysUnavailableError
from services.knowledge_fs.feature_service import get_knowledge_fs_features


class KnowledgeFSJWKResponse(ResponseModel):
    alg: Literal["RS256"]
    e: str
    kid: str
    kty: Literal["RSA"]
    n: str
    use: Literal["sig"]


class KnowledgeFSJWKSResponse(ResponseModel):
    keys: list[KnowledgeFSJWKResponse]


register_response_schema_models(console_ns, KnowledgeFSJWKSResponse)


@console_ns.route("/knowledge-fs/.well-known/jwks.json")
class KnowledgeFSJWKSApi(Resource):
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base Capability v2 public keys",
        console_ns.models[KnowledgeFSJWKSResponse.__name__],
    )
    def get(self) -> Response:
        # Public: KnowledgeFS reads it without a console session, and caches it as told.
        if not get_knowledge_fs_features().enabled or not dify_config.KNOWLEDGE_FS_CAPABILITY_V2_ENABLED:
            raise KnowledgeFSDisabledHTTPError()
        try:
            keys = application_services().knowledge_fs.capability_keys.public_keys()
        except CapabilityKeysUnavailableError as error:
            raise KnowledgeFSCapabilityKeysUnavailableHTTPError() from error
        if keys is None:
            raise KnowledgeFSDisabledHTTPError()
        response = jsonify(dump_response(KnowledgeFSJWKSResponse, {"keys": keys}))
        response.headers["Cache-Control"] = (
            f"public, max-age={dify_config.KNOWLEDGE_FS_JWKS_CACHE_MAX_AGE_SECONDS}, must-revalidate"
        )
        return response
