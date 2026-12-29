"""Agent-managed ``difyctl`` PAT Console endpoints and response contracts."""

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from pydantic import field_validator
from werkzeug.exceptions import ServiceUnavailable

from controllers.common.rbac import AgentId, RBACCheck
from controllers.common.schema import register_response_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission
from core.logging.context import get_trace_id
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.agent.difyctl_pat_store import (
    AgentDifyctlPatHealth,
    AgentDifyctlPatStatus,
    DifyctlPatAgentArchivedError,
    DifyctlPatAgentNotFoundError,
)
from services.agent.errors import AgentArchivedError, AgentNotFoundError
from services.personal_access_token_service import PersonalAccessTokenSigningKeyUnavailableError

_EDIT_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


class AgentDifyctlPatResponse(ResponseModel):
    enabled: bool
    status: AgentDifyctlPatHealth | None = None
    secret_last_four: str | None = None
    last_used_at: datetime | None = None
    is_owner: bool | None = None
    issuer_name: str | None = None

    @field_validator("last_used_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


register_response_schema_models(console_ns, AgentDifyctlPatResponse)


def _serialize_status(status: AgentDifyctlPatStatus) -> dict[str, object]:
    if not status.enabled:
        return {"enabled": False}
    return dump_response(AgentDifyctlPatResponse, status)


@console_ns.route("/agent/<uuid:agent_id>/difyctl-pat")
class AgentDifyctlPatApi(Resource):
    @console_ns.doc("get_agent_difyctl_pat")
    @error_responses(AgentNotFoundError)
    @console_ns.response(HTTPStatus.OK, "Agent difyctl PAT status", console_ns.models[AgentDifyctlPatResponse.__name__])
    @console_account_admission(rbac_checks=[RBACCheck(RBACPermission.AGENT_PREVIEW, AgentId())])
    def get(self, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """Return masked ``difyctl`` PAT status for an Agent."""
        try:
            status = application_services().agent_difyctl_pat.get_status(context, str(agent_id))
        except DifyctlPatAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        return _serialize_status(status)

    @console_ns.doc("issue_agent_difyctl_pat")
    @error_responses(AgentNotFoundError, AgentArchivedError)
    @console_ns.response(
        HTTPStatus.OK, "Agent difyctl PAT enabled or rotated", console_ns.models[AgentDifyctlPatResponse.__name__]
    )
    @console_ns.response(HTTPStatus.FORBIDDEN, "Insufficient permissions")
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.AGENT_EDIT, AgentId())],
    )
    def post(self, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """Issue or rotate the Agent's managed ``difyctl`` PAT."""
        audit_context = context._replace(trace_id=get_trace_id() or None)
        try:
            status = application_services().agent_difyctl_pat.issue_or_rotate(audit_context, str(agent_id))
        except DifyctlPatAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except DifyctlPatAgentArchivedError as exc:
            raise AgentArchivedError() from exc
        except PersonalAccessTokenSigningKeyUnavailableError as exc:
            raise ServiceUnavailable("Personal access token signing key is unavailable.") from exc
        return _serialize_status(status)

    @console_ns.doc("revoke_agent_difyctl_pat")
    @error_responses(AgentNotFoundError, AgentArchivedError)
    @console_ns.response(
        HTTPStatus.OK, "Agent difyctl PAT disabled and revoked", console_ns.models[AgentDifyctlPatResponse.__name__]
    )
    @console_ns.response(HTTPStatus.FORBIDDEN, "Insufficient permissions")
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.AGENT_EDIT, AgentId())],
    )
    def delete(self, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """Unbind and revoke the Agent's managed ``difyctl`` PAT."""
        try:
            status = application_services().agent_difyctl_pat.disable_and_revoke(context, str(agent_id))
        except DifyctlPatAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except DifyctlPatAgentArchivedError as exc:
            raise AgentArchivedError() from exc
        return _serialize_status(status)
