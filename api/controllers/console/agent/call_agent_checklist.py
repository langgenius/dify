"""Expose the direct Call Agent checks on an admitted Workflow draft."""

from http import HTTPStatus

from flask_restx import Resource
from werkzeug.exceptions import NotFound

from controllers.common.call_agent_publication import render_call_agent_check
from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.schema import register_response_schema_models
from controllers.console import console_ns
from controllers.console.app.wraps import get_app_model
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission
from enums.account import TenantAccountRole
from fields.agent_call_publication_fields import CallAgentChecklistResponse
from machinery.context import RequestContext
from models.model import App, AppMode
from services.errors.app import WorkflowNotFoundError
from services.workflow_service import WorkflowService

register_response_schema_models(console_ns, CallAgentChecklistResponse)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/call-agent-checklist")
class WorkflowCallAgentChecklistApi(Resource):
    @console_ns.response(
        HTTPStatus.OK, "Call Agent reference checklist", console_ns.models[CallAgentChecklistResponse.__name__]
    )
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR}),
        rbac_checks=[RBACCheck(RBACPermission.APP_EDIT, PlainApp())],
    )
    @get_app_model(mode=[AppMode.ADVANCED_CHAT, AppMode.WORKFLOW])
    def get(self, context: RequestContext, app_model: App) -> dict[str, object]:
        """Check the current draft without publishing it or modifying saved references."""
        try:
            report = WorkflowService().call_agent_checklist(app_model=app_model)
        except WorkflowNotFoundError as exc:
            raise NotFound("No workflow draft found.") from exc
        return render_call_agent_check(context, report, inline_edit_allowed=True)
