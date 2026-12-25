"""Generic inner API read service and contracts for workflows, workflow runs, app logs, and tool workflow providers.

Invariant:
    Large JSON/text fields (``workflows.graph``, ``workflows.environment_variables``,
    ``workflow_runs.graph/inputs/outputs``) are omitted by default unless the caller
    explicitly opts in via projection flags.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.inner_query_types import PageResult, SortOrder, dedupe_ids


class WorkflowSortField(StrEnum):
    VERSION = "version"
    CREATED_AT = "created_at"
    ID = "id"


class WorkflowSourceMatchMode(StrEnum):
    AND = "and"
    OR = "or"


@dataclass(frozen=True, slots=True)
class InnerWorkflowRecord:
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
    created_at: datetime
    updated_at: datetime
    graph: str | None = None
    environment_variables: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkflowSearchParams:
    id_in: tuple[str, ...] | None = None
    tenant_id: str | None = None
    app_id_in: tuple[str, ...] | None = None
    version: str | None = None
    version_neq: str | None = None
    version_gt: str | None = None
    graph_contains: str | None = None
    graph_contains_any: tuple[str, ...] | None = None
    include_graph: bool = False
    include_environment_variables: bool = False
    sort_by: WorkflowSortField = WorkflowSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerWorkflowToolProviderRecord:
    id: str
    tenant_id: str
    user_id: str
    app_id: str
    name: str
    label: str
    version: str
    description: str
    parameter_configuration: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerWorkflowRunRecord:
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
    created_at: datetime
    finished_at: datetime | None
    inputs: str | None = None
    outputs: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkflowRunSearchParams:
    tenant_id_in: tuple[str, ...] | None = None
    app_id_in: tuple[str, ...] | None = None
    app_name_icontains: str | None = None
    type_in: tuple[str, ...] | None = None
    triggered_from_in: tuple[str, ...] | None = None
    invocation_source_in: tuple[str, ...] | None = None
    source_match_mode: WorkflowSourceMatchMode = WorkflowSourceMatchMode.AND
    status_in: tuple[str, ...] | None = None
    created_by_in: tuple[str, ...] | None = None
    created_at_gte: datetime | None = None
    created_at_lt: datetime | None = None
    cursor_created_at: datetime | None = None
    cursor_id: str | None = None
    include_payload: bool = False
    sort_order: SortOrder = SortOrder.DESC
    limit: int = 50
    include_count: bool = False


@dataclass(frozen=True, slots=True)
class KeysetResult[T]:
    items: tuple[T, ...]
    total: int | None
    limit: int


@dataclass(frozen=True, slots=True)
class InnerWorkflowAppLogRecord:
    id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    workflow_run_id: str
    created_from: str
    created_by_role: str
    created_by: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class InnerWorkflowAppLogSearchParams:
    workflow_run_id_in: tuple[str, ...] | None = None
    created_from_in: tuple[str, ...] | None = None
    limit: int = 200


class InnerWorkflowQueryRepository(Protocol):
    """Read-only persistence port for inner workflow, run, log, and tool-workflow-provider queries."""

    def search_workflows(self, params: InnerWorkflowSearchParams) -> PageResult[InnerWorkflowRecord]: ...

    def batch_get_workflows(
        self,
        ids: Sequence[str],
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> tuple[InnerWorkflowRecord, ...]: ...

    def get_workflow(
        self,
        workflow_id: str,
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> InnerWorkflowRecord | None: ...

    def get_tool_workflow_provider(
        self, provider_id: str, *, tenant_id: str | None = None
    ) -> InnerWorkflowToolProviderRecord | None: ...

    def search_workflow_runs(self, params: InnerWorkflowRunSearchParams) -> KeysetResult[InnerWorkflowRunRecord]: ...

    def search_workflow_app_logs(
        self, params: InnerWorkflowAppLogSearchParams
    ) -> tuple[InnerWorkflowAppLogRecord, ...]: ...


class InnerWorkflowQueryService:
    """Thin read-only application service for inner workflow queries."""

    def __init__(self, *, repository: InnerWorkflowQueryRepository) -> None:
        self._repository = repository

    def search_workflows(self, params: InnerWorkflowSearchParams) -> PageResult[InnerWorkflowRecord]:
        return self._repository.search_workflows(params)

    def batch_get_workflows(
        self,
        ids: Sequence[str],
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> tuple[InnerWorkflowRecord, ...]:
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_workflows(
            unique_ids,
            include_graph=include_graph,
            include_environment_variables=include_environment_variables,
        )

    def get_workflow(
        self,
        workflow_id: str,
        *,
        include_graph: bool = False,
        include_environment_variables: bool = False,
    ) -> InnerWorkflowRecord | None:
        return self._repository.get_workflow(
            workflow_id,
            include_graph=include_graph,
            include_environment_variables=include_environment_variables,
        )

    def get_tool_workflow_provider(
        self, provider_id: str, *, tenant_id: str | None = None
    ) -> InnerWorkflowToolProviderRecord | None:
        return self._repository.get_tool_workflow_provider(provider_id, tenant_id=tenant_id)

    def search_workflow_runs(self, params: InnerWorkflowRunSearchParams) -> KeysetResult[InnerWorkflowRunRecord]:
        return self._repository.search_workflow_runs(params)

    def search_workflow_app_logs(
        self, params: InnerWorkflowAppLogSearchParams
    ) -> tuple[InnerWorkflowAppLogRecord, ...]:
        return self._repository.search_workflow_app_logs(params)
