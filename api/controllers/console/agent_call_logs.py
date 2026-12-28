"""Admit each Console log resource before projecting a Call branch."""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID

from flask import request, url_for
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, Gone, NotFound

from controllers.common.rbac import AgentId, PlainApp, RBACCheck, RBACPermission, enforce_rbac_checks
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.agent.external_observability import ExternalTraceRawResponse, ExternalTraceResponse
from controllers.console.agent_call_files import (
    AGENT_LOG_CALL_FILE_ENDPOINT,
    NATIVE_LOG_CALL_FILE_ENDPOINT,
    WORKFLOW_LAST_RUN_CALL_FILE_ENDPOINT,
    WORKFLOW_LOG_CALL_FILE_ENDPOINT,
)
from controllers.console.flask_admission import LOG_READER_ROLES, console_account_admission
from core.workflow.file_reference import parse_file_reference
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from machinery.context import RequestContext
from repositories.agent_calls.log_sources import NativeLogTarget
from repositories.agent_calls.tracing import usage_id
from services.agent_calls.contracts import (
    CallNotFoundError,
    CallStatus,
    InvalidAgentCallError,
    ParentScope,
    ParentSurface,
    TargetKind,
)
from services.agent_calls.files import CallLogFileAvailability
from services.agent_calls.logs import (
    CallLogExchange,
    CallLogFile,
    CallLogPage,
    PreviewCallStatusPage,
    call_error_message,
)
from services.agent_calls.trace_facts import AgentCallTraceLink, AgentCallUsageSummary, AgentCallUsageView
from services.app.console_service import ConsoleAppNotFoundError
from services.external_agents.observability import (
    ObservationAccessDeniedError,
    ObservationConflictError,
    ObservationExpiredError,
    ObservationNotFoundError,
    TraceQuery,
)

_AGENT_LOG = RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId())
_WORKFLOW_LOG = RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp())
_WORKFLOW_LAYOUT = RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp())
_WORKFLOW_FULL = RBACCheck(RBACPermission.APP_CREATE_AND_MANAGEMENT, PlainApp())


class CallLogView(StrEnum):
    HANDOFF = "handoff"
    INTERNAL_TRACE = "internal_trace"
    INTERNAL_TRACE_RAW = "internal_trace_raw"
    USAGE_SUMMARY = "usage_summary"


class CallLogSurface(StrEnum):
    AGENT_APP = "agent_app"
    WORKFLOW = "workflow"
    WORKFLOW_LAST_RUN = "workflow_last_run"
    NATIVE_AGENT = "native_agent"


class PreviewCallStatusQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    after_call_id: UUID | None = None
    limit: int = Field(default=100, ge=1, le=100)


class CallLogQuery(BaseModel):
    call_id: UUID | None = None
    historical: bool = True
    after_call_id: UUID | None = None
    after_sequence: int = Field(default=0, ge=0, le=2_147_483_647)
    limit: int | None = Field(default=None, ge=1, le=100)
    view: CallLogView = CallLogView.HANDOFF
    offset: int = Field(default=0, ge=0, le=100_000)
    revision: int | None = Field(default=None, ge=0)
    step_key: str | None = Field(default=None, min_length=1, max_length=2048)

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class CallLogLocation(ResponseModel):
    """An admitted Console address for one particular Call."""

    surface: CallLogSurface
    call_id: str | None = None
    agent_id: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    app_id: str | None = None
    workflow_run_id: str | None = None
    node_execution_id: str | None = None
    node_id: str | None = None
    source_call_id: str | None = None


class NativeCallLogResponse(ResponseModel):
    """The exact target's recorded execution, without the caller's internal state."""

    agent_id: str
    conversation_id: str
    message_id: str
    execution_id: str
    status: CallStatus
    usage: AgentCallUsageView | None = None


class CallLogTraceResponse(ResponseModel):
    state: str
    reason: str | None = None


