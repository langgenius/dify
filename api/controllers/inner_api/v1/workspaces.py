"""Generic inner API v1 read endpoints for workspaces and workspace members."""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.v1.schemas import (
    InnerBatchGetByIdsPayload,
    InnerWorkspaceListResponse,
    InnerWorkspaceMemberResponse,
    InnerWorkspaceMemberSearchPayload,
    InnerWorkspaceMemberSearchResponse,
    InnerWorkspaceResponse,
    InnerWorkspaceSearchPayload,
    InnerWorkspaceSearchResponse,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberSearchParams,
    InnerWorkspaceSearchParams,
)

register_schema_models(
    inner_api_ns,
    InnerWorkspaceSearchPayload,
    InnerWorkspaceMemberSearchPayload,
    InnerBatchGetByIdsPayload,
)
register_response_schema_models(
    inner_api_ns,
    InnerWorkspaceResponse,
    InnerWorkspaceSearchResponse,
    InnerWorkspaceListResponse,
    InnerWorkspaceMemberResponse,
    InnerWorkspaceMemberSearchResponse,
    SimpleMessageResponse,
)


def _uuid_tuple(values: list[UUID] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(str(item) for item in values)


@inner_api_ns.route("/v1/workspaces:search")
class InnerV1WorkspaceSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_workspaces")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkspaceSearchResponse.__name__])
    @model_validate(InnerWorkspaceSearchPayload)
    def post(self, args: InnerWorkspaceSearchPayload):
        """Search workspaces (tenants) with generic filters, sorting, and pagination.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns matching workspaces without implicit owner joins.
        """
        created_at_gte = (
            datetime.fromtimestamp(args.created_at_gte, tz=UTC).replace(tzinfo=None)
            if args.created_at_gte is not None
            else None
        )
        result = application_services().workspaces.inner_queries.search_workspaces(
            InnerWorkspaceSearchParams(
                id_in=_uuid_tuple(args.id_in),
                name=args.name,
                name_ieq=args.name_ieq,
                name_icontains=args.name_icontains,
                status=args.status,
                created_at_gte=created_at_gte,
                sort_by=args.sort_by,
                sort_order=args.sort_order,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerWorkspaceSearchResponse(
            items=[InnerWorkspaceResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workspaces:batch-get")
class InnerV1WorkspaceBatchGet(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_get_workspaces")
    @inner_api_ns.expect(inner_api_ns.models[InnerBatchGetByIdsPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkspaceListResponse.__name__])
    @model_validate(InnerBatchGetByIdsPayload)
    def post(self, args: InnerBatchGetByIdsPayload):
        """Batch-fetch workspaces by UUID list.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns existing matching workspaces.
        """
        records = application_services().workspaces.inner_queries.batch_get_workspaces(
            [str(item) for item in args.ids]
        )
        return InnerWorkspaceListResponse(
            items=[InnerWorkspaceResponse.from_record(item) for item in records],
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workspaces/<uuid:workspace_id>")
class InnerV1WorkspaceDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_get_workspace")
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkspaceResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def get(self, workspace_id: UUID):
        """Fetch a single workspace by UUID.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns 200 with the workspace projection or 404 when absent.
        """
        record = application_services().workspaces.inner_queries.get_workspace(str(workspace_id))
        if record is None:
            return SimpleMessageResponse(message="workspace not found").model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerWorkspaceResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/workspace-members:search")
class InnerV1WorkspaceMemberSearch(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_search_workspace_members")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceMemberSearchPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkspaceMemberSearchResponse.__name__])
    @model_validate(InnerWorkspaceMemberSearchPayload)
    def post(self, args: InnerWorkspaceMemberSearchPayload):
        """Search workspace memberships with generic filters, sorting, and pagination.

        Preconditions:
            Caller is authenticated with the inner API key.
        Postconditions:
            Returns matching tenant-account join records.
        """
        result = application_services().workspaces.inner_queries.search_members(
            InnerWorkspaceMemberSearchParams(
                workspace_id_in=_uuid_tuple(args.workspace_id_in),
                account_id_in=_uuid_tuple(args.account_id_in),
                role=args.role,
                invited_by=str(args.invited_by) if args.invited_by is not None else None,
                current=args.current,
                sort_by=args.sort_by,
                sort_order=args.sort_order,
                offset=args.offset,
                limit=args.limit,
                include_count=args.include_count,
            )
        )
        return InnerWorkspaceMemberSearchResponse(
            items=[InnerWorkspaceMemberResponse.from_record(item) for item in result.items],
            total=result.total,
            offset=result.offset,
            limit=result.limit,
        ).model_dump(mode="json")
