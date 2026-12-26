"""Generic inner API write service and contracts for the workspace domain.

Invariants:
    - Workspace deletion removes both ``tenants`` and ``tenant_account_joins`` atomically.
    - Ownership transfer locks the workspace membership rows for update so concurrent
      transfers cannot produce zero or multiple owners.
    - Member resource transfer reassigns all workspace-scoped resource ownership columns
      and removes ``dataset_permissions`` inside a single database transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from services.workspace.inner_query_service import InnerWorkspaceMemberRecord, InnerWorkspaceRecord


class InnerWorkspaceCommandError(Exception):
    """Base application error for inner workspace write operations."""


class InnerWorkspaceNotFoundError(InnerWorkspaceCommandError):
    """Raised when a target workspace does not exist."""


class InnerWorkspaceMemberNotFoundError(InnerWorkspaceCommandError):
    """Raised when a target workspace membership or owner does not exist."""


class InnerWorkspaceMemberConflictError(InnerWorkspaceCommandError):
    """Raised when a CAS role update or ownership transfer detects a concurrent state change."""


class InnerWorkspaceValidationError(InnerWorkspaceCommandError):
    """Raised when a batch-delete or transfer input violates safety constraints."""


@dataclass(frozen=True, slots=True)
class InnerWorkspaceUpdateInput:
    """Partial update fields for a workspace."""

    name: str | None = None
    status: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkspaceMemberAddInput:
    """Input for idempotently adding an account to a workspace."""

    workspace_id: str
    account_id: str
    role: str = "normal"
    current: bool = False
    invited_by: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkspaceMemberUpdateInput:
    """Partial update fields for a workspace membership with optional CAS guard."""

    role: str | None = None
    current: bool | None = None
    expected_role: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkspaceMemberBatchDeleteInput:
    """Constrained batch-delete criteria for workspace memberships.

    At least one of ``workspace_id``, ``account_id``, or ``join_ids`` must be provided.
    """

    workspace_id: str | None = None
    account_id: str | None = None
    join_ids: tuple[str, ...] = ()
    role_neq: str | None = None


@dataclass(frozen=True, slots=True)
class InnerWorkspaceOwnershipTransferInput:
    """Input for atomically transferring workspace ownership between two members."""

    workspace_id: str
    from_account_id: str
    to_account_id: str
    from_new_role: str = "admin"


@dataclass(frozen=True, slots=True)
class InnerMemberResourceTransferResult:
    """Summary of an atomic member-to-target workspace resource ownership transfer."""

    workspace_id: str
    member_account_id: str
    target_account_id: str
    updated_rows: int
    deleted_permissions: int


class InnerWorkspaceCommandRepository(Protocol):
    """Write persistence port for inner workspace and membership operations."""

    def update_workspace(self, workspace_id: str, data: InnerWorkspaceUpdateInput) -> InnerWorkspaceRecord: ...

    def delete_workspace(self, workspace_id: str) -> None: ...

    def add_member(self, data: InnerWorkspaceMemberAddInput) -> InnerWorkspaceMemberRecord: ...

    def update_member(self, join_id: str, data: InnerWorkspaceMemberUpdateInput) -> InnerWorkspaceMemberRecord: ...

    def delete_member(self, join_id: str) -> None: ...

    def batch_delete_members(self, data: InnerWorkspaceMemberBatchDeleteInput) -> int: ...

    def transfer_ownership(
        self, data: InnerWorkspaceOwnershipTransferInput
    ) -> tuple[InnerWorkspaceMemberRecord, InnerWorkspaceMemberRecord]: ...


class InnerWorkspaceResourceTransferRepository(Protocol):
    """Cross-table persistence port for atomic workspace member resource transfer."""

    def transfer_member_resources(
        self,
        *,
        workspace_id: str,
        member_account_id: str,
        target_account_id: str | None = None,
    ) -> InnerMemberResourceTransferResult: ...


class InnerWorkspaceCommandService:
    """Thin write application service for inner workspace and membership operations."""

    def __init__(
        self,
        *,
        repository: InnerWorkspaceCommandRepository,
        resource_transfers: InnerWorkspaceResourceTransferRepository,
    ) -> None:
        self._repository = repository
        self._resource_transfers = resource_transfers

    def update_workspace(self, workspace_id: str, data: InnerWorkspaceUpdateInput) -> InnerWorkspaceRecord:
        """Partially update a workspace's name or status."""
        return self._repository.update_workspace(workspace_id, data)

    def delete_workspace(self, workspace_id: str) -> None:
        """Atomically delete a workspace and all of its membership rows."""
        self._repository.delete_workspace(workspace_id)

    def add_member(self, data: InnerWorkspaceMemberAddInput) -> InnerWorkspaceMemberRecord:
        """Idempotently add a member to a workspace."""
        return self._repository.add_member(data)

    def update_member(self, join_id: str, data: InnerWorkspaceMemberUpdateInput) -> InnerWorkspaceMemberRecord:
        """Update a workspace membership's role or current flag with optional CAS role check."""
        return self._repository.update_member(join_id, data)

    def delete_member(self, join_id: str) -> None:
        """Delete a single workspace membership row by join ID."""
        self._repository.delete_member(join_id)

    def batch_delete_members(self, data: InnerWorkspaceMemberBatchDeleteInput) -> int:
        """Delete workspace memberships matching constrained criteria.

        Preconditions:
            At least one of ``workspace_id``, ``account_id``, or ``join_ids`` is non-empty.
        Postconditions:
            Deletes matching rows and returns the deleted row count; raises
            ``InnerWorkspaceValidationError`` when all scope keys are empty.
        """
        if data.workspace_id is None and data.account_id is None and not data.join_ids:
            raise InnerWorkspaceValidationError("at least one of workspace_id, account_id, or join_ids is required")
        return self._repository.batch_delete_members(data)

    def transfer_ownership(
        self, data: InnerWorkspaceOwnershipTransferInput
    ) -> tuple[InnerWorkspaceMemberRecord, InnerWorkspaceMemberRecord]:
        """Atomically transfer workspace ownership from ``from_account_id`` to ``to_account_id``.

        Preconditions:
            ``from_account_id != to_account_id`` and ``from_new_role != 'owner'``.
        Postconditions:
            Returns ``(demoted_former_owner, promoted_new_owner)`` after commit.
        """
        if data.from_account_id == data.to_account_id:
            raise InnerWorkspaceValidationError("from_account_id and to_account_id must differ")
        if data.from_new_role == "owner":
            raise InnerWorkspaceValidationError("from_new_role cannot be owner")
        return self._repository.transfer_ownership(data)

    def transfer_member_resources(
        self,
        *,
        workspace_id: str,
        member_account_id: str,
        target_account_id: str | None = None,
    ) -> InnerMemberResourceTransferResult:
        """Atomically reassign workspace resources owned by ``member_account_id`` to ``target_account_id``.

        Preconditions:
            ``workspace_id`` and ``member_account_id`` are canonical UUID strings.
        Postconditions:
            Reassigns all workspace-scoped resource ownership columns in one transaction and
            deletes ``dataset_permissions`` for ``member_account_id``.
        """
        return self._resource_transfers.transfer_member_resources(
            workspace_id=workspace_id,
            member_account_id=member_account_id,
            target_account_id=target_account_id,
        )
