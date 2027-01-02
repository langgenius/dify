"""Expose the direct Call Agent checks on an admitted Workflow draft."""

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from sqlalchemy.orm import Session
from werkzeug.exceptions import NotFound

from controllers.common.call_agent_publication import render_call_agent_check
from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.schema import register_response_schema_models
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.app.error import AppNotFoundError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission
from enums.account import TenantAccountRole
from fields.agent_call_publication_fields import CallAgentChecklistResponse
from libs.external_api import error_responses
from machinery.context import RequestContext
from services.agent_call_publication import PublicationCheckResult
from services.app.console_service import ConsoleAppNotFoundError
from services.errors.app import WorkflowNotFoundError
from services.workflow_service import WorkflowService

register_response_schema_models(console_ns, CallAgentChecklistResponse)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/call-agent-checklist")
class WorkflowCallAgentChecklistApi(Resource):
    @console_ns.response(
        HTTPStatus.OK, "Call Agent reference checklist", console_ns.models[CallAgentChecklistResponse.__name__]
    )
    @error_responses(AppNotFoundError)
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR}),
        rbac_checks=[RBACCheck(RBACPermission.APP_EDIT, PlainApp())],
    )
    def get(self, context: RequestContext, app_id: UUID) -> dict[str, object]:
        """Check the current draft without publishing it or modifying saved references."""
        try:
            report = self._read(context, str(app_id))
        except ConsoleAppNotFoundError as exc:
            raise AppNotFoundError() from exc
        except WorkflowNotFoundError as exc:
            raise NotFound("No workflow draft found.") from exc
        return render_call_agent_check(context, report, inline_edit_allowed=True)

    @with_session(write=False)
    def _read(self, session: Session, context: RequestContext, app_id: str) -> PublicationCheckResult:
        """Read the admitted app and its direct references together. Return only detached findings."""
        return WorkflowService.call_agent_checklist(session=session, context=context, app_id=app_id)
