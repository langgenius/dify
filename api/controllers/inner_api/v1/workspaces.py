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
    InnerBatchDeleteResponse,
    InnerBatchGetByIdsPayload,
    InnerMemberResourceTransferPayload,
    InnerMemberResourceTransferResponse,
    InnerWorkspaceListResponse,
    InnerWorkspaceMemberAddPayload,
    InnerWorkspaceMemberBatchDeletePayload,
    InnerWorkspaceMemberResponse,
    InnerWorkspaceMemberSearchPayload,
    InnerWorkspaceMemberSearchResponse,
    InnerWorkspaceMemberUpdatePayload,
    InnerWorkspaceOwnershipTransferPayload,
    InnerWorkspaceOwnershipTransferResponse,
    InnerWorkspaceResponse,
    InnerWorkspaceSearchPayload,
    InnerWorkspaceSearchResponse,
    InnerWorkspaceUpdatePayload,
)
from controllers.inner_api.wraps import inner_api_only
from extensions.ext_application_services import application_services
from services.workspace.inner_command_service import (
    InnerWorkspaceMemberAddInput,
    InnerWorkspaceMemberBatchDeleteInput,
    InnerWorkspaceMemberConflictError,
    InnerWorkspaceMemberNotFoundError,
    InnerWorkspaceMemberUpdateInput,
    InnerWorkspaceNotFoundError,
    InnerWorkspaceOwnershipTransferInput,
    InnerWorkspaceUpdateInput,
    InnerWorkspaceValidationError,
)
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberSearchParams,
    InnerWorkspaceSearchParams,
)