class ConsoleCallLogFile(CallLogFile, ResponseModel):
    """Availability for the current viewer. A download checks access again."""

    availability: CallLogFileAvailability
    source_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    download_url: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ConsoleCallLogDetail(CallLogExchange, ResponseModel):
    error_message: str | None = Field(
        default=None,
        description="A safe explanation of the selected failed Call when its cause is known.",
        exclude_if=lambda value: value is None,
    )
    files: list[ConsoleCallLogFile] = Field(default_factory=list)
    usage: AgentCallUsageView | None = None
    third_party_trace: AgentCallTraceLink | None = Field(default=None, exclude_if=lambda value: value is None)
    target_execution: NativeCallLogResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    previous_location: CallLogLocation | None = Field(default=None, exclude_if=lambda value: value is None)
    internal_trace: CallLogTraceResponse | None = Field(default=None, exclude_if=lambda value: value is None)


class WorkflowCallSource(ResponseModel):
    app_id: str
    run_id: str


class ConsoleCallLogsResponse(ResponseModel):
    caller_location: CallLogLocation | None = Field(
        default=None,
        description="Exact calling record for a native target log. Omitted unless the reader can see and open it.",
        exclude_if=lambda value: value is None,
    )
    page: CallLogPage | None = Field(default=None, exclude_if=lambda value: value is None)
    detail: ConsoleCallLogDetail | None = Field(default=None, exclude_if=lambda value: value is None)
    target_execution: NativeCallLogResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    workflow: WorkflowCallSource | None = Field(default=None, exclude_if=lambda value: value is None)
    trace: ExternalTraceResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    raw: ExternalTraceRawResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    usage_summary: AgentCallUsageSummary | None = Field(default=None, exclude_if=lambda value: value is None)


register_schema_models(console_ns, CallLogQuery, PreviewCallStatusQuery)
register_response_schema_models(console_ns, ConsoleCallLogsResponse, PreviewCallStatusPage)


def _native_response(target: NativeLogTarget) -> NativeCallLogResponse:
    return NativeCallLogResponse(
        agent_id=target.agent_id,
        conversation_id=target.conversation_id,
        message_id=target.message_id,
        execution_id=target.execution_id,
        status=target.status,
        usage=target.usage,
    )


def _check(
    context: RequestContext, check: RBACCheck, *, agent_id: str | None = None, app_id: str | None = None
) -> None:
    enforce_rbac_checks(
        tenant_id=context.active_workspace_id,
        account_id=context.account_id,
        checks=(check,),
        path_args={"agent_id": agent_id, "app_id": app_id},
    )


def _can_open_native(context: RequestContext, agent_id: str, call_id: str) -> NativeCallLogResponse | None:
    try:
        _check(context, _AGENT_LOG, agent_id=agent_id)
        return _native_response(
            application_services().agent_call_log_sources.native_target(
                tenant_id=context.active_workspace_id, agent_id=agent_id, call_id=call_id
            )
        )
    except (Forbidden, NotFound, CallNotFoundError):
        return None


def _full_workflow(context: RequestContext, origin: CallLogLocation) -> WorkflowCallSource | None:
    if origin.surface != CallLogSurface.WORKFLOW or origin.app_id is None or origin.workflow_run_id is None:
        return None
    try:
        _check(context, _WORKFLOW_FULL, app_id=origin.app_id)
    except (Forbidden, NotFound):
        return None
    return WorkflowCallSource(app_id=origin.app_id, run_id=origin.workflow_run_id)


def _log_file_url(origin: CallLogLocation, call_id: str, file_id: str) -> str:
    """Build a same-origin attachment address with no embedded credentials."""
    match origin.surface:
        case CallLogSurface.AGENT_APP:
            endpoint = AGENT_LOG_CALL_FILE_ENDPOINT
            path = {
                "agent_id": origin.agent_id,
                "conversation_id": origin.conversation_id,
                "message_id": origin.message_id,
            }
        case CallLogSurface.WORKFLOW:
            endpoint = WORKFLOW_LOG_CALL_FILE_ENDPOINT
            path = {"app_id": origin.app_id, "workflow_run_id": origin.workflow_run_id}
        case CallLogSurface.WORKFLOW_LAST_RUN:
            endpoint = WORKFLOW_LAST_RUN_CALL_FILE_ENDPOINT
            path = {
                "app_id": origin.app_id,
                "node_id": origin.node_id,
                "node_execution_id": origin.node_execution_id,
            }
        case CallLogSurface.NATIVE_AGENT:
            endpoint = NATIVE_LOG_CALL_FILE_ENDPOINT
            path = {"agent_id": origin.agent_id, "source_call_id": origin.source_call_id}
    return url_for(f"console.{endpoint}", _external=False, call_id=call_id, file_id=file_id, **path)


