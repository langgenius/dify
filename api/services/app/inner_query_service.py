"""Generic inner API read service and contracts for the app domain (apps, sites, API tokens).

Invariant:
    API token read projections never echo raw secret token strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from services.inner_query_types import PageResult, SortOrder, dedupe_ids


class AppSortField(StrEnum):
    CREATED_AT = "created_at"
    NAME = "name"
    ID = "id"


class InnerMessageEffectiveStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class InnerAppRecord:
    """Read projection of a Dify application."""

    id: str
    tenant_id: str
    name: str
    description: str
    mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    enable_site: bool
    enable_api: bool
    app_model_config_id: str | None
    workflow_id: str | None
    status: str
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerAppSearchParams:
    """Filter, sort, and pagination parameters for inner app search."""

    id_in: tuple[str, ...] | None = None
    id_not_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    status: str | None = None
    mode_in: tuple[str, ...] | None = None
    name_icontains: str | None = None
    enable_site: bool | None = None
    has_workflow: bool | None = None
    has_app_model_config: bool | None = None
    app_model_config_id: str | None = None
    sort_by: AppSortField = AppSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = 0
    limit: int = 20
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerSiteRecord:
    """Read projection of a published web app site configuration."""

    id: str
    app_id: str
    title: str
    code: str | None
    status: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    description: str | None
    copyright: str | None
    privacy_policy: str | None
    custom_disclaimer: str
    default_language: str
    show_workflow_steps: bool
    use_icon_as_answer_icon: bool
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerSiteListParams:
    """Filter parameters for listing sites."""

    app_ids: tuple[str, ...] = ()
    code: str | None = None
    status: str | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class InnerApiTokenRecord:
    """Read projection of an API token without echoing the raw secret."""

    id: str
    type: str
    app_id: str | None
    tenant_id: str | None
    last_used_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class InnerAppModelConfigRecord:
    """Read projection of an app model config with optional large payload fields."""

    id: str
    app_id: str
    provider: str | None
    model_id: str | None
    model: str | None
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime
    configs: Any | None = None
    agent_mode: str | None = None


@dataclass(frozen=True, slots=True)
class InnerAppModelConfigSearchParams:
    id_in: tuple[str, ...] | None = None
    app_id: str | None = None
    provider: str | None = None
    model_id: str | None = None
    agent_mode_contains: str | None = None
    include_configs: bool = False
    include_agent_mode: bool = False
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerMessageRecord:
    """Read projection of a message execution log row."""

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
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerMessageSearchParams:
    app_id_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    app_name_icontains: str | None = None
    exclude_deleted_apps: bool = False
    workflow_run_id_in: tuple[str, ...] | None = None
    workflow_run_id_is_null: bool | None = None
    app_mode_in: tuple[str, ...] | None = None
    invoke_from_in: tuple[str, ...] | None = None
    status: str | None = None
    status_in: tuple[str, ...] | None = None
    has_error: bool | None = None
    effective_error: bool | None = None
    effective_status_in: tuple[InnerMessageEffectiveStatus, ...] | None = None
    from_account_id: str | None = None
    from_end_user_id: str | None = None
    actor_id_in: tuple[str, ...] | None = None
    created_at_gte: datetime | None = None
    created_at_lt: datetime | None = None
    cursor_created_at: datetime | None = None
    cursor_id: str | None = None
    sort_order: SortOrder = SortOrder.DESC
    limit: int = 50
    include_count: bool = False


@dataclass(frozen=True, slots=True)
class InnerMessageKeysetResult:
    items: tuple[InnerMessageRecord, ...]
    total: int | None
    limit: int


class InnerAppQueryRepository(Protocol):
    """Read-only persistence port for inner app, site, and API token queries."""

    def search_apps(self, params: InnerAppSearchParams) -> PageResult[InnerAppRecord]: ...

    def batch_get_apps(self, ids: Sequence[str]) -> tuple[InnerAppRecord, ...]: ...

    def get_app(self, app_id: str) -> InnerAppRecord | None: ...

    def list_sites(self, params: InnerSiteListParams) -> tuple[InnerSiteRecord, ...]: ...

    def get_site(self, site_id: str) -> InnerSiteRecord | None: ...

    def lookup_api_token(self, token: str) -> InnerApiTokenRecord | None: ...

    def get_api_token(self, token_id: str) -> InnerApiTokenRecord | None: ...

    def search_app_model_configs(
        self, params: InnerAppModelConfigSearchParams
    ) -> PageResult[InnerAppModelConfigRecord]: ...

    def search_messages(self, params: InnerMessageSearchParams) -> InnerMessageKeysetResult: ...


class InnerAppQueryService:
    """Thin read-only application service for inner app, site, and API token queries."""

    def __init__(self, *, repository: InnerAppQueryRepository) -> None:
        self._repository = repository

    def search_apps(self, params: InnerAppSearchParams) -> PageResult[InnerAppRecord]:
        """Search apps with generic filters, sorting, and offset pagination.

        Preconditions:
            ``params.offset >= 0`` and ``params.limit >= 1``.
        Postconditions:
            Returns a ``PageResult`` of ``InnerAppRecord``.
        """
        return self._repository.search_apps(params)

    def batch_get_apps(self, ids: Sequence[str]) -> tuple[InnerAppRecord, ...]:
        """Fetch apps matching the deduplicated ``ids`` sequence.

        Preconditions:
            ``ids`` contains canonical UUID strings.
        Postconditions:
            Returns matching ``InnerAppRecord`` items; empty input avoids persistence I/O.
        """
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_apps(unique_ids)

    def get_app(self, app_id: str) -> InnerAppRecord | None:
        """Fetch a single app by ID."""
        return self._repository.get_app(app_id)

    def list_sites(self, params: InnerSiteListParams) -> tuple[InnerSiteRecord, ...]:
        """List sites matching optional app IDs, code, and status filters."""
        return self._repository.list_sites(params)

    def get_site(self, site_id: str) -> InnerSiteRecord | None:
        """Fetch a single site by ID."""
        return self._repository.get_site(site_id)

    def lookup_api_token(self, token: str) -> InnerApiTokenRecord | None:
        """Resolve an API token record by its secret token value without echoing the secret."""
        if not token:
            return None
        return self._repository.lookup_api_token(token)

    def get_api_token(self, token_id: str) -> InnerApiTokenRecord | None:
        """Fetch a single API token record by ID without echoing the secret."""
        return self._repository.get_api_token(token_id)

    def search_app_model_configs(
        self, params: InnerAppModelConfigSearchParams
    ) -> PageResult[InnerAppModelConfigRecord]:
        """Search app model configs with optional large-field projection."""
        return self._repository.search_app_model_configs(params)

    def search_messages(self, params: InnerMessageSearchParams) -> InnerMessageKeysetResult:
        """Search messages with keyset pagination and optional count."""
        return self._repository.search_messages(params)
