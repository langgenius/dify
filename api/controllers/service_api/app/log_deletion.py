"""Service API endpoints for per-application asynchronous hard deletion of live logs.

Exposes mode-specific routes under ``/v1/conversation-log-deletions``,
``/v1/workflow-log-deletions``, and ``/v1/agent-log-deletions`` with strict
no-default filter validation, per-app toggle enforcement, and Cloud paid-plan gating.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, ValidationError, WithJsonSchema

from controllers.common.errors import InvalidArgumentError, PaidPlanRequiredError, ServiceUnavailableError
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.service_api import service_api_ns
from controllers.service_api.app.error import (
    ApiLogDeletionDisabledHTTPError,
    AppNotFoundError,
    LogDeletionTaskInProgressHTTPError,
    LogDeletionTaskNotCancelableHTTPError,
    LogDeletionTaskNotFoundHTTPError,
    LogDeletionUnsupportedAppModeHTTPError,
)
from controllers.service_api.flask_admission import service_api_account_admission
from domain.log_deletion import (
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    InvalidLogDeletionFilterError,
    LogDeletionActorType,
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
    ensure_naive_utc_datetime,
    normalize_aware_utc_to_naive,
)
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import ServiceApiAccountRequestContext
from services.log_deletion.contracts import (
    CreateLogDeletionTaskCommand,
    LogDeletionTaskRecord,
)
from services.log_deletion.errors import (
    LogDeletionApiDisabledAppError,
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionExecutorNotConfiguredError,
    LogDeletionInvalidFilterAppError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
    LogDeletionUnsupportedAppModeAppError,
)
from services.log_deletion.settings_service import AppLogDeletionTarget

UUIDString = Annotated[str, WithJsonSchema({"format": "uuid", "type": "string"})]


class ServiceConversationLogDeletionRequest(BaseModel):
    """Strict no-default filter payload for conversation/chatflow/completion log deletion."""

    model_config = ConfigDict(extra="forbid")

    start: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 start timestamp.")
    end: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 end timestamp.")
    annotation_status: ConversationAnnotationFilter = Field(
        ...,
        description="Annotation scope filter ('annotated', 'not_annotated', or 'all').",
    )
    end_user_session_ids: list[str] = Field(
        ...,
        description="Explicit external end-user session IDs (pass [] for unrestricted).",
    )
    account_ids: list[UUID] = Field(
        ...,
        description="Explicit workspace account UUIDs (pass [] for unrestricted).",
    )


class ServiceWorkflowLogDeletionRequest(BaseModel):
    """Strict no-default filter payload for workflow log deletion."""

    model_config = ConfigDict(extra="forbid")

    created_at__after: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 start timestamp.")
    created_at__before: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 end timestamp.")
    status: WorkflowTerminalStatus | None = Field(
        ...,
        description="Terminal workflow status filter, or explicit null for all terminal statuses.",
    )
    end_user_session_ids: list[str] = Field(
        ...,
        description="Explicit external end-user session IDs (pass [] for unrestricted).",
    )
    account_ids: list[UUID] = Field(
        ...,
        description="Explicit workspace account UUIDs (pass [] for unrestricted).",
    )


class ServiceAgentLogDeletionRequest(BaseModel):
    """Filter this Agent's non-debug conversations across all sources.

    Include conversations from users in either list. Pass [] for both lists to include all users.
    """

    model_config = ConfigDict(extra="forbid")

    start: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 start timestamp.")
    end: AwareDatetime = Field(..., description="Inclusive UTC ISO-8601 end timestamp.")
    end_user_session_ids: list[str] = Field(
        ...,
        description="External end-user session IDs. For Service API conversations, use the values supplied as 'user'.",
    )
    account_ids: list[UUID] = Field(
        ...,
        description="Workspace account UUIDs for conversations started by members, including those in Explore.",
    )


class ServiceLogDeletionTaskListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, le=99999, description="Page number (1-indexed).")
    limit: int = Field(default=20, ge=1, le=100, description="Number of deletion tasks per page.")


class ServiceLogDeletionPreviewResponse(ResponseModel):
    log_count: int | None = Field(
        description="Estimated number of eligible live conversations or workflow runs, or null if timed out."
    )
    row_count: int | None = Field(
        description="Estimated number of eligible live messages or workflow runs, or null if timed out."
    )


class ServiceLogDeletionTaskResponse(ResponseModel):
    task_id: UUIDString
    app_id: UUIDString
    log_kind: LogDeletionKind
    actor_type: LogDeletionActorType
    requested_by: UUIDString = Field(
        description=(
            "Initiating account UUID for Console requests, or workspace owner attribution UUID for Service API calls."
        )
    )
    status: LogDeletionStatus
    cancel_requested: bool
    filters: dict[str, JsonValue]
    cutoff_at: str
    estimated_count: int | None
    deleted_log_count: int
    deleted_row_count: int
    skipped_count: int
    attempt: int
    error_code: str | None
    error_message: str | None
    created_at: str
    started_at: str | None
    completed_at: str | None
    updated_at: str


class ServiceLogDeletionTaskListResponse(ResponseModel):
    data: list[ServiceLogDeletionTaskResponse]
    total: int
    page: int
    limit: int
    has_more: bool


register_schema_models(
    service_api_ns,
    ServiceConversationLogDeletionRequest,
    ServiceWorkflowLogDeletionRequest,
    ServiceAgentLogDeletionRequest,
    ServiceLogDeletionTaskListQuery,
)
register_response_schema_models(
    service_api_ns,
    ServiceLogDeletionPreviewResponse,
    ServiceLogDeletionTaskResponse,
    ServiceLogDeletionTaskListResponse,
)


def _format_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_naive_utc_datetime(value).replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _serialize_task(record: LogDeletionTaskRecord) -> dict[str, object]:
    cutoff_at = _format_utc_iso(record.cutoff_at)
    created_at = _format_utc_iso(record.created_at)
    updated_at = _format_utc_iso(record.updated_at)
    assert cutoff_at is not None
    assert created_at is not None
    assert updated_at is not None
    return dump_response(
        ServiceLogDeletionTaskResponse,
        {
            "task_id": record.task_id,
            "app_id": record.app_id,
            "log_kind": record.log_kind,
            "actor_type": record.actor_type,
            "requested_by": record.requested_by,
            "status": record.status,
            "cancel_requested": record.cancel_requested,
            "filters": record.filters.to_snapshot(),
            "cutoff_at": cutoff_at,
            "estimated_count": record.estimated_count,
            "deleted_log_count": record.deleted_log_count,
            "deleted_row_count": record.deleted_row_count,
            "skipped_count": record.skipped_count,
            "attempt": record.attempt,
            "error_code": record.error_code,
            "error_message": record.error_message,
            "created_at": created_at,
            "started_at": _format_utc_iso(record.started_at),
            "completed_at": _format_utc_iso(record.completed_at),
            "updated_at": updated_at,
        },
    )


def _parse_strict_json_body[ModelT: BaseModel](model: type[ModelT]) -> ModelT:
    raw = request.get_json(silent=True)
    if not isinstance(raw, Mapping):
        raise InvalidArgumentError("Request body must be a JSON object.")
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise InvalidArgumentError(json.dumps(errors)) from None


def _parse_list_query() -> ServiceLogDeletionTaskListQuery:
    raw = request.args.to_dict(flat=True)
    try:
        return ServiceLogDeletionTaskListQuery.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise InvalidArgumentError(json.dumps(errors)) from None


def _build_conversation_filters(payload: ServiceConversationLogDeletionRequest) -> ConversationLogDeletionFilters:
    try:
        return ConversationLogDeletionFilters.parse(
            start=normalize_aware_utc_to_naive(payload.start, field_name="start"),
            end=normalize_aware_utc_to_naive(payload.end, field_name="end"),
            annotation_status=payload.annotation_status,
            end_user_session_ids=payload.end_user_session_ids,
            account_ids=[str(account_id) for account_id in payload.account_ids],
        )
    except InvalidLogDeletionFilterError as exc:
        raise InvalidArgumentError(str(exc)) from exc


def _build_workflow_filters(payload: ServiceWorkflowLogDeletionRequest) -> WorkflowLogDeletionFilters:
    try:
        return WorkflowLogDeletionFilters.parse(
            created_at_after=normalize_aware_utc_to_naive(payload.created_at__after, field_name="created_at__after"),
            created_at_before=normalize_aware_utc_to_naive(payload.created_at__before, field_name="created_at__before"),
            status=payload.status,
            end_user_session_ids=payload.end_user_session_ids,
            account_ids=[str(account_id) for account_id in payload.account_ids],
        )
    except InvalidLogDeletionFilterError as exc:
        raise InvalidArgumentError(str(exc)) from exc


def _build_agent_filters(payload: ServiceAgentLogDeletionRequest) -> AgentLogDeletionFilters:
    try:
        return AgentLogDeletionFilters.parse(
            start=normalize_aware_utc_to_naive(payload.start, field_name="start"),
            end=normalize_aware_utc_to_naive(payload.end, field_name="end"),
            end_user_session_ids=payload.end_user_session_ids,
            account_ids=[str(account_id) for account_id in payload.account_ids],
        )
    except InvalidLogDeletionFilterError as exc:
        raise InvalidArgumentError(str(exc)) from exc


def _authorize_service_api_log_deletion(
    context: ServiceApiAccountRequestContext,
    expected_kind: LogDeletionKind,
) -> AppLogDeletionTarget:
    try:
        return application_services().log_deletion_settings.authorize_service_api_access(
            tenant_id=context.tenant_id,
            app_id=context.app_id,
            expected_log_kind=expected_kind,
        )
    except LogDeletionAppNotFoundError as exc:
        raise AppNotFoundError() from exc
    except LogDeletionUnsupportedAppModeAppError as exc:
        raise LogDeletionUnsupportedAppModeHTTPError(str(exc)) from exc
    except LogDeletionApiDisabledAppError as exc:
        raise ApiLogDeletionDisabledHTTPError(str(exc)) from exc
    except LogDeletionPaidPlanRequiredAppError as exc:
        raise PaidPlanRequiredError(str(exc)) from exc
    except LogDeletionEntitlementUnavailableError as exc:
        raise ServiceUnavailableError(str(exc)) from exc


def _handle_preview(
    context: ServiceApiAccountRequestContext,
    target: AppLogDeletionTarget,
    expected_kind: LogDeletionKind,
    filters: LogDeletionFilters,
) -> dict[str, object]:
    try:
        preview = application_services().log_deletion_tasks.preview_logs(
            tenant_id=context.tenant_id,
            app_id=context.app_id,
            app_mode=target.mode,
            log_kind=expected_kind,
            filters=filters,
        )
    except LogDeletionUnsupportedAppModeAppError as exc:
        raise LogDeletionUnsupportedAppModeHTTPError(str(exc)) from exc
    except LogDeletionInvalidFilterAppError as exc:
        raise InvalidArgumentError(str(exc)) from exc
    except LogDeletionExecutorNotConfiguredError as exc:
        raise ServiceUnavailableError(str(exc)) from exc
    return dump_response(
        ServiceLogDeletionPreviewResponse,
        {"log_count": preview.log_count, "row_count": preview.row_count},
    )


def _handle_create(
    context: ServiceApiAccountRequestContext,
    target: AppLogDeletionTarget,
    expected_kind: LogDeletionKind,
    filters: LogDeletionFilters,
) -> tuple[dict[str, object], HTTPStatus]:
    command = CreateLogDeletionTaskCommand(
        tenant_id=context.tenant_id,
        app_id=context.app_id,
        app_mode=target.mode,
        log_kind=expected_kind,
        actor_type=LogDeletionActorType.SERVICE_API_TOKEN,
        requested_by=context.account_id,
        filters=filters,
    )
    try:
        created = application_services().log_deletion_tasks.create_task(command)
    except LogDeletionUnsupportedAppModeAppError as exc:
        raise LogDeletionUnsupportedAppModeHTTPError(str(exc)) from exc
    except LogDeletionInvalidFilterAppError as exc:
        raise InvalidArgumentError(str(exc)) from exc
    except LogDeletionTaskInProgressError as exc:
        raise LogDeletionTaskInProgressHTTPError(str(exc)) from exc
    return _serialize_task(created), HTTPStatus.ACCEPTED


def _handle_list(context: ServiceApiAccountRequestContext, expected_kind: LogDeletionKind) -> dict[str, object]:
    _authorize_service_api_log_deletion(context, expected_kind)
    query = _parse_list_query()
    page = application_services().log_deletion_tasks.list_tasks(
        tenant_id=context.tenant_id,
        app_id=context.app_id,
        log_kind=expected_kind,
        page=query.page,
        limit=query.limit,
    )
    return dump_response(
        ServiceLogDeletionTaskListResponse,
        {
            "data": [_serialize_task(item) for item in page.items],
            "total": page.total,
            "page": page.page,
            "limit": page.limit,
            "has_more": page.has_more,
        },
    )


def _handle_get(
    context: ServiceApiAccountRequestContext,
    expected_kind: LogDeletionKind,
    task_id: UUID,
) -> dict[str, object]:
    _authorize_service_api_log_deletion(context, expected_kind)
    try:
        record = application_services().log_deletion_tasks.get_task(
            tenant_id=context.tenant_id,
            app_id=context.app_id,
            task_id=str(task_id),
        )
    except LogDeletionTaskNotFoundError as exc:
        raise LogDeletionTaskNotFoundHTTPError(str(exc)) from exc
    if record.log_kind is not expected_kind:
        raise LogDeletionTaskNotFoundHTTPError("Log deletion task not found.")
    return _serialize_task(record)


def _handle_cancel(
    context: ServiceApiAccountRequestContext,
    expected_kind: LogDeletionKind,
    task_id: UUID,
) -> dict[str, object]:
    _authorize_service_api_log_deletion(context, expected_kind)
    try:
        existing = application_services().log_deletion_tasks.get_task(
            tenant_id=context.tenant_id,
            app_id=context.app_id,
            task_id=str(task_id),
        )
        if existing.log_kind is not expected_kind:
            raise LogDeletionTaskNotFoundHTTPError("Log deletion task not found.")
        canceled = application_services().log_deletion_tasks.cancel_task(
            tenant_id=context.tenant_id,
            app_id=context.app_id,
            task_id=str(task_id),
        )
    except LogDeletionTaskNotFoundError as exc:
        raise LogDeletionTaskNotFoundHTTPError(str(exc)) from exc
    except LogDeletionTaskNotCancelableAppError as exc:
        raise LogDeletionTaskNotCancelableHTTPError(str(exc)) from exc
    return _serialize_task(canceled)


_COMMON_LOG_DELETION_ERRORS = (
    ApiLogDeletionDisabledHTTPError,
    PaidPlanRequiredError,
    LogDeletionUnsupportedAppModeHTTPError,
    ServiceUnavailableError,
)


_FILE_CLEANUP_NOTICE = (
    "Download any files you need first. Log deletion is permanent and may also remove uploaded or generated files. "
    "Links and images in saved annotations or other completed workflow runs may break."
)


# ---------------------------------------------------------------------------
# Conversation / Chatflow / Completion Log Deletions
# ---------------------------------------------------------------------------


@service_api_ns.route("/conversation-log-deletions/preview")
class ServiceConversationLogDeletionPreviewApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("preview_conversation_log_deletions")
    @service_api_ns.doc(
        summary="Preview Conversation Log Deletion",
        description="Count eligible live conversations and messages matching explicit deletion filters.",
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceConversationLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.OK,
        "Preview counts computed successfully",
        service_api_ns.models[ServiceLogDeletionPreviewResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.CONVERSATION)
        payload = _parse_strict_json_body(ServiceConversationLogDeletionRequest)
        return _handle_preview(context, target, LogDeletionKind.CONVERSATION, _build_conversation_filters(payload))


@service_api_ns.route("/conversation-log-deletions")
class ServiceConversationLogDeletionListApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskInProgressHTTPError)
    @service_api_ns.doc("create_conversation_log_deletion")
    @service_api_ns.doc(
        summary="Create Conversation Log Deletion Task",
        description=f"Submit an asynchronous task to delete live conversation logs.\n\n{_FILE_CLEANUP_NOTICE}",
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceConversationLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.ACCEPTED,
        "Log deletion task accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> tuple[dict[str, object], HTTPStatus]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.CONVERSATION)
        payload = _parse_strict_json_body(ServiceConversationLogDeletionRequest)
        return _handle_create(context, target, LogDeletionKind.CONVERSATION, _build_conversation_filters(payload))

    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("list_conversation_log_deletions")
    @service_api_ns.doc(
        summary="List Conversation Log Deletion Tasks",
        description="List durable conversation log deletion task history for this application.",
        tags=["Log Deletions"],
        params=query_params_from_model(ServiceLogDeletionTaskListQuery),
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion tasks retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskListResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        return _handle_list(context, LogDeletionKind.CONVERSATION)


@service_api_ns.route("/conversation-log-deletions/<uuid:task_id>")
class ServiceConversationLogDeletionDetailApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError)
    @service_api_ns.doc("get_conversation_log_deletion")
    @service_api_ns.doc(
        summary="Get Conversation Log Deletion Task",
        description="Retrieve status and audit counters for one conversation log deletion task.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion task retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_get(context, LogDeletionKind.CONVERSATION, task_id)


@service_api_ns.route("/conversation-log-deletions/<uuid:task_id>/cancel")
class ServiceConversationLogDeletionCancelApi(Resource):
    @error_responses(
        *_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError, LogDeletionTaskNotCancelableHTTPError
    )
    @service_api_ns.doc("cancel_conversation_log_deletion")
    @service_api_ns.doc(
        summary="Cancel Conversation Log Deletion Task",
        description="Cancel a pending task immediately or request early stop before the next batch.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Cancellation accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_cancel(context, LogDeletionKind.CONVERSATION, task_id)


# ---------------------------------------------------------------------------
# Workflow Log Deletions
# ---------------------------------------------------------------------------


@service_api_ns.route("/workflow-log-deletions/preview")
class ServiceWorkflowLogDeletionPreviewApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("preview_workflow_log_deletions")
    @service_api_ns.doc(
        summary="Preview Workflow Log Deletion",
        description="Count eligible live workflow runs matching explicit deletion filters.",
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceWorkflowLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.OK,
        "Preview counts computed successfully",
        service_api_ns.models[ServiceLogDeletionPreviewResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.WORKFLOW)
        payload = _parse_strict_json_body(ServiceWorkflowLogDeletionRequest)
        return _handle_preview(context, target, LogDeletionKind.WORKFLOW, _build_workflow_filters(payload))


@service_api_ns.route("/workflow-log-deletions")
class ServiceWorkflowLogDeletionListApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskInProgressHTTPError)
    @service_api_ns.doc("create_workflow_log_deletion")
    @service_api_ns.doc(
        summary="Create Workflow Log Deletion Task",
        description=f"Submit an asynchronous task to delete live workflow logs.\n\n{_FILE_CLEANUP_NOTICE}",
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceWorkflowLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.ACCEPTED,
        "Log deletion task accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> tuple[dict[str, object], HTTPStatus]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.WORKFLOW)
        payload = _parse_strict_json_body(ServiceWorkflowLogDeletionRequest)
        return _handle_create(context, target, LogDeletionKind.WORKFLOW, _build_workflow_filters(payload))

    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("list_workflow_log_deletions")
    @service_api_ns.doc(
        summary="List Workflow Log Deletion Tasks",
        description="List durable workflow log deletion task history for this application.",
        tags=["Log Deletions"],
        params=query_params_from_model(ServiceLogDeletionTaskListQuery),
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion tasks retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskListResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        return _handle_list(context, LogDeletionKind.WORKFLOW)


@service_api_ns.route("/workflow-log-deletions/<uuid:task_id>")
class ServiceWorkflowLogDeletionDetailApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError)
    @service_api_ns.doc("get_workflow_log_deletion")
    @service_api_ns.doc(
        summary="Get Workflow Log Deletion Task",
        description="Retrieve status and audit counters for one workflow log deletion task.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion task retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_get(context, LogDeletionKind.WORKFLOW, task_id)


@service_api_ns.route("/workflow-log-deletions/<uuid:task_id>/cancel")
class ServiceWorkflowLogDeletionCancelApi(Resource):
    @error_responses(
        *_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError, LogDeletionTaskNotCancelableHTTPError
    )
    @service_api_ns.doc("cancel_workflow_log_deletion")
    @service_api_ns.doc(
        summary="Cancel Workflow Log Deletion Task",
        description="Cancel a pending task immediately or request early stop before the next batch.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Cancellation accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_cancel(context, LogDeletionKind.WORKFLOW, task_id)


# ---------------------------------------------------------------------------
# New Agent Log Deletions
# ---------------------------------------------------------------------------

_AGENT_LOG_SCOPE = (
    "This includes the Agent's own live conversations from the Web App, Service API, and Explore. "
    "Studio debug sessions and runs of workflows that call this Agent are excluded."
)


@service_api_ns.route("/agent-log-deletions/preview")
class ServiceAgentLogDeletionPreviewApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("preview_agent_log_deletions")
    @service_api_ns.doc(
        summary="Preview Agent Log Deletion",
        description=f"Count matching conversations and messages. {_AGENT_LOG_SCOPE}",
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceAgentLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.OK,
        "Preview counts computed successfully",
        service_api_ns.models[ServiceLogDeletionPreviewResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.AGENT)
        payload = _parse_strict_json_body(ServiceAgentLogDeletionRequest)
        return _handle_preview(context, target, LogDeletionKind.AGENT, _build_agent_filters(payload))


@service_api_ns.route("/agent-log-deletions")
class ServiceAgentLogDeletionListApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskInProgressHTTPError)
    @service_api_ns.doc("create_agent_log_deletion")
    @service_api_ns.doc(
        summary="Create Agent Log Deletion Task",
        description=(
            f"Schedule deletion of matching conversations and their messages. {_AGENT_LOG_SCOPE}\n\n"
            f"{_FILE_CLEANUP_NOTICE}"
        ),
        tags=["Log Deletions"],
    )
    @service_api_ns.expect(service_api_ns.models[ServiceAgentLogDeletionRequest.__name__])
    @service_api_ns.response(
        HTTPStatus.ACCEPTED,
        "Log deletion task accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext) -> tuple[dict[str, object], HTTPStatus]:
        target = _authorize_service_api_log_deletion(context, LogDeletionKind.AGENT)
        payload = _parse_strict_json_body(ServiceAgentLogDeletionRequest)
        return _handle_create(context, target, LogDeletionKind.AGENT, _build_agent_filters(payload))

    @error_responses(*_COMMON_LOG_DELETION_ERRORS)
    @service_api_ns.doc("list_agent_log_deletions")
    @service_api_ns.doc(
        summary="List Agent Log Deletion Tasks",
        description="List durable Agent log deletion task history for this application.",
        tags=["Log Deletions"],
        params=query_params_from_model(ServiceLogDeletionTaskListQuery),
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion tasks retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskListResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext) -> dict[str, object]:
        return _handle_list(context, LogDeletionKind.AGENT)


@service_api_ns.route("/agent-log-deletions/<uuid:task_id>")
class ServiceAgentLogDeletionDetailApi(Resource):
    @error_responses(*_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError)
    @service_api_ns.doc("get_agent_log_deletion")
    @service_api_ns.doc(
        summary="Get Agent Log Deletion Task",
        description="Retrieve status and audit counters for one Agent log deletion task.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Log deletion task retrieved successfully",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def get(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_get(context, LogDeletionKind.AGENT, task_id)


@service_api_ns.route("/agent-log-deletions/<uuid:task_id>/cancel")
class ServiceAgentLogDeletionCancelApi(Resource):
    @error_responses(
        *_COMMON_LOG_DELETION_ERRORS, LogDeletionTaskNotFoundHTTPError, LogDeletionTaskNotCancelableHTTPError
    )
    @service_api_ns.doc("cancel_agent_log_deletion")
    @service_api_ns.doc(
        summary="Cancel Agent Log Deletion Task",
        description="Cancel a pending task immediately or request early stop before the next batch.",
        tags=["Log Deletions"],
    )
    @service_api_ns.response(
        HTTPStatus.OK,
        "Cancellation accepted",
        service_api_ns.models[ServiceLogDeletionTaskResponse.__name__],
    )
    @service_api_account_admission
    def post(self, context: ServiceApiAccountRequestContext, task_id: UUID) -> dict[str, object]:
        return _handle_cancel(context, LogDeletionKind.AGENT, task_id)
