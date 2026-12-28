"""Console routes for who may use an Agent Knowledge Base and which outside channels may read it."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KnowledgeFSAccessDeniedHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSSpaceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the dataset upgrade, which writes members and channels through the same records.
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSExternalAccessResponse,
    KnowledgeFSMembersReplacePayload,
    KnowledgeFSPermissionListResponse,
)
from services.knowledge_fs.space_members.contracts import ExternalAccessChange, MemberGrant
from services.knowledge_fs.space_members.errors import SpaceMembersRequestInvalidError

register_schema_models(console_ns, KnowledgeFSExternalAccessPayload, KnowledgeFSMembersReplacePayload)
register_response_schema_models(console_ns, KnowledgeFSExternalAccessResponse, KnowledgeFSPermissionListResponse)


@contextmanager
def _member_errors() -> Generator[None]:
    try:
        with knowledge_fs_space_call_errors():
            yield
    except SpaceMembersRequestInvalidError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/permissions")
class KnowledgeFSSpacePermissionsApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base permissions",
        console_ns.models[KnowledgeFSPermissionListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _member_errors():
            permissions = application_services().knowledge_fs.space_members.list_permissions(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
            )
        return dump_response(KnowledgeFSPermissionListResponse, {"data": permissions})


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/members")
class KnowledgeFSSpaceMembersApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSMembersReplacePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base members replaced",
        console_ns.models[KnowledgeFSPermissionListResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSMembersReplacePayload)
    def put(self, payload: KnowledgeFSMembersReplacePayload, request_context: RequestContext, control_space_id: str):
        with _member_errors():
            permissions = application_services().knowledge_fs.space_members.replace_members(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
                members=tuple(
                    MemberGrant(account_id=member.account_id, role=member.role) for member in payload.members
                ),
            )
        return dump_response(KnowledgeFSPermissionListResponse, {"data": permissions})


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/external-access")
class KnowledgeFSSpaceExternalAccessApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base external access",
        console_ns.models[KnowledgeFSExternalAccessResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _member_errors():
            access = application_services().knowledge_fs.space_members.get_external_access(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
            )
        return dump_response(KnowledgeFSExternalAccessResponse, access)

    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSExternalAccessPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base external access updated",
        console_ns.models[KnowledgeFSExternalAccessResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSExternalAccessPayload)
    def put(self, payload: KnowledgeFSExternalAccessPayload, request_context: RequestContext, control_space_id: str):
        with _member_errors():
            access = application_services().knowledge_fs.space_members.update_external_access(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
                change=ExternalAccessChange(
                    service_api_enabled=payload.service_api_enabled,
                    agent_enabled=payload.agent_enabled,
                    workflow_enabled=payload.workflow_enabled,
                    mcp_enabled=payload.mcp_enabled,
                    personal_agent_enabled=payload.personal_agent_enabled,
                ),
            )
        return dump_response(KnowledgeFSExternalAccessResponse, access)
