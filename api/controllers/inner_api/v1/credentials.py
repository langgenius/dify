"""Generic inner API v1 endpoints for providers, models, credentials, load balancing, and tool providers."""

from __future__ import annotations

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.credentials_schemas import (
    InnerBatchUpdateResponse,
    InnerBuiltinToolProviderBatchCreatePayload,
    InnerBuiltinToolProviderCreatePayload,
    InnerBuiltinToolProviderListResponse,
    InnerBuiltinToolProviderResponse,
    InnerBuiltinToolProviderSearchPayload,
    InnerBuiltinToolProviderSearchResponse,
    InnerBuiltinToolProviderUpdatePayload,
    InnerLoadBalancingBatchDeletePayload,
    InnerLoadBalancingUpdateByCredentialPayload,
    InnerProviderBatchDeletePayload,
    InnerProviderCreatePayload,
    InnerProviderCredentialBatchCreatePayload,
    InnerProviderCredentialCreatePayload,
    InnerProviderCredentialListResponse,
    InnerProviderCredentialResponse,
    InnerProviderCredentialSearchPayload,
    InnerProviderCredentialSearchResponse,
    InnerProviderCredentialUpdatePayload,
    InnerProviderModelCreatePayload,
    InnerProviderModelCredentialBatchCreatePayload,
    InnerProviderModelCredentialCreatePayload,
    InnerProviderModelCredentialListResponse,
    InnerProviderModelCredentialResponse,
    InnerProviderModelCredentialSearchPayload,
    InnerProviderModelCredentialSearchResponse,
    InnerProviderModelCredentialUpdatePayload,
    InnerProviderModelResponse,
    InnerProviderModelSearchPayload,
    InnerProviderModelSearchResponse,
    InnerProviderModelUpdatePayload,
    InnerProviderResponse,
    InnerProviderSearchPayload,
    InnerProviderSearchResponse,
    InnerProviderUpdatePayload,
    InnerScopedBatchDeletePayload,
)
from controllers.inner_api.v1.schemas import InnerBatchDeleteResponse
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.credentials.inner_service import (
    InnerBuiltinToolProviderCreateInput,
    InnerBuiltinToolProviderSearchParams,
    InnerBuiltinToolProviderUpdateInput,
    InnerCredentialConflictError,
    InnerCredentialNotFoundError,
    InnerCredentialValidationError,
    InnerLoadBalancingUpdateByCredentialInput,
    InnerProviderCreateInput,
    InnerProviderCredentialCreateInput,
    InnerProviderCredentialSearchParams,
    InnerProviderCredentialUpdateInput,
    InnerProviderModelCreateInput,
    InnerProviderModelCredentialCreateInput,
    InnerProviderModelCredentialSearchParams,
    InnerProviderModelCredentialUpdateInput,
    InnerProviderModelSearchParams,
    InnerProviderModelUpdateInput,
    InnerProviderSearchParams,
    InnerProviderUpdateInput,
)

register_schema_models(
    inner_api_ns,
    InnerProviderSearchPayload,
    InnerProviderCreatePayload,
    InnerProviderUpdatePayload,
    InnerProviderBatchDeletePayload,
    InnerProviderModelSearchPayload,
    InnerProviderModelCreatePayload,
    InnerProviderModelUpdatePayload,
    InnerProviderCredentialSearchPayload,
    InnerProviderCredentialCreatePayload,
    InnerProviderCredentialBatchCreatePayload,
    InnerProviderCredentialUpdatePayload,
    InnerScopedBatchDeletePayload,
    InnerProviderModelCredentialSearchPayload,
    InnerProviderModelCredentialCreatePayload,
    InnerProviderModelCredentialBatchCreatePayload,
    InnerProviderModelCredentialUpdatePayload,
    InnerLoadBalancingUpdateByCredentialPayload,
    InnerLoadBalancingBatchDeletePayload,
    InnerBuiltinToolProviderSearchPayload,
    InnerBuiltinToolProviderCreatePayload,
    InnerBuiltinToolProviderBatchCreatePayload,
    InnerBuiltinToolProviderUpdatePayload,
)
register_response_schema_models(
    inner_api_ns,
    InnerProviderResponse,
    InnerProviderSearchResponse,
    InnerProviderModelResponse,
    InnerProviderModelSearchResponse,
    InnerProviderCredentialResponse,
    InnerProviderCredentialSearchResponse,
    InnerProviderCredentialListResponse,
    InnerProviderModelCredentialResponse,
    InnerProviderModelCredentialSearchResponse,
    InnerProviderModelCredentialListResponse,
    InnerBuiltinToolProviderResponse,
    InnerBuiltinToolProviderSearchResponse,
    InnerBuiltinToolProviderListResponse,
    InnerBatchUpdateResponse,
    InnerBatchDeleteResponse,
    SimpleMessageResponse,
)


