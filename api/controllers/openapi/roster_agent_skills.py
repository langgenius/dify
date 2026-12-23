"""The shared skills of the workspace a standalone Agent uses. Its own skills are part of its folder."""

from __future__ import annotations

from http import HTTPStatus

from flask_restx import Resource

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._errors import SkillNotFound, require_uuid
from controllers.openapi._models import RosterAgentSkillsPayload, RosterAgentSkillsResponse, SkillRow
from controllers.openapi.auth.requirements import EDITOR_ROLES, CheckSkillEnabled, roster_agent_guards
from controllers.openapi.skills import relaying_service_errors
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.errors import AgentNotFoundError
from services.skill_management_service import SkillManagementService


def _agent_id(ctx: RequestContext, app_id: str) -> str:
    try:
        return application_services().agent_apps.directory.get(ctx, app_id).agent_id
    except AgentAppNotFoundError as error:
        raise AgentNotFoundError() from error


def _skills(ctx: RequestContext, agent_id: str) -> RosterAgentSkillsResponse:
    bound = SkillManagementService().list_agent_bindings(tenant_id=ctx.active_workspace_id, agent_id=agent_id)
    return RosterAgentSkillsResponse(data=[SkillRow.model_validate(skill) for skill in bound["data"]])


@openapi_ns.route("/apps/<string:app_id>/agent/skills")
class RosterAgentSkillsApi(Resource):
    @endpoint(
        context="workspace",
        op="get.roster_agent.skill",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="The shared skills a standalone Agent uses",
        examples=(Example(title="List them", input={"app_id": "<app_id>"}),),
        requirements=(
            CheckSkillEnabled(),
            *roster_agent_guards(RBACPermission.AGENT_PREVIEW, scope=Scope.APPS_READ, roles=None),
        ),
        returns=(HTTPStatus.OK, RosterAgentSkillsResponse, "Skills"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        with relaying_service_errors():
            return _skills(ctx, _agent_id(ctx, app_id))

    @endpoint(
        context="workspace",
        op="set.roster_agent.skill",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Choose the shared skills a standalone Agent's draft uses; the list you send is the whole list",
        examples=(Example(title="Use one skill", input={"app_id": "<app_id>", "skill_ids": ["<skill_id>"]}),),
        requirements=(
            CheckSkillEnabled(),
            *roster_agent_guards(RBACPermission.AGENT_EDIT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES),
        ),
        body=RosterAgentSkillsPayload,
        returns=(HTTPStatus.OK, RosterAgentSkillsResponse, "Skills"),
    )
    def put(self, ctx: RequestContext, app_id: str, *, body: RosterAgentSkillsPayload):
        skill_ids = [require_uuid(skill_id, not_found=SkillNotFound) for skill_id in body.skill_ids]
        agent_id = _agent_id(ctx, app_id)
        with relaying_service_errors():
            SkillManagementService().replace_agent_bindings(
                tenant_id=ctx.active_workspace_id, user_id=ctx.account_id, agent_id=agent_id, skill_ids=skill_ids
            )
            return _skills(ctx, agent_id)
