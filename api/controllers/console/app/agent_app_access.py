"""Agent App access & sharing endpoints (read-only workflow references).

An Agent App is backed by a roster Agent that workflow Agent nodes may also
reference. This exposes the read-only "Workflow access" surface from the PRD:
which workflow apps use this Agent, without leaking the workflows' internals.
"""

from uuid import UUID

from flask_restx import Resource
from pydantic import Field

from controllers.common.rbac import AgentId, RBACCheck
from controllers.common.schema import register_enum_models, register_response_schema_models
from controllers.console import console_ns
from controllers.console.agent.app_references import AgentAppReferenceResponse
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission
from enums import AppStatus
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.errors import AgentNotFoundError


class AgentReferencingWorkflowResponse(ResponseModel):
    app_id: str
    app_name: str
    app_icon_type: str | None = None
    app_icon: str | None = None
    app_icon_background: str | None = None
    app_mode: str
    app_status: AppStatus
    app_updated_at: int | None = None
    workflow_id: str
    workflow_version: str
    node_ids: list[str] = Field(default_factory=list)


class AgentReferencingWorkflowsResponse(ResponseModel):
    agent_app_references: list[AgentAppReferenceResponse] = Field(default_factory=list)
    data: list[AgentReferencingWorkflowResponse] = Field(default_factory=list)


register_enum_models(console_ns, AppStatus)
register_response_schema_models(console_ns, AgentReferencingWorkflowsResponse)


@console_ns.route("/agent/<uuid:agent_id>/referencing-workflows")
class AgentAppReferencingWorkflowsResource(Resource):
    @error_responses(AgentNotFoundError)
    @console_ns.doc("list_agent_app_referencing_workflows")
    @console_ns.doc(description="List published workflows and visible direct Agent App callers (read-only)")
    @console_ns.doc(params={"agent_id": "Agent ID"})
    @console_ns.response(
        200,
        "Referencing workflows listed successfully",
        console_ns.models[AgentReferencingWorkflowsResponse.__name__],
    )
    @console_ns.response(404, "Agent not found")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.AGENT_PREVIEW, AgentId()),))
    def get(self, context: RequestContext, agent_id: UUID):
        try:
            access = application_services().agent_apps.access
            workflows = access.list_referencing_workflows(context, str(agent_id))
            parents = access.list_calling_apps(context, str(agent_id))
        except AgentAppNotFoundError as exc:
            raise AgentNotFoundError from exc
        return dump_response(AgentReferencingWorkflowsResponse, {"data": workflows, "agent_app_references": parents})