def _log_file_id(value: str) -> str | None:
    """Return a record UUID for a stored reference, ignoring malformed or untrusted locations."""
    reference = parse_file_reference(value)
    if reference is None or reference.storage_key is not None:
        return None
    try:
        return str(UUID(reference.record_id))
    except ValueError:
        return None


def _log_files(
    origin: CallLogLocation, scope: ParentScope, account_id: str, call_id: str, files: list[CallLogFile]
) -> list[ConsoleCallLogFile]:
    """Authorize unique deliveries, preserving the recorded order and repeated output slots."""
    if not files:
        return []
    ids = {value: _log_file_id(value) for value in {file.reference for file in files}}
    states = application_services().agent_call_files.log_file_availability(
        scope, account_id=account_id, call_id=call_id, file_ids=frozenset(value for value in ids.values() if value)
    )
    result: list[ConsoleCallLogFile] = []
    for file in files:
        file_id = ids[file.reference]
        status = states[file_id] if file_id else CallLogFileAvailability.PERMISSION_DENIED
        projected = ConsoleCallLogFile(
            reference=file.reference,
            name=file.name,
            mime_type=file.mime_type,
            size=file.size,
            variable_name=file.variable_name,
            variable_type=file.variable_type,
            availability=status,
        )
        if file_id and status == CallLogFileAvailability.AVAILABLE:
            projected.download_url = _log_file_url(origin, call_id, file_id)
            # Older records may contain a resource path. Only expose the validated HTTPS origin.
            if file.source_url:
                projected.source_url = urlsplit(file.source_url)._replace(path="", query="", fragment="").geturl()
        result.append(projected)
    return result


def _caller_location(context: RequestContext, target: NativeLogTarget) -> CallLogLocation | None:
    """Return a verified direct caller link only if the reader may open that exact source log.

    The target has already been admitted. A missing permission, archived
    caller or unavailable source must leave the target readable without IDs.
    """
    services = application_services()
    sources = services.agent_call_log_sources
    tenant_id = context.active_workspace_id
    owner = sources.caller_owner(
        tenant_id=tenant_id, target=target, visible_ids=services.agent_observability.visible_caller_ids(context)
    )
    if owner is None:
        return None
    parent = owner.scope
    try:
        if parent.surface == ParentSurface.WORKFLOW:
            _check(context, _WORKFLOW_LOG, app_id=parent.app_id)
            node = sources.caller_node(parent)
            if node is None:
                return None
            return CallLogLocation(
                surface=CallLogSurface.WORKFLOW,
                app_id=parent.app_id,
                workflow_run_id=parent.workflow_run_id,
                node_id=node.node_id,
                node_execution_id=node.node_execution_id,
                call_id=target.message_id,
            )
        _check(context, _AGENT_LOG, agent_id=parent.parent_agent_id)
        if parent.parent_call_id is not None:
            caller = sources.native_target(
                tenant_id=tenant_id, agent_id=parent.parent_agent_id, call_id=parent.parent_call_id
            )
            if caller.scope != parent:
                return None
            return CallLogLocation(
                surface=CallLogSurface.NATIVE_AGENT,
                agent_id=caller.agent_id,
                conversation_id=caller.conversation_id,
                message_id=caller.message_id,
                source_call_id=caller.message_id,
                call_id=target.message_id,
            )
        if owner.message_id is None or parent.conversation_id is None:
            return None
        owners = sources.app_message(
            tenant_id=tenant_id,
            agent_id=parent.parent_agent_id,
            conversation_id=parent.conversation_id,
            message_id=owner.message_id,
        )
        if parent not in owners:
            return None
        return CallLogLocation(
            surface=CallLogSurface.AGENT_APP,
            agent_id=parent.parent_agent_id,
            conversation_id=parent.conversation_id,
            message_id=owner.message_id,
            call_id=target.message_id,
        )
    except (Forbidden, NotFound, CallNotFoundError):
        return None