register_schema_models(
    inner_api_ns,
    InnerWorkspaceSearchPayload,
    InnerWorkspaceUpdatePayload,
    InnerWorkspaceMemberSearchPayload,
    InnerWorkspaceMemberAddPayload,
    InnerWorkspaceMemberUpdatePayload,
    InnerWorkspaceMemberBatchDeletePayload,
    InnerWorkspaceOwnershipTransferPayload,
    InnerMemberResourceTransferPayload,
    InnerBatchGetByIdsPayload,
)
register_response_schema_models(
    inner_api_ns,
    InnerWorkspaceResponse,
    InnerWorkspaceSearchResponse,
    InnerWorkspaceListResponse,
    InnerWorkspaceMemberResponse,
    InnerWorkspaceMemberSearchResponse,
    InnerBatchDeleteResponse,
    InnerWorkspaceOwnershipTransferResponse,
    InnerMemberResourceTransferResponse,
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


@inner_api_ns.route("/v1/workspaces:batchGet")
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
        records = application_services().workspaces.inner_queries.batch_get_workspaces([str(item) for item in args.ids])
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

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_workspace")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerWorkspaceResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerWorkspaceUpdatePayload)
    def patch(self, args: InnerWorkspaceUpdatePayload, workspace_id: UUID):
        """Partially update a workspace's name or status."""
        try:
            record = application_services().workspaces.inner_commands.update_workspace(
                str(workspace_id),
                InnerWorkspaceUpdateInput(
                    name=args.name,
                    status=args.status.value if args.status is not None else None,
                ),
            )
        except InnerWorkspaceNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return InnerWorkspaceResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_workspace")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, workspace_id: UUID):
        """Atomically delete a workspace and all of its membership rows."""
        try:
            application_services().workspaces.inner_commands.delete_workspace(str(workspace_id))
        except InnerWorkspaceNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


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


@inner_api_ns.route("/v1/workspace-members")
class InnerV1WorkspaceMemberCollection(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_add_workspace_member")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceMemberAddPayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Success", inner_api_ns.models[InnerWorkspaceMemberResponse.__name__])
    @model_validate(InnerWorkspaceMemberAddPayload)
    def post(self, args: InnerWorkspaceMemberAddPayload):
        """Idempotently add a member to a workspace."""
        record = application_services().workspaces.inner_commands.add_member(
            InnerWorkspaceMemberAddInput(
                workspace_id=str(args.workspace_id),
                account_id=str(args.account_id),
                role=args.role.value,
                current=args.current,
                invited_by=str(args.invited_by) if args.invited_by is not None else None,
            )
        )
        return InnerWorkspaceMemberResponse.from_record(record).model_dump(mode="json")


@inner_api_ns.route("/v1/workspace-members/<uuid:join_id>")
class InnerV1WorkspaceMemberDetail(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_update_workspace_member")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceMemberUpdatePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Updated", inner_api_ns.models[InnerWorkspaceMemberResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace member not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.CONFLICT, "Role changed concurrently", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerWorkspaceMemberUpdatePayload)
    def patch(self, args: InnerWorkspaceMemberUpdatePayload, join_id: UUID):
        """Update a workspace member's role or current flag with optional CAS check."""
        try:
            record = application_services().workspaces.inner_commands.update_member(
                str(join_id),
                InnerWorkspaceMemberUpdateInput(
                    role=args.role.value if args.role is not None else None,
                    current=args.current,
                    expected_role=args.expected_role.value if args.expected_role is not None else None,
                ),
            )
        except InnerWorkspaceMemberNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerWorkspaceMemberConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT
        return InnerWorkspaceMemberResponse.from_record(record).model_dump(mode="json")

    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_delete_workspace_member")
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace member not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    def delete(self, join_id: UUID):
        """Delete a single workspace membership row by join ID."""
        try:
            application_services().workspaces.inner_commands.delete_member(str(join_id))
        except InnerWorkspaceMemberNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        return SimpleMessageResponse(message="success").model_dump(mode="json")


@inner_api_ns.route("/v1/workspace-members:batchDelete")
class InnerV1WorkspaceMemberBatchDelete(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_batch_delete_workspace_members")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceMemberBatchDeletePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Deleted", inner_api_ns.models[InnerBatchDeleteResponse.__name__])
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Missing required scope", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerWorkspaceMemberBatchDeletePayload)
    def post(self, args: InnerWorkspaceMemberBatchDeletePayload):
        """Delete workspace memberships matching constrained scope criteria."""
        try:
            deleted = application_services().workspaces.inner_commands.batch_delete_members(
                InnerWorkspaceMemberBatchDeleteInput(
                    workspace_id=str(args.workspace_id) if args.workspace_id is not None else None,
                    account_id=str(args.account_id) if args.account_id is not None else None,
                    join_ids=tuple(str(item) for item in args.join_ids),
                    role_neq=args.role_neq.value if args.role_neq is not None else None,
                )
            )
        except InnerWorkspaceValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        return InnerBatchDeleteResponse(deleted=deleted).model_dump(mode="json")


@inner_api_ns.route("/v1/workspaces/<uuid:workspace_id>/ownership:transfer")
class InnerV1WorkspaceOwnershipTransfer(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_transfer_workspace_ownership")
    @inner_api_ns.expect(inner_api_ns.models[InnerWorkspaceOwnershipTransferPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Transferred", inner_api_ns.models[InnerWorkspaceOwnershipTransferResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.BAD_REQUEST, "Invalid transfer request", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Target member not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(HTTPStatus.CONFLICT, "Owner conflict", inner_api_ns.models[SimpleMessageResponse.__name__])
    @model_validate(InnerWorkspaceOwnershipTransferPayload)
    def post(self, args: InnerWorkspaceOwnershipTransferPayload, workspace_id: UUID):
        """Atomically transfer workspace ownership between two existing members."""
        try:
            former_owner, new_owner = application_services().workspaces.inner_commands.transfer_ownership(
                InnerWorkspaceOwnershipTransferInput(
                    workspace_id=str(workspace_id),
                    from_account_id=str(args.from_account_id),
                    to_account_id=str(args.to_account_id),
                    from_new_role=args.from_new_role.value,
                )
            )
        except InnerWorkspaceValidationError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.BAD_REQUEST
        except InnerWorkspaceMemberNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND
        except InnerWorkspaceMemberConflictError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.CONFLICT

        return InnerWorkspaceOwnershipTransferResponse(
            former_owner=InnerWorkspaceMemberResponse.from_record(former_owner),
            new_owner=InnerWorkspaceMemberResponse.from_record(new_owner),
        ).model_dump(mode="json")


@inner_api_ns.route("/v1/workspaces/<uuid:workspace_id>/members/<uuid:account_id>:transferResources")
class InnerV1WorkspaceMemberTransferResources(Resource):
    @setup_required
    @inner_api_only
    @inner_api_ns.doc("inner_v1_transfer_member_resources")
    @inner_api_ns.expect(inner_api_ns.models[InnerMemberResourceTransferPayload.__name__])
    @inner_api_ns.response(
        HTTPStatus.OK, "Transferred", inner_api_ns.models[InnerMemberResourceTransferResponse.__name__]
    )
    @inner_api_ns.response(
        HTTPStatus.NOT_FOUND, "Workspace owner not found", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @model_validate(InnerMemberResourceTransferPayload)
    def post(self, args: InnerMemberResourceTransferPayload, workspace_id: UUID, account_id: UUID):
        """Atomically reassign workspace-scoped resources owned by a departing member."""
        try:
            result = application_services().workspaces.inner_commands.transfer_member_resources(
                workspace_id=str(workspace_id),
                member_account_id=str(account_id),
                target_account_id=str(args.target_account_id) if args.target_account_id is not None else None,
            )
        except InnerWorkspaceMemberNotFoundError as exc:
            return SimpleMessageResponse(message=str(exc)).model_dump(mode="json"), HTTPStatus.NOT_FOUND

        return InnerMemberResourceTransferResponse.from_result(result).model_dump(mode="json")
