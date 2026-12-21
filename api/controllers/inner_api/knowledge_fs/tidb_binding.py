"""A signed, authenticated cluster lookup. Data-plane payloads are never accepted."""

from flask import Response, after_this_request, request
from flask_restx import Resource
from pydantic import ValidationError
from werkzeug.exceptions import BadRequest, Forbidden, NotFound, RequestEntityTooLarge, ServiceUnavailable

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import knowledge_fs_inner_api_only
from fields.base import ResponseModel
from libs.helper import dump_response
from services.knowledge.embedding.tidb import TidbBindingPendingError
from services.knowledge_fs.tidb_binding import (
    InvalidBindingSignatureError,
    TidbBindingRequest,
    authenticate_lookup,
    binding_key,
    sealed_lookup,
)
from services.vector_space_admission_service import VectorSpaceAdmissionError, VectorSpaceAdmissionUnavailableError


class TidbBindingResponse(ResponseModel):
    sealed: str


register_schema_models(inner_api_ns, TidbBindingRequest)
register_response_schema_models(inner_api_ns, TidbBindingResponse)


def _no_store(response: Response) -> Response:
    """Prevent successful and unsuccessful binding lookups from being cached by HTTP intermediaries."""
    response.cache_control.no_store = True
    return response


@inner_api_ns.route("/knowledge-fs/tidb-binding")
class KnowledgeFSTidbBindingApi(Resource):
    @inner_api_ns.doc(
        params={
            "X-Knowledge-FS-Signature": {
                "in": "header",
                "required": True,
                "description": "KnowledgeFS v1 request HMAC-SHA256 in lowercase hex.",
            }
        }
    )
    @inner_api_ns.expect(inner_api_ns.models[TidbBindingRequest.__name__], validate=False)
    @inner_api_ns.response(
        200, "Sealed tenant binding or write admission", inner_api_ns.models[TidbBindingResponse.__name__]
    )
    @knowledge_fs_inner_api_only
    def post(self) -> dict[str, object]:
        """Accept only signed control messages. Retry is safe solely for an explicitly pending cluster."""
        after_this_request(_no_store)
        key = binding_key()
        if key is None:
            raise NotFound
        request.max_content_length = 4096
        raw = request.get_data()
        if len(raw) > 4096:
            raise RequestEntityTooLarge
        try:
            payload = authenticate_lookup(key, raw, request.headers.get("X-Knowledge-FS-Signature", ""))
        except InvalidBindingSignatureError:
            raise Forbidden from None
        except ValidationError:
            raise BadRequest("Invalid KnowledgeFS tenant binding request") from None
        except Exception:
            raise ServiceUnavailable("Tenant binding authorization unavailable") from None
        try:
            sealed = sealed_lookup(key, payload)
        except TidbBindingPendingError:
            raise ServiceUnavailable(
                "Tenant cluster is being provisioned", retry_after=5 if payload.allow_create else None
            ) from None
        except VectorSpaceAdmissionUnavailableError:
            raise ServiceUnavailable("Vector storage admission unavailable") from None
        except VectorSpaceAdmissionError:
            raise RequestEntityTooLarge("Vector storage quota exceeded") from None
        except Exception:
            raise ServiceUnavailable("Tenant binding unavailable") from None
        return dump_response(TidbBindingResponse, {"sealed": sealed})