def _previous_location(
    context: RequestContext, origin: CallLogLocation, scope: ParentScope, detail: CallLogExchange
) -> CallLogLocation | None:
    if detail.previous_call_id is None:
        return None
    sources = application_services().agent_call_log_sources
    previous = sources.previous_owner(scope, detail.call_id)
    if previous is None:
        return None
    parent = previous.scope
    if parent == scope:
        return origin.model_copy(update={"call_id": detail.previous_call_id})
    try:
        if parent.parent_call_id is not None:
            _check(context, _AGENT_LOG, agent_id=parent.parent_agent_id)
            target = sources.native_target(
                tenant_id=scope.tenant_id, agent_id=parent.parent_agent_id, call_id=parent.parent_call_id
            )
            if target.scope != parent:
                return None
            return CallLogLocation(
                surface=CallLogSurface.NATIVE_AGENT,
                agent_id=parent.parent_agent_id,
                source_call_id=parent.parent_call_id,
                call_id=detail.previous_call_id,
            )
        if previous.message_id is not None and parent.conversation_id is not None:
            _check(context, _AGENT_LOG, agent_id=parent.parent_agent_id)
            owners = sources.app_message(
                tenant_id=scope.tenant_id,
                agent_id=parent.parent_agent_id,
                conversation_id=parent.conversation_id,
                message_id=previous.message_id,
            )
            if parent not in owners:
                return None
            return CallLogLocation(
                surface=CallLogSurface.AGENT_APP,
                agent_id=parent.parent_agent_id,
                conversation_id=parent.conversation_id,
                message_id=previous.message_id,
                call_id=detail.previous_call_id,
            )
        if (
            parent.workflow_run_id is not None
            and parent.app_id == origin.app_id
            and parent.workflow_run_id == scope.workflow_run_id
            and parent.parent_node_execution_id == scope.parent_node_execution_id
        ):
            return origin.model_copy(update={"call_id": detail.previous_call_id})
    except (Forbidden, NotFound, CallNotFoundError):
        return None
    return None


def _authorized_trace_link(
    context: RequestContext, scope: ParentScope, detail: CallLogExchange, target_execution: NativeCallLogResponse | None
) -> AgentCallTraceLink | None:
    """Check current root and target permissions before returning the accepted span URL."""
    try:
        if detail.target_kind == TargetKind.DIFY and target_execution is None:
            return None
        if detail.target_kind == TargetKind.EXTERNAL:
            _check(context, _AGENT_LOG, agent_id=detail.target_id)
            application_services().external_agents.call_internal_trace.status(context, scope, detail.call_id)
        bound = application_services().agent_call_trace_repository.link(scope, detail.call_id)
        if bound is None:
            return None
        if bound.root_agent_id is None:
            _check(context, _WORKFLOW_LOG, app_id=bound.root_app_id)
        else:
            _check(context, _AGENT_LOG, agent_id=bound.root_agent_id)
        return bound.link
    except (Forbidden, NotFound, CallNotFoundError, ObservationAccessDeniedError, ObservationNotFoundError):
        return None


def _call_usage(scope: ParentScope, call_id: str, kind: TargetKind) -> AgentCallUsageView | None:
    """Use the original execution's one fact for its authorized handoff."""
    services = application_services()
    if kind != TargetKind.EXTERNAL:
        return services.agent_call_trace_repository.native_usage(scope, call_id)
    facts = services.external_agents.call_facts.call_execution_facts(scope, call_id, now=datetime.now(UTC))
    if facts is None or facts.reported_total_tokens is None:
        return None
    return AgentCallUsageView(
        usage_id=usage_id(scope.tenant_id, kind, facts.execution_id),
        source=kind,
        total_tokens=facts.reported_total_tokens,
    )


