"""Expose structured publication findings using existing HTTP error categories."""

from dataclasses import asdict
from http import HTTPStatus

from core.logging.context import get_request_id, get_trace_id
from extensions.ext_application_services import application_services
from fields.agent_call_publication_fields import CallAgentChecklistResponse
from libs.exception import BaseHTTPException
from libs.helper import dump_response
from machinery.context import RequestContext
from services.agent_call_publication import CallAgentPublicationError, PublicationCheckResult, PublicationCheckStatus


class CallAgentPublicationInvalidHTTPError(BaseHTTPException):
    """The current draft has confirmed invalid delegation references."""

    error_code = "bad_request"
    description = "An Agent referenced by this configuration is unavailable. Fix the references before publishing."
    code = HTTPStatus.BAD_REQUEST


class CallAgentPublicationIncompleteHTTPError(BaseHTTPException):
    """The required publication check could not complete."""

    error_code = "internal_server_error"
    description = "Call Agent check incomplete. Try again before publishing."
    code = HTTPStatus.SERVICE_UNAVAILABLE


CALL_AGENT_PUBLICATION_ERRORS = (CallAgentPublicationInvalidHTTPError, CallAgentPublicationIncompleteHTTPError)


def publication_request_context(*, tenant_id: str, account_id: str) -> RequestContext:
    """Adapt an already authorized legacy publish caller for permission-aware findings."""
    return RequestContext(
        request_id=get_request_id(), trace_id=get_trace_id(), account_id=account_id, active_workspace_id=tenant_id
    )


def render_call_agent_check(
    context: RequestContext, report: PublicationCheckResult, *, inline_edit_allowed: bool = False
) -> dict[str, object]:
    """Render safe diagnostic identities and authorized remediation targets."""
    view = application_services().call_target_catalog.publication_view(
        context, report, inline_edit_allowed=inline_edit_allowed
    )
    return dump_response(CallAgentChecklistResponse, asdict(view))


def call_agent_publication_http_error(
    error: CallAgentPublicationError, context: RequestContext, *, inline_edit_allowed: bool = False
) -> BaseHTTPException:
    """Preserve all findings and supply the retry discriminator expected by publication clients."""
    incomplete = error.report.status == PublicationCheckStatus.INCOMPLETE
    result = CallAgentPublicationIncompleteHTTPError() if incomplete else CallAgentPublicationInvalidHTTPError()
    assert result.data is not None
    result.data["details"] = {
        **render_call_agent_check(context, error.report, inline_edit_allowed=inline_edit_allowed),
        "reason": "check_incomplete" if incomplete else "invalid_call_agent_references",
        "retryable": incomplete,
    }
    return result
