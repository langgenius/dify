"""Console RBAC members endpoints."""

from flask import request
from flask_restx import Resource
from werkzeug.exceptions import Forbidden

from configs import dify_config
from controllers.common.errors import InvalidArgumentError
from controllers.common.rbac import RBACCheck, Workspace, rbac_language
from controllers.common.schema import query_params_from_model
from controllers.console import console_ns
from controllers.console.error import PaidPlanRequiredError
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace.rbac.schemas import (
    _AccessControlLanguageQuery,
    _ReplaceMemberRolesRequest,
    enforce_cloud_paid_plan,
)
from core.rbac import RBACPermission
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.account_errors import AccountNotFoundError
from services.errors.base import NoPermissionError
from services.errors.workspace import (
    CannotOperateSelfError,
    InvalidWorkspaceMemberRoleError,
    MemberNotInTenantError,
    RoleAlreadyAssignedError,
)
from services.rbac import contracts as dto


@console_ns.route("/workspaces/current/rbac/my-permissions")
class RBACMyPermissionsApi(Resource):
    @console_account_admission()
    @console_ns.response(200, "Success", console_ns.models[dto.MyPermissionsResponse.__name__])
    def get(self, context: RequestContext):
        return dump_response(
            dto.MyPermissionsResponse,
            application_services().rbac.members.permissions(
                context.active_workspace_id,
                context.account_id,
                app_id=request.args.get("app_id") or None,
                dataset_id=request.args.get("dataset_id") or None,
                agent_id=request.args.get("agent_id") or None,
                language=rbac_language(),
            ),
        )


@console_ns.route("/workspaces/current/rbac/members/<uuid:member_id>/rbac-roles")
class RBACMemberRolesApi(Resource):
    @console_account_admission()
    @console_ns.doc(params=query_params_from_model(_AccessControlLanguageQuery))
    @console_ns.response(200, "Success", console_ns.models[dto.MemberRolesResponse.__name__])
    def get(self, context: RequestContext, member_id):
        return dump_response(
            dto.MemberRolesResponse,
            application_services().rbac.members.get(context, str(member_id), language=rbac_language()),
        )

    @error_responses(PaidPlanRequiredError)
    @console_account_admission(
        rbac_checks=[
            RBACCheck(
                RBACPermission.WORKSPACE_MEMBER_MANAGE,
                Workspace(),
            )
        ]
    )
    @console_ns.expect(console_ns.models[_ReplaceMemberRolesRequest.__name__])
    @console_ns.response(200, "Success", console_ns.models[dto.MemberRolesResponse.__name__])
    def put(self, context: RequestContext, member_id):
        if dify_config.RBAC_ENABLED:
            enforce_cloud_paid_plan(context.active_workspace_id)
        request = _ReplaceMemberRolesRequest.model_validate(console_ns.payload or {})
        try:
            result = application_services().rbac.members.replace(
                context, str(member_id), role_ids=list(request.role_ids), language=rbac_language()
            )
        except NoPermissionError as error:
            raise Forbidden(str(error)) from error
        except AccountNotFoundError as error:
            raise InvalidArgumentError(description="Member not in tenant.") from error
        except (
            CannotOperateSelfError,
            InvalidWorkspaceMemberRoleError,
            MemberNotInTenantError,
            RoleAlreadyAssignedError,
        ) as error:
            raise InvalidArgumentError(description=str(error)) from error
        return dump_response(dto.MemberRolesResponse, result)