def _usage_summary(context: RequestContext, scopes: tuple[ParentScope, ...]) -> AgentCallUsageSummary:
    """Aggregate the admitted branch once per execution, without traversing hidden children."""
    services = application_services()
    pending: list[tuple[tuple[ParentScope, ...], str | None]] = [(scopes, None)] if scopes else []
    visited: set[str] = set()
    reported: dict[str, AgentCallUsageView] = {}
    unknown: set[str] = set()
    unconfirmed = 0
    while pending:
        owners, after_call_id = pending.pop()
        page = services.agent_call_logs.list_direct_scopes(
            owners, limit=100, after_call_id=after_call_id, historical=False
        )
        if page.next_call_id is not None:
            pending.append((owners, page.next_call_id))
        for call in page.items:
            if call.call_id not in visited:
                visited.add(call.call_id)
                scope = services.agent_call_log_sources.call_owner(owners, call.call_id)
                fact = _call_usage(scope, call.call_id, call.target_kind)
                if fact is not None:
                    reported[fact.usage_id] = fact
                elif key := services.agent_call_trace_repository.execution_key(scope, call.call_id):
                    unknown.add(key)
                elif call.status_details.lifecycle_status in (CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED):
                    unconfirmed += 1
                if call.target_kind == TargetKind.DIFY:
                    nested = _usage_child_scope(context, call.target_id, call.call_id)
                    if nested is not None:
                        pending.append(((nested,), None))
    native = [fact for fact in reported.values() if fact.source != TargetKind.EXTERNAL]
    external = [fact for fact in reported.values() if fact.source == TargetKind.EXTERNAL]
    costs: dict[str, Decimal] = {}
    for fact in native:
        if fact.cost is not None and fact.currency is not None:
            costs[fact.currency] = costs.get(fact.currency, Decimal(0)) + fact.cost
    return AgentCallUsageSummary(
        reported_executions=len(reported),
        unknown_executions=len(unknown - reported.keys()),
        unconfirmed_calls=unconfirmed,
        native_tokens=sum(fact.total_tokens for fact in native) if native else None,
        external_reported_tokens=sum(fact.total_tokens for fact in external) if external else None,
        native_cost_by_currency=costs,
    )


def _usage_child_scope(context: RequestContext, agent_id: str, call_id: str) -> ParentScope | None:
    """Descend only through current target log permission and its real recorded execution."""
    try:
        _check(context, _AGENT_LOG, agent_id=agent_id)
        return (
            application_services()
            .agent_call_log_sources.native_target(
                tenant_id=context.active_workspace_id, agent_id=agent_id, call_id=call_id
            )
            .scope
        )
    except (Forbidden, NotFound, CallNotFoundError):
        return None


def _read_log(
    context: RequestContext,
    origin: CallLogLocation,
    scopes: tuple[ParentScope, ...],
    *,
    target: NativeLogTarget | None = None,
) -> dict[str, object]:
    try:
        query = CallLogQuery.model_validate(request.args.to_dict(flat=True))
    except ValidationError as exc:
        raise BadRequest("Invalid Agent Call log query.") from exc
    services = application_services()
    response = ConsoleCallLogsResponse(
        target_execution=_native_response(target) if target else None, workflow=_full_workflow(context, origin)
    )
    try:
        if query.view == CallLogView.USAGE_SUMMARY:
            if query.call_id is not None:
                raise BadRequest("Use the Parent address for the usage summary.")
            response.usage_summary = _usage_summary(context, scopes)
        elif query.call_id is None:
            if query.view != CallLogView.HANDOFF:
                raise BadRequest("A Call is required for Internal trace.")
            if target is not None:
                response.caller_location = _caller_location(context, target)
            response.page = services.agent_call_logs.list_direct_scopes(
                scopes,
                limit=query.limit or 50,
                after_call_id=str(query.after_call_id) if query.after_call_id else None,
                historical=query.historical,
            )
        else:
            call_id = str(query.call_id)
            scope = services.agent_call_log_sources.call_owner(scopes, call_id)
            if query.view == CallLogView.INTERNAL_TRACE:
                page = services.external_agents.call_internal_trace.trace(
                    context,
                    scope,
                    call_id,
                    TraceQuery(offset=query.offset, limit=query.limit or 50, revision=query.revision),
                )
                response.trace = ExternalTraceResponse.model_validate(page)
            elif query.view == CallLogView.INTERNAL_TRACE_RAW:
                if query.step_key is None:
                    raise BadRequest("A trace step is required for Raw Data.")
                raw = services.external_agents.call_internal_trace.raw_data(context, scope, call_id, query.step_key)
                response.raw = ExternalTraceRawResponse(data=dict(raw))
            else:
                detail = services.agent_call_logs.detail(
                    scope, call_id, after_sequence=query.after_sequence, limit=query.limit or 100
                )
                target_execution = None
                internal_trace = None
                if detail.target_kind == TargetKind.DIFY:
                    target_execution = _can_open_native(context, detail.target_id, call_id)
                elif detail.target_kind == TargetKind.EXTERNAL:
                    capability = services.external_agents.call_internal_trace.status(context, scope, call_id)
                    internal_trace = CallLogTraceResponse(state=capability.state, reason=capability.reason)
                response.detail = ConsoleCallLogDetail(
                    call_id=detail.call_id,
                    target_id=detail.target_id,
                    target_kind=detail.target_kind,
                    task_name=detail.task_name,
                    task_title=detail.task_title,
                    context_id=detail.context_id,
                    previous_call_id=detail.previous_call_id,
                    created_at=detail.created_at,
                    last_sequence=detail.last_sequence,
                    status=detail.status,
                    reply_state=detail.reply_state,
                    status_details=detail.status_details,
                    status_message=detail.status_message,
                    target_name=detail.target_name,
                    target_icon=detail.target_icon,
                    input_gap=detail.input_gap,
                    input=detail.input,
                    output=detail.output,
                    messages=detail.messages,
                    has_more=detail.has_more,
                    next_sequence=detail.next_sequence,
                    error_message=call_error_message(detail),
                    files=_log_files(origin, scope, context.account_id, call_id, detail.files),
                    previous_location=_previous_location(context, origin, scope, detail),
                    target_execution=target_execution,
                    internal_trace=internal_trace,
                    usage=_call_usage(scope, call_id, detail.target_kind),
                    third_party_trace=_authorized_trace_link(context, scope, detail, target_execution),
                )
    except (ObservationNotFoundError, CallNotFoundError) as exc:
        raise NotFound() from exc
    except ObservationAccessDeniedError as exc:
        raise Forbidden() from exc
    except ObservationExpiredError as exc:
        raise Gone(str(exc)) from exc
    except ObservationConflictError as exc:
        raise Conflict(str(exc)) from exc
    except InvalidAgentCallError as exc:
        raise BadRequest(str(exc)) from exc
    return response.model_dump(mode="json")