def _uuid_tuple(values: list[UUID] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(str(item) for item in values)


# --- Providers ---


@inner_api_ns.route("/v1/providers:search")
class InnerV1ProviderSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_providers")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderSearchResponse.__name__])
    @model_validate(InnerProviderSearchPayload)
    def post(self, args: InnerProviderSearchPayload):
        result = application_services().inner_credentials.search_providers(
            InnerProviderSearchParams(
                id_in=_uuid_tuple(args.id_in),
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
                provider_name=args.provider_name,
                provider_type=args.provider_type.value if args.provider_type is not None else None,
                is_valid=args.is_valid,
                credential_id=str(args.credential_id) if args.credential_id is not None else None,
                credential_id_in=_uuid_tuple(args.credential_id_in),
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerProviderSearchResponse(
            items=[InnerProviderResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/providers")
class InnerV1ProviderCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_create_provider")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderCreatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting provider record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderCreatePayload)
    def post(self, args: InnerProviderCreatePayload):
        try:
            record = application_services().inner_credentials.create_provider(
                InnerProviderCreateInput(
                    tenant_id=str(args.tenant_id),
                    provider_name=args.provider_name,
                    provider_type=args.provider_type.value,
                    is_valid=args.is_valid,
                    credential_id=str(args.credential_id) if args.credential_id is not None else None,
                )
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderResponse.from_record(record).model_dump(mode="json"), HTTPStatus.CREATED


@inner_api_ns.route("/v1/providers/<uuid:provider_id>")
class InnerV1ProviderDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_provider")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting provider record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderUpdatePayload)
    def patch(self, args: InnerProviderUpdatePayload, provider_id: UUID):
        try:
            record = application_services().inner_credentials.update_provider(
                str(provider_id),
                InnerProviderUpdateInput(
                    provider_type=args.provider_type.value if args.provider_type is not None else None,
                    is_valid=args.is_valid,
                    credential_id=str(args.credential_id) if args.credential_id is not None else None,
                    clear_credential_id=args.clear_credential_id,
                ),
            )
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_provider")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, provider_id: UUID):
        try:
            application_services().inner_credentials.delete_provider(str(provider_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/providers:batchDelete")
class InnerV1ProviderBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_providers")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderBatchDeletePayload)
    def post(self, args: InnerProviderBatchDeletePayload):
        try:
            deleted = application_services().inner_credentials.batch_delete_providers(
                ids=[str(i) for i in args.ids],
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
                credential_ids=[str(i) for i in args.credential_ids],
            )
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


# --- Provider Models ---


@inner_api_ns.route("/v1/provider-models:search")
class InnerV1ProviderModelSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_provider_models")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderModelSearchResponse.__name__])
    @model_validate(InnerProviderModelSearchPayload)
    def post(self, args: InnerProviderModelSearchPayload):
        result = application_services().inner_credentials.search_provider_models(
            InnerProviderModelSearchParams(
                id_in=_uuid_tuple(args.id_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                provider_name=args.provider_name,
                provider_name_icontains=args.provider_name_icontains,
                model_name=args.model_name,
                model_name_icontains=args.model_name_icontains,
                model_type_in=tuple(args.model_type_in) if args.model_type_in is not None else None,
                credential_id_in=_uuid_tuple(args.credential_id_in),
                is_valid=args.is_valid,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerProviderModelSearchResponse(
            items=[InnerProviderModelResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/provider-models")
class InnerV1ProviderModelCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_create_provider_model")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelCreatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderModelResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting provider model record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderModelCreatePayload)
    def post(self, args: InnerProviderModelCreatePayload):
        try:
            record = application_services().inner_credentials.create_provider_model(
                InnerProviderModelCreateInput(
                    tenant_id=str(args.tenant_id),
                    provider_name=args.provider_name,
                    model_name=args.model_name,
                    model_type=args.model_type,
                    is_valid=args.is_valid,
                    credential_id=str(args.credential_id) if args.credential_id is not None else None,
                )
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderModelResponse.from_record(record).model_dump(mode="json"), HTTPStatus.CREATED


@inner_api_ns.route("/v1/provider-models/<uuid:provider_model_id>")
class InnerV1ProviderModelDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_provider_model")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerProviderModelResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting provider model record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Provider model not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderModelUpdatePayload)
    def patch(self, args: InnerProviderModelUpdatePayload, provider_model_id: UUID):
        try:
            record = application_services().inner_credentials.update_provider_model(
                str(provider_model_id),
                InnerProviderModelUpdateInput(
                    provider_name=args.provider_name,
                    model_name=args.model_name,
                    model_type=args.model_type,
                    is_valid=args.is_valid,
                    credential_id=str(args.credential_id) if args.credential_id is not None else None,
                    clear_credential_id=args.clear_credential_id,
                ),
            )
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderModelResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_provider_model")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Provider model not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, provider_model_id: UUID):
        try:
            application_services().inner_credentials.delete_provider_model(str(provider_model_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/provider-models:batchDelete")
class InnerV1ProviderModelBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_provider_models")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderBatchDeletePayload)
    def post(self, args: InnerProviderBatchDeletePayload):
        try:
            deleted = application_services().inner_credentials.batch_delete_provider_models(
                ids=[str(i) for i in args.ids],
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
                credential_ids=[str(i) for i in args.credential_ids],
            )
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


# --- Provider Credentials ---


@inner_api_ns.route("/v1/provider-credentials:search")
class InnerV1ProviderCredentialSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_provider_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderCredentialSearchPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderCredentialSearchResponse.__name__]
    )
    @model_validate(InnerProviderCredentialSearchPayload)
    def post(self, args: InnerProviderCredentialSearchPayload):
        result = application_services().inner_credentials.search_provider_credentials(
            InnerProviderCredentialSearchParams(
                id_in=_uuid_tuple(args.id_in),
                id_not_in=_uuid_tuple(args.id_not_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                provider_name_in=tuple(args.provider_name_in) if args.provider_name_in is not None else None,
                provider_name_not_in=(
                    tuple(args.provider_name_not_in) if args.provider_name_not_in is not None else None
                ),
                provider_name_icontains=args.provider_name_icontains,
                credential_name_in=tuple(args.credential_name_in) if args.credential_name_in is not None else None,
                credential_name_icontains=args.credential_name_icontains,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerProviderCredentialSearchResponse(
            items=[InnerProviderCredentialResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/provider-credentials")
class InnerV1ProviderCredentialCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_create_provider_credential")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderCredentialCreatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderCredentialResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderCredentialCreatePayload)
    def post(self, args: InnerProviderCredentialCreatePayload):
        try:
            record = application_services().inner_credentials.create_provider_credential(
                InnerProviderCredentialCreateInput(
                    id=str(args.id) if args.id is not None else None,
                    tenant_id=str(args.tenant_id),
                    provider_name=args.provider_name,
                    credential_name=args.credential_name,
                    encrypted_config=args.encrypted_config,
                )
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderCredentialResponse.from_record(record).model_dump(mode="json"), HTTPStatus.CREATED


@inner_api_ns.route("/v1/provider-credentials:batchCreate")
class InnerV1ProviderCredentialBatchCreate(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_create_provider_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderCredentialBatchCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderCredentialListResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderCredentialBatchCreatePayload)
    def post(self, args: InnerProviderCredentialBatchCreatePayload):
        try:
            records = application_services().inner_credentials.batch_create_provider_credentials(
                [
                    InnerProviderCredentialCreateInput(
                        id=str(item.id) if item.id is not None else None,
                        tenant_id=str(item.tenant_id),
                        provider_name=item.provider_name,
                        credential_name=item.credential_name,
                        encrypted_config=item.encrypted_config,
                    )
                    for item in args.items
                ]
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return (
            InnerProviderCredentialListResponse(
                items=[InnerProviderCredentialResponse.from_record(item) for item in records],
            ).model_dump(mode="json"),
            HTTPStatus.CREATED,
        )


@inner_api_ns.route("/v1/provider-credentials/<uuid:credential_id>")
class InnerV1ProviderCredentialDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_provider_credential")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderCredentialResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, credential_id: UUID):
        record = application_services().inner_credentials.get_provider_credential(str(credential_id))
        if record is None:
            return SimpleMessageResponse(message="provider credential not found").model_dump(
                mode="json"
            ), HTTPStatus.NOT_FOUND
        return InnerProviderCredentialResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_provider_credential")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderCredentialUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerProviderCredentialResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderCredentialUpdatePayload)
    def patch(self, args: InnerProviderCredentialUpdatePayload, credential_id: UUID):
        try:
            record = application_services().inner_credentials.update_provider_credential(
                str(credential_id),
                InnerProviderCredentialUpdateInput(
                    credential_name=args.credential_name,
                    encrypted_config=args.encrypted_config,
                    expected_tenant_id=str(args.expected_tenant_id) if args.expected_tenant_id is not None else None,
                ),
            )
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderCredentialResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_provider_credential")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, credential_id: UUID):
        try:
            application_services().inner_credentials.delete_provider_credential(str(credential_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/provider-credentials:batchDelete")
class InnerV1ProviderCredentialBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_provider_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerScopedBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerScopedBatchDeletePayload)
    def post(self, args: InnerScopedBatchDeletePayload):
        try:
            deleted = application_services().inner_credentials.batch_delete_provider_credentials(
                ids=[str(i) for i in args.ids],
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
            )
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


# --- Provider Model Credentials ---


@inner_api_ns.route("/v1/provider-model-credentials:search")
class InnerV1ProviderModelCredentialSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_provider_model_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelCredentialSearchPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderModelCredentialSearchResponse.__name__]
    )
    @model_validate(InnerProviderModelCredentialSearchPayload)
    def post(self, args: InnerProviderModelCredentialSearchPayload):
        result = application_services().inner_credentials.search_provider_model_credentials(
            InnerProviderModelCredentialSearchParams(
                id_in=_uuid_tuple(args.id_in),
                id_not_in=_uuid_tuple(args.id_not_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                provider_name_in=tuple(args.provider_name_in) if args.provider_name_in is not None else None,
                provider_name_not_in=(
                    tuple(args.provider_name_not_in) if args.provider_name_not_in is not None else None
                ),
                model_name_in=tuple(args.model_name_in) if args.model_name_in is not None else None,
                model_type_in=tuple(args.model_type_in) if args.model_type_in is not None else None,
                credential_name_icontains=args.credential_name_icontains,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerProviderModelCredentialSearchResponse(
            items=[InnerProviderModelCredentialResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/provider-model-credentials")
class InnerV1ProviderModelCredentialCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_create_provider_model_credential")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelCredentialCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderModelCredentialResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderModelCredentialCreatePayload)
    def post(self, args: InnerProviderModelCredentialCreatePayload):
        try:
            record = application_services().inner_credentials.create_provider_model_credential(
                InnerProviderModelCredentialCreateInput(
                    id=str(args.id) if args.id is not None else None,
                    tenant_id=str(args.tenant_id),
                    provider_name=args.provider_name,
                    model_name=args.model_name,
                    model_type=args.model_type,
                    credential_name=args.credential_name,
                    encrypted_config=args.encrypted_config,
                )
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderModelCredentialResponse.from_record(record).model_dump(mode="json"), HTTPStatus.CREATED


@inner_api_ns.route("/v1/provider-model-credentials:batchCreate")
class InnerV1ProviderModelCredentialBatchCreate(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_create_provider_model_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelCredentialBatchCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerProviderModelCredentialListResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderModelCredentialBatchCreatePayload)
    def post(self, args: InnerProviderModelCredentialBatchCreatePayload):
        try:
            records = application_services().inner_credentials.batch_create_provider_model_credentials(
                [
                    InnerProviderModelCredentialCreateInput(
                        id=str(item.id) if item.id is not None else None,
                        tenant_id=str(item.tenant_id),
                        provider_name=item.provider_name,
                        model_name=item.model_name,
                        model_type=item.model_type,
                        credential_name=item.credential_name,
                        encrypted_config=item.encrypted_config,
                    )
                    for item in args.items
                ]
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return (
            InnerProviderModelCredentialListResponse(
                items=[InnerProviderModelCredentialResponse.from_record(item) for item in records],
            ).model_dump(mode="json"),
            HTTPStatus.CREATED,
        )


@inner_api_ns.route("/v1/provider-model-credentials/<uuid:credential_id>")
class InnerV1ProviderModelCredentialDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_provider_model_credential")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerProviderModelCredentialResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, credential_id: UUID):
        record = application_services().inner_credentials.get_provider_model_credential(str(credential_id))
        if record is None:
            return SimpleMessageResponse(message="provider model credential not found").model_dump(
                mode="json"
            ), HTTPStatus.NOT_FOUND
        return InnerProviderModelCredentialResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_provider_model_credential")
    @inner_api_ns.expect(inner_api_ns.models[InnerProviderModelCredentialUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerProviderModelCredentialResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting credential record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerProviderModelCredentialUpdatePayload)
    def patch(self, args: InnerProviderModelCredentialUpdatePayload, credential_id: UUID):
        try:
            record = application_services().inner_credentials.update_provider_model_credential(
                str(credential_id),
                InnerProviderModelCredentialUpdateInput(
                    provider_name=args.provider_name,
                    model_name=args.model_name,
                    model_type=args.model_type,
                    credential_name=args.credential_name,
                    encrypted_config=args.encrypted_config,
                    expected_tenant_id=str(args.expected_tenant_id) if args.expected_tenant_id is not None else None,
                ),
            )
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerProviderModelCredentialResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_provider_model_credential")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Credential not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, credential_id: UUID):
        try:
            application_services().inner_credentials.delete_provider_model_credential(str(credential_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/provider-model-credentials:batchDelete")
class InnerV1ProviderModelCredentialBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_provider_model_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerScopedBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerScopedBatchDeletePayload)
    def post(self, args: InnerScopedBatchDeletePayload):
        try:
            deleted = application_services().inner_credentials.batch_delete_provider_model_credentials(
                ids=[str(i) for i in args.ids],
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
            )
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


# --- Load Balancing Model Configs ---


@inner_api_ns.route("/v1/load-balancing-model-configs:updateByCredential")
class InnerV1LoadBalancingUpdateByCredential(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_load_balancing_by_credential")
    @inner_api_ns.expect(inner_api_ns.models[InnerLoadBalancingUpdateByCredentialPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerBatchUpdateResponse.__name__])
    @model_validate(InnerLoadBalancingUpdateByCredentialPayload)
    def post(self, args: InnerLoadBalancingUpdateByCredentialPayload):
        updated = application_services().inner_credentials.update_load_balancing_by_credential(
            InnerLoadBalancingUpdateByCredentialInput(
                credential_id=str(args.credential_id),
                credential_source_type=args.credential_source_type.value,
                encrypted_config=args.encrypted_config,
                name=args.name,
            )
        )
        return InnerBatchUpdateResponse(updated=updated).model_dump(mode="json")


@inner_api_ns.route("/v1/load-balancing-model-configs:batchDelete")
class InnerV1LoadBalancingBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_load_balancing_by_credentials")
    @inner_api_ns.expect(inner_api_ns.models[InnerLoadBalancingBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @model_validate(InnerLoadBalancingBatchDeletePayload)
    def post(self, args: InnerLoadBalancingBatchDeletePayload):
        deleted = application_services().inner_credentials.batch_delete_load_balancing_by_credentials(
            credential_ids=[str(i) for i in args.credential_ids],
            credential_source_type=args.credential_source_type.value,
        )
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


# --- Builtin Tool Providers ---


@inner_api_ns.route("/v1/tool-builtin-providers:search")
class InnerV1ToolProviderSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_tool_builtin_providers")
    @inner_api_ns.expect(inner_api_ns.models[InnerBuiltinToolProviderSearchPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Success", inner_api_ns.models[InnerBuiltinToolProviderSearchResponse.__name__]
    )
    @model_validate(InnerBuiltinToolProviderSearchPayload)
    def post(self, args: InnerBuiltinToolProviderSearchPayload):
        result = application_services().inner_credentials.search_tool_providers(
            InnerBuiltinToolProviderSearchParams(
                id_in=_uuid_tuple(args.id_in),
                id_not_in=_uuid_tuple(args.id_not_in),
                tenant_id_in=_uuid_tuple(args.tenant_id_in),
                user_id_in=_uuid_tuple(args.user_id_in),
                provider_in=tuple(args.provider_in) if args.provider_in is not None else None,
                provider_not_in=tuple(args.provider_not_in) if args.provider_not_in is not None else None,
                credential_type_in=(
                    tuple(item.value for item in args.credential_type_in)
                    if args.credential_type_in is not None
                    else None
                ),
                name_icontains=args.name_icontains,
                is_default=args.is_default,
                expires_at_gt=args.expires_at_gt,
                expires_at_lt=args.expires_at_lt,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerBuiltinToolProviderSearchResponse(
            items=[InnerBuiltinToolProviderResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/tool-builtin-providers")
class InnerV1ToolProviderCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_create_tool_builtin_provider")
    @inner_api_ns.expect(inner_api_ns.models[InnerBuiltinToolProviderCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerBuiltinToolProviderResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting tool provider record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerBuiltinToolProviderCreatePayload)
    def post(self, args: InnerBuiltinToolProviderCreatePayload):
        try:
            record = application_services().inner_credentials.create_tool_provider(
                InnerBuiltinToolProviderCreateInput(
                    id=str(args.id) if args.id is not None else None,
                    name=args.name,
                    tenant_id=str(args.tenant_id),
                    user_id=str(args.user_id),
                    provider=args.provider,
                    encrypted_credentials=args.encrypted_credentials,
                    is_default=args.is_default,
                    credential_type=args.credential_type.value,
                    expires_at=args.expires_at,
                )
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerBuiltinToolProviderResponse.from_record(record).model_dump(mode="json"), HTTPStatus.CREATED


@inner_api_ns.route("/v1/tool-builtin-providers:batchCreate")
class InnerV1ToolProviderBatchCreate(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_create_tool_builtin_providers")
    @inner_api_ns.expect(inner_api_ns.models[InnerBuiltinToolProviderBatchCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created", inner_api_ns.models[InnerBuiltinToolProviderListResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting tool provider record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerBuiltinToolProviderBatchCreatePayload)
    def post(self, args: InnerBuiltinToolProviderBatchCreatePayload):
        try:
            records = application_services().inner_credentials.batch_create_tool_providers(
                [
                    InnerBuiltinToolProviderCreateInput(
                        id=str(item.id) if item.id is not None else None,
                        name=item.name,
                        tenant_id=str(item.tenant_id),
                        user_id=str(item.user_id),
                        provider=item.provider,
                        encrypted_credentials=item.encrypted_credentials,
                        is_default=item.is_default,
                        credential_type=item.credential_type.value,
                        expires_at=item.expires_at,
                    )
                    for item in args.items
                ]
            )
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return (
            InnerBuiltinToolProviderListResponse(
                items=[InnerBuiltinToolProviderResponse.from_record(item) for item in records],
            ).model_dump(mode="json"),
            HTTPStatus.CREATED,
        )


@inner_api_ns.route("/v1/tool-builtin-providers/<uuid:provider_id>")
class InnerV1ToolProviderDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_tool_builtin_provider")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerBuiltinToolProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Tool provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, provider_id: UUID):
        record = application_services().inner_credentials.get_tool_provider(str(provider_id))
        if record is None:
            return SimpleMessageResponse(message="tool provider not found").model_dump(
                mode="json"
            ), HTTPStatus.NOT_FOUND
        return InnerBuiltinToolProviderResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_tool_builtin_provider")
    @inner_api_ns.expect(inner_api_ns.models[InnerBuiltinToolProviderUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerBuiltinToolProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Conflicting tool provider record", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Tool provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerBuiltinToolProviderUpdatePayload)
    def patch(self, args: InnerBuiltinToolProviderUpdatePayload, provider_id: UUID):
        try:
            record = application_services().inner_credentials.update_tool_provider(
                str(provider_id),
                InnerBuiltinToolProviderUpdateInput(
                    name=args.name,
                    encrypted_credentials=args.encrypted_credentials,
                    is_default=args.is_default,
                    credential_type=args.credential_type.value if args.credential_type is not None else None,
                    expires_at=args.expires_at,
                ),
            )
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerBuiltinToolProviderResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_tool_builtin_provider")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Tool provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, provider_id: UUID):
        try:
            application_services().inner_credentials.delete_tool_provider(str(provider_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/tool-builtin-providers:batchDelete")
class InnerV1ToolProviderBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_tool_builtin_providers")
    @inner_api_ns.expect(inner_api_ns.models[InnerScopedBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerScopedBatchDeletePayload)
    def post(self, args: InnerScopedBatchDeletePayload):
        try:
            deleted = application_services().inner_credentials.batch_delete_tool_providers(
                ids=[str(i) for i in args.ids],
                tenant_id=str(args.tenant_id) if args.tenant_id is not None else None,
            )
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


@inner_api_ns.route("/v1/tool-builtin-providers/<uuid:provider_id>:setDefault")
class InnerV1ToolProviderSetDefault(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_set_default_tool_builtin_provider")
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerBuiltinToolProviderResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Invalid credential type", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Tool provider not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def post(self, provider_id: UUID):
        try:
            record = application_services().inner_credentials.set_default_tool_provider(str(provider_id))
        except InnerCredentialNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerCredentialValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBuiltinToolProviderResponse.from_record(record).model_dump(mode="json")
