"""Generic inner API read service and contracts for the workspace domain.

Invariant:
    Workspace projections do not expose encryption keys and do not implicitly join
    workspace owners; callers compose membership and account facts explicitly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.inner_query_types import PageResult, SortOrder, dedupe_ids


class WorkspaceSortField(StrEnum):
    CREATED_AT = "created_at"
    NAME = "name"
    ID = "id"


class WorkspaceMemberSortField(StrEnum):
    CREATED_AT = "created_at"
    ID = "id"


@dataclass(frozen=True, slots=True)
class InnerWorkspaceRecord:
    """Read projection of a workspace (tenant)."""

    id: str
    name: str
    plan: str
    status: str
    custom_config: str | None
    encrypt_public_key: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerWorkspaceSearchParams:
    """Filter, sort, and pagination parameters for inner workspace search."""

    id_in: tuple[str, ...] | None = None
    name: str | None = None
    name_ieq: str | None = None
    name_icontains: str | None = None
    status: str | None = None
    created_at_gte: datetime | None = None
    sort_by: WorkspaceSortField = WorkspaceSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = 0
    limit: int = 20
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerWorkspaceMemberRecord:
    """Read projection of a tenant-account membership row."""

    id: str
    tenant_id: str
    account_id: str
    role: str
    current: bool
    invited_by: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerWorkspaceMemberSearchParams:
    """Filter, sort, and pagination parameters for inner workspace membership search."""

    workspace_id_in: tuple[str, ...] | None = None
    account_id_in: tuple[str, ...] | None = None
    role: str | None = None
    invited_by: str | None = None
    current: bool | None = None
    sort_by: WorkspaceMemberSortField = WorkspaceMemberSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.ASC
    offset: int = 0
    limit: int = 50
    include_count: bool = True


class InnerWorkspaceQueryRepository(Protocol):
    """Read-only persistence port for inner workspace and membership queries."""

    def search_workspaces(self, params: InnerWorkspaceSearchParams) -> PageResult[InnerWorkspaceRecord]: ...

    def batch_get_workspaces(self, ids: Sequence[str]) -> tuple[InnerWorkspaceRecord, ...]: ...

    def get_workspace(self, workspace_id: str) -> InnerWorkspaceRecord | None: ...

    def search_members(self, params: InnerWorkspaceMemberSearchParams) -> PageResult[InnerWorkspaceMemberRecord]: ...


class InnerWorkspaceQueryService:
    """Thin read-only application service for inner workspace and membership queries."""

    def __init__(self, *, repository: InnerWorkspaceQueryRepository) -> None:
        self._repository = repository

    def search_workspaces(self, params: InnerWorkspaceSearchParams) -> PageResult[InnerWorkspaceRecord]:
        """Search workspaces with generic filters, sorting, and pagination.

        Preconditions:
            ``params.offset >= 0`` and ``params.limit >= 1``.
        Postconditions:
            Returns a ``PageResult`` of ``InnerWorkspaceRecord``.
        """
        return self._repository.search_workspaces(params)

    def batch_get_workspaces(self, ids: Sequence[str]) -> tuple[InnerWorkspaceRecord, ...]:
        """Fetch workspaces matching the deduplicated ``ids`` sequence.

        Preconditions:
            ``ids`` contains canonical UUID strings.
        Postconditions:
            Returns matching ``InnerWorkspaceRecord`` items; empty input avoids persistence I/O.
        """
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_workspaces(unique_ids)

    def get_workspace(self, workspace_id: str) -> InnerWorkspaceRecord | None:
        """Fetch a single workspace by ID.

        Preconditions:
            ``workspace_id`` is a canonical UUID string.
        Postconditions:
            Returns the ``InnerWorkspaceRecord`` if found, otherwise ``None``.
        """
        return self._repository.get_workspace(workspace_id)

    def search_members(self, params: InnerWorkspaceMemberSearchParams) -> PageResult[InnerWorkspaceMemberRecord]:
        """Search workspace memberships with generic filters, sorting, and pagination.

        Preconditions:
            ``params.offset >= 0`` and ``params.limit >= 1``.
        Postconditions:
            Returns a ``PageResult`` of ``InnerWorkspaceMemberRecord``.
        """
        return self._repository.search_members(params)