@console_ns.route("/agent/<uuid:agent_id>/logs/<uuid:conversation_id>/messages/<uuid:message_id>/agent-calls")
class AgentAppCallLogsApi(Resource):
    @console_ns.doc("get_agent_app_call_logs", params=query_params_from_model(CallLogQuery))
    @console_ns.response(
        200, "Direct handoffs from the admitted Agent App message", console_ns.models[ConsoleCallLogsResponse.__name__]
    )
    @console_account_admission(allowed_roles=LOG_READER_ROLES, rbac_checks=(_AGENT_LOG,))
    def get(
        self, context: RequestContext, agent_id: UUID, conversation_id: UUID, message_id: UUID
    ) -> dict[str, object]:
        origin = CallLogLocation(
            surface=CallLogSurface.AGENT_APP,
            agent_id=str(agent_id),
            conversation_id=str(conversation_id),
            message_id=str(message_id),
        )
        try:
            scopes = application_services().agent_call_log_sources.app_message(
                tenant_id=context.active_workspace_id,
                agent_id=str(agent_id),
                conversation_id=str(conversation_id),
                message_id=str(message_id),
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        return _read_log(context, origin, scopes)


@console_ns.route(
    "/apps/<uuid:app_id>/workflow-app-logs/<uuid:workflow_run_id>/node-executions/<uuid:node_execution_id>/agent-calls"
)
class WorkflowNodeCallLogsApi(Resource):
    @console_ns.doc("get_workflow_node_call_logs", params=query_params_from_model(CallLogQuery))
    @console_ns.doc(description="List or inspect direct Calls from a Workflow log or a published Chatflow turn")
    @console_ns.response(
        200,
        "Direct handoffs from the admitted Workflow node execution",
        console_ns.models[ConsoleCallLogsResponse.__name__],
    )
    @console_account_admission(allowed_roles=LOG_READER_ROLES, rbac_checks=(_WORKFLOW_LOG,))
    def get(
        self, context: RequestContext, app_id: UUID, workflow_run_id: UUID, node_execution_id: UUID
    ) -> dict[str, object]:
        origin = CallLogLocation(
            surface=CallLogSurface.WORKFLOW,
            app_id=str(app_id),
            workflow_run_id=str(workflow_run_id),
            node_execution_id=str(node_execution_id),
        )
        try:
            scopes = application_services().agent_call_log_sources.workflow_node(
                tenant_id=context.active_workspace_id,
                app_id=str(app_id),
                workflow_run_id=str(workflow_run_id),
                execution_id=str(node_execution_id),
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        return _read_log(context, origin, scopes)


@console_ns.route("/apps/<uuid:app_id>/workflow-runs/<uuid:workflow_run_id>/agent-call-statuses")
class PreviewCallStatusesApi(Resource):
    @console_ns.doc("get_preview_agent_call_statuses", params=query_params_from_model(PreviewCallStatusQuery))
    @console_ns.response(
        200,
        "Direct child states for the current account's draft run",
        console_ns.models[PreviewCallStatusPage.__name__],
    )
    @console_ns.response(400, "Invalid status page query")
    @console_ns.response(403, "App test permission required")
    @console_ns.response(404, "Draft run or cursor unavailable")
    @console_account_admission(
        allowed_roles=LOG_READER_ROLES, rbac_checks=(RBACCheck(RBACPermission.APP_TEST_AND_RUN, PlainApp()),)
    )
    def get(
        self, context: RequestContext, app_id: UUID, workflow_run_id: UUID
    ) -> tuple[dict[str, object], int, dict[str, str]]:
        """Read only the initiator's direct calls in a Workflow draft test or Chatflow preview.

        A parent finish event is not a child stop confirmation. Restart pagination
        on each poll. Missing calls do not imply success, failure or a confirmed stop.
        """
        try:
            query = PreviewCallStatusQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError as exc:
            raise BadRequest("Invalid preview status query.") from exc
        try:
            page = application_services().agent_call_log_sources.preview_statuses(
                tenant_id=context.active_workspace_id,
                app_id=str(app_id),
                run_id=str(workflow_run_id),
                account_id=context.account_id,
                limit=query.limit,
                after_call_id=str(query.after_call_id) if query.after_call_id else None,
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        return page.model_dump(mode="json"), 200, {"Cache-Control": "private, no-store"}


@console_ns.route(
    "/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/last-run/<uuid:node_execution_id>/agent-calls"
)
class WorkflowLastRunCallLogsApi(Resource):
    @console_ns.doc("get_workflow_last_run_call_logs", params=query_params_from_model(CallLogQuery))
    @console_ns.response(
        200,
        "Direct handoffs from the admitted draft Workflow execution",
        console_ns.models[ConsoleCallLogsResponse.__name__],
    )
    @console_account_admission(allowed_roles=LOG_READER_ROLES, rbac_checks=(_WORKFLOW_LAYOUT,))
    def get(self, context: RequestContext, app_id: UUID, node_id: str, node_execution_id: UUID) -> dict[str, object]:
        origin = CallLogLocation(
            surface=CallLogSurface.WORKFLOW_LAST_RUN,
            app_id=str(app_id),
            node_id=node_id,
            node_execution_id=str(node_execution_id),
        )
        services = application_services()
        try:
            owner = services.workflow_app_logs.get_log_scope(context, str(app_id))
            scopes = services.agent_call_log_sources.draft_node(
                tenant_id=owner.tenant_id,
                app_id=owner.app_id,
                node_id=node_id,
                execution_id=str(node_execution_id),
            )
        except (ConsoleAppNotFoundError, CallNotFoundError) as exc:
            raise NotFound() from exc
        return _read_log(context, origin, scopes)


@console_ns.route("/agent/<uuid:agent_id>/logs/agent-calls/<uuid:source_call_id>")
class NativeTargetCallLogsApi(Resource):
    @console_ns.doc("get_native_target_call_logs", params=query_params_from_model(CallLogQuery))
    @console_ns.response(
        200,
        "The admitted target execution and its direct child handoffs",
        console_ns.models[ConsoleCallLogsResponse.__name__],
    )
    @console_account_admission(allowed_roles=LOG_READER_ROLES, rbac_checks=(_AGENT_LOG,))
    def get(self, context: RequestContext, agent_id: UUID, source_call_id: UUID) -> dict[str, object]:
        origin = CallLogLocation(
            surface=CallLogSurface.NATIVE_AGENT, agent_id=str(agent_id), source_call_id=str(source_call_id)
        )
        try:
            target = application_services().agent_call_log_sources.native_target(
                tenant_id=context.active_workspace_id, agent_id=str(agent_id), call_id=str(source_call_id)
            )
        except CallNotFoundError as exc:
            raise NotFound() from exc
        scopes = (target.scope,) if target.scope is not None else ()
        return _read_log(context, origin, scopes, target=target)
