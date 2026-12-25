"""Generic inner API v1 read endpoints for accounts."""

from __future__ import annotations

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.schemas import (
    InnerAccountListResponse,
    InnerAccountResponse,
    InnerAccountSearchPayload,
    InnerAccountSearchResponse,
    InnerBatchGetByIdsPayload,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.account.inner_query_service import InnerAccountSearchParams

register_schema_models(inner_api_ns, InnerAccountSearchPayload, InnerBatchGetByIdsPayload)
register_response_schema_models(
    inner_api_ns,
    InnerAccountResponse,
    InnerAccountSearchResponse,
    InnerAccountListResponse,
    SimpleMessageResponse,
)


def _uuid_tuple(values: list[UUID] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(str(item) for item in values)


@inner_api_ns.route("/v1/accounts:search")
class InnerV1AccountSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_accounts")
    @inner_api_ns.expect(inner_api_ns.models[InnerAccountSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAccountSearchResponse.__name__])
    @model_validate(InnerAccountSearchPayload)
    def post(self, args: InnerAccountSearchPayload):
        """Search accounts with generic filters, sorting, and offset pagination.

        Preconditions:
            Caller is authenticated with the inner API key and passes a validated payload.
        Postconditions:
            Returns matching accounts without password credentials.
        """
        result = application_services().accounts.inner_queries.search(
            InnerAccountSearchParams(
                id_in=_uuid_tuple(args.id_in),
                id_not_in=_uuid_tuple(args.id_not_in),
                email=args.email,
                email_match=args.email_match,
                email_icontains=args.email_icontains,
                name_icontains=args.name_icontains,
                keyword=args.keyword,
                status=args.status,
                workspace_id=str(args.workspace_id) if args.workspace_id is not None else None,
                sort_by=args.sort_by,
                sort_order=args.sort_order,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerAccountSearchResponse(
            items=[InnerAccountResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/accounts:batch-get")
class InnerV1AccountBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_accounts")
    @inner_api_ns.expect(inner_api_ns.models[InnerBatchGetByIdsPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAccountListResponse.__name__])
    @model_validate(InnerBatchGetByIdsPayload)
    def post(self, args: InnerBatchGetByIdsPayload):
        """Batch-fetch accounts by UUID list.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns existing matching accounts without password credentials.
        """
        records = application_services().accounts.inner_queries.batch_get([str(item) for item in args.ids])
        return InnerAccountListResponse(
            items=[InnerAccountResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/accounts/<uuid:account_id>")
class InnerV1AccountDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_account")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerAccountResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Account not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, account_id: UUID):
        """Fetch a single account by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the account projection or 404 when absent.
        """
        record = application_services().accounts.inner_queries.get(str(account_id))
        if record is None:
            return SimpleMessageResponse(message="account not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerAccountResponse.from_record(record).model_dump(mode="json")
