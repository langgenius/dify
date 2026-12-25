"""Generic inner API v1 endpoints for end users."""

from __future__ import annotations

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.schemas import (
    InnerBatchGetByIdsPayload,
    InnerEndUserGetOrCreatePayload,
    InnerEndUserGetOrCreateResponse,
    InnerEndUserListResponse,
    InnerEndUserResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.app.inner_end_user_service import (
    InnerEndUserAppNotFoundError,
    InnerEndUserGetOrCreateInput,
)

register_schema_models(inner_api_ns, InnerBatchGetByIdsPayload, InnerEndUserGetOrCreatePayload)
register_response_schema_models(
    inner_api_ns,
    InnerEndUserResponse,
    InnerEndUserListResponse,
    InnerEndUserGetOrCreateResponse,
    SimpleMessageResponse,
)


@inner_api_ns.route("/v1/end-users/<uuid:end_user_id>")
class InnerV1EndUserDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_end_user")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerEndUserResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "End user not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, end_user_id: UUID):
        """Fetch a single end user by UUID."""
        record = application_services().apps.inner_end_users.get(str(end_user_id))
        if record is None:
            return SimpleMessageResponse(message="end user not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerEndUserResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/end-users:batchGet")
class InnerV1EndUserBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_end_users")
    @inner_api_ns.expect(inner_api_ns.models[InnerBatchGetByIdsPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerEndUserListResponse.__name__])
    @model_validate(InnerBatchGetByIdsPayload)
    def post(self, args: InnerBatchGetByIdsPayload):
        """Batch-fetch end users by UUID list."""
        records = application_services().apps.inner_end_users.batch_get([str(item) for item in args.ids])
        return InnerEndUserListResponse(
            items=[InnerEndUserResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/end-users:getOrCreate")
class InnerV1EndUserGetOrCreate(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_or_create_end_user")
    @inner_api_ns.expect(inner_api_ns.models[InnerEndUserGetOrCreatePayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Existing end user", inner_api_ns.models[InnerEndUserGetOrCreateResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CREATED, "Created end user", inner_api_ns.models[InnerEndUserGetOrCreateResponse.__name__]
    )
    @inner_api_ns.response(HTTPStatus.NOT_FOUND, "App not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    @model_validate(InnerEndUserGetOrCreatePayload)
    def post(self, args: InnerEndUserGetOrCreatePayload):
        """Atomically find or create an app-scoped end user."""
        try:
            record, created = application_services().apps.inner_end_users.get_or_create(
                InnerEndUserGetOrCreateInput(
                    tenant_id=str(args.tenant_id),
                    app_id=str(args.app_id),
                    type=args.type.value,
                    session_id=args.session_id,
                    name=args.name,
                    external_user_id=args.external_user_id,
                    is_anonymous=args.is_anonymous,
                )
            )
        except InnerEndUserAppNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND

        status = HTTPStatus.CREATED if created else HTTPStatus.OK
        return (
            InnerEndUserGetOrCreateResponse(
                end_user=InnerEndUserResponse.from_record(record),
                created=created,
            ).model_dump(mode="json"),
            status,
        )
