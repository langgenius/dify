"""Admit each Console log resource before projecting a Call branch."""

from enum import StrEnum
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, Gone, NotFound

from controllers.common.rbac import AgentId, PlainApp, RBACCheck, RBACPermission, enforce_rbac_checks
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.agent.external_observability import ExternalTraceRawResponse, ExternalTraceResponse
from controllers.console.flask_admission import console_account_admission
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from machinery.context import RequestContext
from repositories.agent_calls.log_sources import NativeLogTarget
from services.agent_calls.contracts import CallNotFoundError, CallStatus, InvalidAgentCallError, ParentScope, TargetKind
from services.agent_calls.logs import CallLogDetail, CallLogPage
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


class CallLogSurface(StrEnum):
    AGENT_APP = "agent_app"
    WORKFLOW = "workflow"
    WORKFLOW_LAST_RUN = "workflow_last_run"
    NATIVE_AGENT = "native_agent"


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


class CallLogTraceResponse(ResponseModel):
    state: str
    reason: str | None = None


class ConsoleCallLogDetail(CallLogDetail, ResponseModel):
    target_execution: NativeCallLogResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    previous_location: CallLogLocation | None = Field(default=None, exclude_if=lambda value: value is None)
    internal_trace: CallLogTraceResponse | None = Field(default=None, exclude_if=lambda value: value is None)


class WorkflowCallSource(ResponseModel):
    app_id: str
    run_id: str


class ConsoleCallLogsResponse(ResponseModel):
    page: CallLogPage | None = Field(default=None, exclude_if=lambda value: value is None)
    detail: ConsoleCallLogDetail | None = Field(default=None, exclude_if=lambda value: value is None)
    target_execution: NativeCallLogResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    workflow: WorkflowCallSource | None = Field(default=None, exclude_if=lambda value: value is None)
    trace: ExternalTraceResponse | None = Field(default=None, exclude_if=lambda value: value is None)
    raw: ExternalTraceRawResponse | None = Field(default=None, exclude_if=lambda value: value is None)


register_schema_models(console_ns, CallLogQuery)
register_response_schema_models(console_ns, ConsoleCallLogsResponse)


def _native_response(target: NativeLogTarget) -> NativeCallLogResponse:
    return NativeCallLogResponse(
        agent_id=target.agent_id,
        conversation_id=target.conversation_id,
        message_id=target.message_id,
        execution_id=target.execution_id,
        status=target.status,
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


def _previous_location(
    context: RequestContext, origin: CallLogLocation, scope: ParentScope, detail: CallLogDetail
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
        if query.call_id is None:
            if query.view != CallLogView.HANDOFF:
                raise BadRequest("A Call is required for Internal trace.")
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
                enriched = ConsoleCallLogDetail.model_validate(detail.model_dump())
                enriched.previous_location = _previous_location(context, origin, scope, detail)
                if detail.target_kind == TargetKind.DIFY:
                    enriched.target_execution = _can_open_native(context, detail.target_id, call_id)
                if detail.target_kind == TargetKind.EXTERNAL:
                    capability = services.external_agents.call_internal_trace.status(context, scope, call_id)
                    enriched.internal_trace = CallLogTraceResponse(state=capability.state, reason=capability.reason)
                response.detail = enriched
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
    @console_account_admission(rbac_checks=(_AGENT_LOG,))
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
    @console_ns.response(
        200,
        "Direct handoffs from the admitted Workflow node execution",
        console_ns.models[ConsoleCallLogsResponse.__name__],
    )
    @console_account_admission(rbac_checks=(_WORKFLOW_LOG,))
    def get(
        self, context: RequestContext, app_id: UUID, workflow_run_id: UUID, node_execution_id: UUID
    ) -> dict[str, object]:
        origin = CallLogLocation(
            surface=CallLogSurface.WORKFLOW,
            app_id=str(app_id),
            workflow_run_id=str(workflow_run_id),
            node_execution_id=str(node_execution_id),
        )
        services = application_services()
        try:
            owner = services.workflow_app_logs.get_log_scope(context, str(app_id))
            scopes = services.agent_call_log_sources.workflow_node(
                tenant_id=owner.tenant_id,
                app_id=owner.app_id,
                workflow_run_id=str(workflow_run_id),
                execution_id=str(node_execution_id),
            )
        except (ConsoleAppNotFoundError, CallNotFoundError) as exc:
            raise NotFound() from exc
        return _read_log(context, origin, scopes)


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
    @console_account_admission(rbac_checks=(_WORKFLOW_LAYOUT,))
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
    @console_account_admission(rbac_checks=(_AGENT_LOG,))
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
