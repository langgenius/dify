from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Literal, NoReturn
from urllib import parse
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, Field, field_validator
from werkzeug.exceptions import Forbidden, NotFound

from configs import dify_config
from controllers.common.errors import ForbiddenError
from controllers.common.fields import SimpleResultDataResponse, SimpleResultResponse, VerificationTokenResponse
from controllers.common.rbac import rbac_language
from controllers.common.schema import (
    query_params_from_model,
    register_enum_models,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.auth.error import (
    CannotTransferOwnerToSelfError,
    EmailCodeError,
    InvalidEmailError,
    InvalidTokenError,
    MemberNotInTenantError,
    NotOwnerError,
    OwnerTransferLimitError,
    OwnerTransferRateLimitExceededError,
)
from controllers.console.error import EmailSendIpLimitError, SeatsLimitExceeded, WorkspaceMembersLimitExceeded
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace.error import (
    InvalidMemberRoleError,
    MemberCannotOperateSelfError,
    MemberNotFoundError,
    MemberRoleAlreadyAssignedError,
    PendingInvitationNotFoundError,
)
from controllers.console.workspace.rbac.schemas import _AccessControlLanguageQuery
from enums.account import TenantAccountJoinStatus, TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.member_fields import AccountWithRoleListResponse, AccountWithRoleResponse
from libs.external_api import error_responses
from libs.helper import EmailStr, dump_response, extract_remote_ip
from machinery.context import RequestContext
from services.account_errors import AccountNotFoundError
from services.errors import workspace as workspace_errors
from services.errors.base import NoPermissionError
from services.errors.workspace import (
    InvalidWorkspaceMemberRoleError,
    WorkspaceApplicationError,
    WorkspaceInvitationQuotaError,
)


class MemberListQuery(_AccessControlLanguageQuery):
    page: int | None = Field(default=None, ge=1, le=2**31 - 1)
    limit: int | None = Field(default=None, ge=1, le=100)
    keyword: str | None = Field(default=None, max_length=255)


class WorkspaceMemberListItemResponse(AccountWithRoleResponse):
    member_status: TenantAccountJoinStatus = Field(
        description="Seat availability in this workspace, not account status."
    )


class WorkspaceMemberListResponse(ResponseModel):
    accounts: list[WorkspaceMemberListItemResponse]
    total: int | None = None
    pending_total: int | None = None


class MemberInvitePayload(BaseModel):
    emails: list[EmailStr] = Field(min_length=1)
    role: str
    language: str | None = None

    @field_validator("emails")
    @classmethod
    def normalize_emails(cls, emails: list[str]) -> list[str]:
        return list(dict.fromkeys(email.lower() for email in emails))


class PendingInvitationRevokePayload(BaseModel):
    email: EmailStr


class MemberRoleUpdatePayload(BaseModel):
    role: str


class MemberRemovalQuery(BaseModel):
    keep_as_platform_contact: bool = Field(
        default=False,
        description="Keep the member as a Platform Contact after removal. Ignored when im_centrally_managed is false.",
    )


class OwnerTransferEmailPayload(BaseModel):
    language: str | None = None


class OwnerTransferCheckPayload(BaseModel):
    code: str
    token: str


class OwnerTransferPayload(BaseModel):
    token: str


class PendingWorkspaceInvitationResponse(ResponseModel):
    email: str
    role: TenantAccountRole
    expires_at: datetime


class PendingWorkspaceInvitationListResponse(ResponseModel):
    invitations: list[PendingWorkspaceInvitationResponse]


class MemberInviteSuccessResponse(ResponseModel):
    status: Literal["success"]
    email: str
    url: str


class MemberInviteAlreadyMemberResponse(ResponseModel):
    status: Literal["already_member"]
    email: str
    message: str


class MemberInviteFailedResponse(ResponseModel):
    status: Literal["failed"]
    email: str
    message: str


MemberInviteResultResponse = Annotated[
    MemberInviteSuccessResponse | MemberInviteAlreadyMemberResponse | MemberInviteFailedResponse,
    Field(discriminator="status"),
]


class MemberActionResponse(ResponseModel):
    result: str
    tenant_id: str


class MemberInviteResponse(ResponseModel):
    result: Literal["success"]
    invitation_results: list[MemberInviteResultResponse]
    tenant_id: str


class MemberInviteErrorResponse(ResponseModel):
    code: Literal["invalid_param", "invalid_role", "limit_exceeded"]
    message: str
    status: Literal[400]


register_enum_models(console_ns, TenantAccountJoinStatus, TenantAccountRole)
register_schema_models(
    console_ns,
    MemberInvitePayload,
    PendingInvitationRevokePayload,
    MemberRoleUpdatePayload,
    OwnerTransferEmailPayload,
    OwnerTransferCheckPayload,
    OwnerTransferPayload,
)
register_response_schema_models(
    console_ns,
    AccountWithRoleResponse,
    AccountWithRoleListResponse,
    WorkspaceMemberListItemResponse,
    WorkspaceMemberListResponse,
    MemberActionResponse,
    PendingWorkspaceInvitationListResponse,
    PendingWorkspaceInvitationResponse,
    MemberInviteErrorResponse,
    MemberInviteResponse,
    MemberInviteSuccessResponse,
    MemberInviteAlreadyMemberResponse,
    MemberInviteFailedResponse,
    SimpleResultDataResponse,
    SimpleResultResponse,
    VerificationTokenResponse,
)


@console_ns.route("/workspaces/current/members")
class MemberListApi(Resource):
    """List all members of current tenant."""

    @console_ns.doc(params=query_params_from_model(MemberListQuery))
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[WorkspaceMemberListResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        """Return the admitted workspace roster or a bounded search page with distinct account and seat status."""
        queries = application_services().workspaces.member_queries
        total = pending_total = None
        query = MemberListQuery.model_validate({**request.args.to_dict(), "language": rbac_language()})
        if query.page is not None or query.limit is not None or query.keyword is not None:
            members, total, pending_total = queries.list_current_page(
                request_context,
                page=query.page or 1,
                limit=query.limit or 50,
                keyword=(query.keyword or "").strip(),
                language=query.language,
            )
        else:
            members = queries.list_current(request_context, language=query.language)
        serialized_members = [
            {
                "id": member.id,
                "name": member.name,
                "email": member.email,
                "avatar": member.avatar,
                "last_login_at": member.last_login_at,
                "last_active_at": member.last_active_at,
                "created_at": member.created_at,
                "role": member.role,
                "roles": [{"id": role.id, "name": role.name} for role in member.roles],
                "status": member.status,
                "member_status": member.member_status,
            }
            for member in members
        ]
        if total is not None:
            return dump_response(
                WorkspaceMemberListResponse,
                {"accounts": serialized_members, "total": total, "pending_total": pending_total},
            ), HTTPStatus.OK
        return dump_response(
            WorkspaceMemberListResponse, {"accounts": serialized_members}, include={"accounts"}
        ), HTTPStatus.OK


@console_ns.route("/workspaces/<uuid:workspace_id>/members/pending-invitations")
class PendingWorkspaceInvitationListApi(Resource):
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[PendingWorkspaceInvitationListResponse.__name__])
    @error_responses(ForbiddenError)
    @console_account_admission()
    def get(self, request_context: RequestContext, workspace_id: UUID):
        """List pending invitations for the active workspace."""
        if str(workspace_id) != request_context.active_workspace_id:
            raise ForbiddenError()
        try:
            invitations = application_services().workspaces.invitations.list_pending(request_context)
        except NoPermissionError as error:
            raise ForbiddenError() from error
        return dump_response(
            PendingWorkspaceInvitationListResponse,
            {
                "invitations": [
                    {"email": invitation.email, "role": invitation.role, "expires_at": invitation.expires_at}
                    for invitation in invitations
                ]
            },
        ), HTTPStatus.OK


@console_ns.route("/workspaces/<uuid:workspace_id>/members/pending-invitations/revoke")
class PendingWorkspaceInvitationRevokeApi(Resource):
    @console_ns.expect(console_ns.models[PendingInvitationRevokePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @error_responses(ForbiddenError, PendingInvitationNotFoundError)
    @console_account_admission()
    def post(self, request_context: RequestContext, workspace_id: UUID):
        """Revoke an email's invitation: links stop working, a pending member is removed, the seat is freed."""
        if str(workspace_id) != request_context.active_workspace_id:
            raise ForbiddenError()
        args = PendingInvitationRevokePayload.model_validate(console_ns.payload or {})
        try:
            application_services().workspaces.invitations.revoke_pending(request_context, args.email)
        except NoPermissionError as error:
            raise ForbiddenError() from error
        except workspace_errors.PendingInvitationNotFoundError as error:
            raise PendingInvitationNotFoundError() from error
        return dump_response(SimpleResultResponse, {"result": "success"}), HTTPStatus.OK


@console_ns.route("/workspaces/current/members/invite-email")
class MemberInviteEmailApi(Resource):
    """Invite a new member by email."""

    @error_responses(InvalidMemberRoleError, SeatsLimitExceeded, WorkspaceMembersLimitExceeded)
    @console_ns.expect(console_ns.models[MemberInvitePayload.__name__])
    @console_ns.response(HTTPStatus.CREATED, "Success", console_ns.models[MemberInviteResponse.__name__])
    @console_ns.response(
        HTTPStatus.BAD_REQUEST,
        "Invalid email, role, or workspace member limit exceeded",
        console_ns.models[MemberInviteErrorResponse.__name__],
    )
    @console_account_admission()
    def post(self, request_context: RequestContext):
        args = MemberInvitePayload.model_validate(console_ns.payload or {})
        try:
            results = application_services().workspaces.invitations.invite_many(
                request_context,
                emails=args.emails,
                language=args.language,
                role=args.role,
            )
        except InvalidWorkspaceMemberRoleError:
            raise InvalidMemberRoleError() from None
        except NoPermissionError as error:
            raise Forbidden(str(error)) from error
        except WorkspaceInvitationQuotaError as error:
            if error.seats:
                raise SeatsLimitExceeded() from error
            raise WorkspaceMembersLimitExceeded() from error
        serialized: list[MemberInviteResultResponse] = []
        for result in results:
            if result.status == "success":
                email = parse.quote(result.email)
                serialized.append(
                    MemberInviteSuccessResponse(
                        status="success",
                        email=result.email,
                        url=f"{dify_config.CONSOLE_WEB_URL}/activate?email={email}&token={result.token}",
                    )
                )
            elif result.status == "already_member":
                serialized.append(
                    MemberInviteAlreadyMemberResponse(
                        status="already_member", email=result.email, message=result.message or ""
                    )
                )
            else:
                serialized.append(
                    MemberInviteFailedResponse(status="failed", email=result.email, message=result.message or "")
                )
        return dump_response(
            MemberInviteResponse,
            {"result": "success", "invitation_results": serialized, "tenant_id": request_context.active_workspace_id},
        ), HTTPStatus.CREATED


@console_ns.route("/workspaces/current/members/<uuid:member_id>")
class MemberCancelInviteApi(Resource):
    """Remove a member from the current workspace."""

    @console_ns.doc(params=query_params_from_model(MemberRemovalQuery))
    @error_responses(ForbiddenError, MemberCannotOperateSelfError, MemberNotFoundError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[MemberActionResponse.__name__])
    @console_account_admission()
    def delete(self, request_context: RequestContext, member_id: UUID):
        """Remove a managed member and apply the requested Contact retention on success."""
        query = MemberRemovalQuery.model_validate(request.args.to_dict(flat=True))
        try:
            application_services().workspaces.members.remove(
                request_context.active_workspace_id,
                str(member_id),
                request_context.account_id,
                keep_as_platform_contact=query.keep_as_platform_contact,
            )
        except (WorkspaceApplicationError, AccountNotFoundError, NoPermissionError) as error:
            _raise_member_mutation_error(error)

        return MemberActionResponse(
            result="success",
            tenant_id=request_context.active_workspace_id,
        ).model_dump(mode="json"), HTTPStatus.OK


@console_ns.route("/workspaces/current/members/<uuid:member_id>/update-role")
class MemberUpdateRoleApi(Resource):
    """Update member role."""

    @error_responses(
        ForbiddenError,
        InvalidMemberRoleError,
        MemberCannotOperateSelfError,
        MemberNotFoundError,
        MemberRoleAlreadyAssignedError,
    )
    @console_ns.expect(console_ns.models[MemberRoleUpdatePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission()
    def put(self, request_context: RequestContext, member_id: UUID):
        payload = console_ns.payload or {}
        args = MemberRoleUpdatePayload.model_validate(payload)
        try:
            application_services().workspaces.members.update_role(
                request_context.active_workspace_id, str(member_id), args.role, request_context.account_id
            )
        except (WorkspaceApplicationError, AccountNotFoundError, NoPermissionError) as error:
            _raise_member_mutation_error(error)

        return SimpleResultResponse(result="success").model_dump(mode="json")


@console_ns.route("/workspaces/current/dataset-operators")
class DatasetOperatorMemberListApi(Resource):
    """List all members of current tenant."""

    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountWithRoleListResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        members = application_services().workspaces.member_queries.list_members(
            request_context.active_workspace_id, dataset_operators_only=True
        )
        return dump_response(AccountWithRoleListResponse, {"accounts": members}), HTTPStatus.OK


@console_ns.route("/workspaces/current/members/send-owner-transfer-confirm-email")
class SendOwnerTransferEmailApi(Resource):
    """Send owner transfer email."""

    @error_responses(EmailSendIpLimitError, NotOwnerError, OwnerTransferRateLimitExceededError)
    @console_ns.expect(console_ns.models[OwnerTransferEmailPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultDataResponse.__name__])
    @console_account_admission(require_owner_transfer_enabled=True)
    def post(self, request_context: RequestContext):
        args = OwnerTransferEmailPayload.model_validate(console_ns.payload or {})
        try:
            token = application_services().workspaces.owner_transfer.send_code(
                request_context,
                ip_address=extract_remote_ip(request),
                language=args.language,
            )
        except (WorkspaceApplicationError, AccountNotFoundError, NoPermissionError) as error:
            _raise_owner_transfer_error(error)
        return SimpleResultDataResponse(result="success", data=token).model_dump(mode="json")


@console_ns.route("/workspaces/current/members/owner-transfer-check")
class OwnerTransferCheckApi(Resource):
    @error_responses(EmailCodeError, InvalidEmailError, InvalidTokenError, NotOwnerError, OwnerTransferLimitError)
    @console_ns.expect(console_ns.models[OwnerTransferCheckPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[VerificationTokenResponse.__name__])
    @console_account_admission(require_owner_transfer_enabled=True)
    def post(self, request_context: RequestContext):
        args = OwnerTransferCheckPayload.model_validate(console_ns.payload or {})
        try:
            email, token = application_services().workspaces.owner_transfer.verify_code(
                request_context, token=args.token, code=args.code
            )
        except (WorkspaceApplicationError, AccountNotFoundError, NoPermissionError) as error:
            _raise_owner_transfer_error(error)
        return VerificationTokenResponse(is_valid=True, email=email, token=token).model_dump(mode="json")


@console_ns.route("/workspaces/current/members/<uuid:member_id>/owner-transfer")
class OwnerTransfer(Resource):
    @error_responses(
        CannotTransferOwnerToSelfError, InvalidEmailError, InvalidTokenError, MemberNotInTenantError, NotOwnerError
    )
    @console_ns.expect(console_ns.models[OwnerTransferPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(require_owner_transfer_enabled=True)
    def post(self, request_context: RequestContext, member_id: UUID):
        args = OwnerTransferPayload.model_validate(console_ns.payload or {})
        try:
            application_services().workspaces.owner_transfer.transfer(
                request_context, member_id=str(member_id), token=args.token
            )
        except (WorkspaceApplicationError, AccountNotFoundError, NoPermissionError) as error:
            _raise_owner_transfer_error(error)
        return SimpleResultResponse(result="success").model_dump(mode="json")


def _raise_member_mutation_error(
    error: WorkspaceApplicationError | AccountNotFoundError | NoPermissionError,
) -> NoReturn:
    if isinstance(error, (AccountNotFoundError, workspace_errors.WorkspaceNotFoundError)):
        raise NotFound() from error
    if isinstance(error, InvalidWorkspaceMemberRoleError):
        raise InvalidMemberRoleError() from error
    if isinstance(error, workspace_errors.CannotOperateSelfError):
        raise MemberCannotOperateSelfError(str(error)) from error
    if isinstance(error, NoPermissionError):
        raise ForbiddenError(str(error)) from error
    if isinstance(error, workspace_errors.MemberNotInTenantError):
        raise MemberNotFoundError(str(error)) from error
    if isinstance(error, workspace_errors.RoleAlreadyAssignedError):
        raise MemberRoleAlreadyAssignedError(str(error)) from error
    raise error


def _raise_owner_transfer_error(
    error: WorkspaceApplicationError | AccountNotFoundError | NoPermissionError,
) -> NoReturn:
    if isinstance(error, NoPermissionError):
        raise NotOwnerError() from error
    if isinstance(error, (AccountNotFoundError, workspace_errors.WorkspaceNotFoundError)):
        raise NotFound() from error
    if isinstance(error, workspace_errors.OwnerTransferSendIPLimitedError):
        raise EmailSendIpLimitError() from error
    if isinstance(error, workspace_errors.OwnerTransferSendRateLimitError):
        raise OwnerTransferRateLimitExceededError(error.retry_after_minutes) from error
    if isinstance(error, workspace_errors.OwnerTransferVerificationLimitError):
        raise OwnerTransferLimitError() from error
    if isinstance(error, workspace_errors.InvalidOwnerTransferTokenError):
        raise InvalidTokenError() from error
    if isinstance(error, workspace_errors.InvalidOwnerTransferEmailError):
        raise InvalidEmailError() from error
    if isinstance(error, workspace_errors.InvalidOwnerTransferCodeError):
        raise EmailCodeError() from error
    if isinstance(error, workspace_errors.CannotOperateSelfError):
        raise CannotTransferOwnerToSelfError() from error
    if isinstance(error, workspace_errors.MemberNotInTenantError):
        raise MemberNotInTenantError() from error
    raise error
