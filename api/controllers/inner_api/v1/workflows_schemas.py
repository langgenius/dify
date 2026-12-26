"""Pydantic payloads, query params, and response models for inner API v1 workflow and log endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from fields.base import ResponseModel
from libs.helper import to_timestamp
from services.app.inner_query_service import (
    InnerAppModelConfigRecord,
    InnerMessageEffectiveStatus,
    InnerMessageRecord,
)
from services.inner_query_types import SortOrder
from services.workflow.inner_query_service import (
    InnerWorkflowAppLogRecord,
    InnerWorkflowRecord,
    InnerWorkflowRunRecord,
    InnerWorkflowToolProviderRecord,
    WorkflowSortField,
    WorkflowSourceMatchMode,
)


def _opt_ts(value: datetime | None) -> int | None:
    return None if value is None else to_timestamp(value)


class InnerWorkflowSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id: UUID | None = None
    app_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    version: str | None = Field(default=None, max_length=255)
    version_neq: str | None = Field(default=None, max_length=255)
    version_gt: str | None = Field(default=None, max_length=255)
    graph_contains: str | None = Field(default=None, max_length=255)
    graph_contains_any: list[str] | None = Field(default=None, max_length=100)
    include_graph: bool = False
    include_environment_variables: bool = False
    sort_by: WorkflowSortField = WorkflowSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerWorkflowBatchGetPayload(BaseModel):
    ids: list[UUID] = Field(default_factory=list, max_length=1000)
    include_graph: bool = False
    include_environment_variables: bool = False


class InnerWorkflowDetailQuery(BaseModel):
    include_graph: bool = False
    include_environment_variables: bool = False


class InnerWorkflowResponse(ResponseModel):
    id: str
    tenant_id: str
    app_id: str
    type: str
    version: str
    version_number: int | None
    marked_name: str
    marked_comment: str
    created_by: str
    updated_by: str | None
    created_at: int
    updated_at: int
    graph: str | None
    environment_variables: str | None

    @classmethod
    def from_record(cls, record: InnerWorkflowRecord) -> InnerWorkflowResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            app_id=record.app_id,
            type=record.type,
            version=record.version,
            version_number=record.version_number,
            marked_name=record.marked_name,
            marked_comment=record.marked_comment,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
            graph=record.graph,
            environment_variables=record.environment_variables,
        )


class InnerWorkflowSearchResponse(ResponseModel):
    items: list[InnerWorkflowResponse]
    total: int | None
    offset: int
    limit: int


class InnerWorkflowListResponse(ResponseModel):
    items: list[InnerWorkflowResponse]


class InnerToolWorkflowProviderQuery(BaseModel):
    tenant_id: UUID | None = None


class InnerToolWorkflowProviderResponse(ResponseModel):
    id: str
    tenant_id: str
    user_id: str
    app_id: str
    name: str
    label: str
    version: str
    description: str
    parameter_configuration: str
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerWorkflowToolProviderRecord) -> InnerToolWorkflowProviderResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            user_id=record.user_id,
            app_id=record.app_id,
            name=record.name,
            label=record.label,
            version=record.version,
            description=record.description,
            parameter_configuration=record.parameter_configuration,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerWorkflowRunSearchPayload(BaseModel):
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=5000)
    app_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    app_name_icontains: str | None = Field(default=None, max_length=255)
    type_in: list[str] | None = Field(default=None, max_length=32)
    triggered_from_in: list[str] | None = Field(default=None, max_length=32)
    invocation_source_in: list[str] | None = Field(default=None, max_length=32)
    source_match_mode: WorkflowSourceMatchMode = WorkflowSourceMatchMode.AND
    status_in: list[str] | None = Field(default=None, max_length=32)
    created_by_in: list[UUID] | None = Field(default=None, max_length=1000)
    created_at_gte: int | None = Field(default=None, ge=0)
    created_at_lt: int | None = Field(default=None, ge=0)
    cursor_created_at: datetime | None = Field(
        default=None,
        description="Lossless ISO-8601 cursor timestamp from previous page's next_cursor_created_at",
    )
    cursor_id: UUID | None = None
    include_payload: bool = False
    sort_order: SortOrder = SortOrder.DESC
    limit: int = Field(default=50, ge=1, le=500)
    include_count: bool = False


class InnerWorkflowRunResponse(ResponseModel):
    id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    type: str
    triggered_from: str
    version: str
    status: str
    error: str | None
    elapsed_time: float
    total_tokens: int
    total_steps: int | None
    created_by_role: str
    created_by: str
    created_at: int
    finished_at: int | None
    inputs: str | None
    outputs: str | None

    @classmethod
    def from_record(cls, record: InnerWorkflowRunRecord) -> InnerWorkflowRunResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            app_id=record.app_id,
            workflow_id=record.workflow_id,
            type=record.type,
            triggered_from=record.triggered_from,
            version=record.version,
            status=record.status,
            error=record.error,
            elapsed_time=record.elapsed_time,
            total_tokens=record.total_tokens,
            total_steps=record.total_steps,
            created_by_role=record.created_by_role,
            created_by=record.created_by,
            created_at=to_timestamp(record.created_at),
            finished_at=_opt_ts(record.finished_at),
            inputs=record.inputs,
            outputs=record.outputs,
        )


class InnerWorkflowRunSearchResponse(ResponseModel):
    items: list[InnerWorkflowRunResponse]
    total: int | None
    limit: int
    next_cursor_created_at: str | None
    next_cursor_id: str | None


class InnerWorkflowAppLogSearchPayload(BaseModel):
    workflow_run_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    created_from_in: list[str] | None = Field(default=None, max_length=32)
    limit: int = Field(default=200, ge=1, le=1000)


class InnerWorkflowAppLogResponse(ResponseModel):
    id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    workflow_run_id: str
    created_from: str
    created_by_role: str
    created_by: str
    created_at: int

    @classmethod
    def from_record(cls, record: InnerWorkflowAppLogRecord) -> InnerWorkflowAppLogResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            app_id=record.app_id,
            workflow_id=record.workflow_id,
            workflow_run_id=record.workflow_run_id,
            created_from=record.created_from,
            created_by_role=record.created_by_role,
            created_by=record.created_by,
            created_at=to_timestamp(record.created_at),
        )


class InnerWorkflowAppLogListResponse(ResponseModel):
    items: list[InnerWorkflowAppLogResponse]


class InnerAppModelConfigSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=1000)
    app_id: UUID | None = None
    provider: str | None = Field(default=None, max_length=255)
    model_id: str | None = Field(default=None, max_length=255)
    agent_mode_contains: str | None = Field(default=None, max_length=255)
    include_configs: bool = False
    include_agent_mode: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerAppModelConfigResponse(ResponseModel):
    id: str
    app_id: str
    provider: str | None
    model_id: str | None
    model: str | None
    created_by: str | None
    updated_by: str | None
    created_at: int
    updated_at: int
    configs: Any | None
    agent_mode: str | None

    @classmethod
    def from_record(cls, record: InnerAppModelConfigRecord) -> InnerAppModelConfigResponse:
        return cls(
            id=record.id,
            app_id=record.app_id,
            provider=record.provider,
            model_id=record.model_id,
            model=record.model,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
            configs=record.configs,
            agent_mode=record.agent_mode,
        )


class InnerAppModelConfigSearchResponse(ResponseModel):
    items: list[InnerAppModelConfigResponse]
    total: int | None
    offset: int
    limit: int


class InnerMessageSearchPayload(BaseModel):
    app_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=5000)
    app_name_icontains: str | None = Field(default=None, max_length=255)
    exclude_deleted_apps: bool = False
    workflow_run_id_in: list[UUID] | None = Field(default=None, max_length=5000)
    workflow_run_id_is_null: bool | None = None
    app_mode_in: list[str] | None = Field(default=None, max_length=32)
    invoke_from_in: list[str] | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, max_length=32)
    status_in: list[str] | None = Field(default=None, max_length=32)
    has_error: bool | None = None
    effective_error: bool | None = None
    effective_status_in: list[InnerMessageEffectiveStatus] | None = Field(default=None, max_length=3)
    from_account_id: UUID | None = None
    from_end_user_id: UUID | None = None
    actor_id_in: list[UUID] | None = Field(default=None, max_length=5000)
    created_at_gte: int | None = Field(default=None, ge=0)
    created_at_lt: int | None = Field(default=None, ge=0)
    cursor_created_at: datetime | None = Field(
        default=None,
        description="Lossless ISO-8601 cursor timestamp from previous page's next_cursor_created_at",
    )
    cursor_id: UUID | None = None
    sort_order: SortOrder = SortOrder.DESC
    limit: int = Field(default=50, ge=1, le=500)
    include_count: bool = False


class InnerMessageResponse(ResponseModel):
    id: str
    app_id: str
    conversation_id: str
    workflow_run_id: str | None
    app_mode: str | None
    invoke_from: str | None
    status: str
    error: str | None
    from_source: str
    from_account_id: str | None
    from_end_user_id: str | None
    message_tokens: int
    answer_tokens: int
    provider_response_latency: float
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerMessageRecord) -> InnerMessageResponse:
        return cls(
            id=record.id,
            app_id=record.app_id,
            conversation_id=record.conversation_id,
            workflow_run_id=record.workflow_run_id,
            app_mode=record.app_mode,
            invoke_from=record.invoke_from,
            status=record.status,
            error=record.error,
            from_source=record.from_source,
            from_account_id=record.from_account_id,
            from_end_user_id=record.from_end_user_id,
            message_tokens=record.message_tokens,
            answer_tokens=record.answer_tokens,
            provider_response_latency=record.provider_response_latency,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerMessageSearchResponse(ResponseModel):
    items: list[InnerMessageResponse]
    total: int | None
    limit: int
    next_cursor_created_at: str | None
    next_cursor_id: str | None
