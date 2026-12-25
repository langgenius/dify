"""Use cases for provisioning, deletion and workspace cleanup."""

import uuid
from collections.abc import Callable
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSControlSpaceVisibility
from services.knowledge_fs.spaces.intents import (
    DeletionOutcome,
    KnowledgeFSControlSpaceIntentConflictError,
    KnowledgeFSDeletionIntentResult,
    KnowledgeFSProvisionIntent,
    KnowledgeFSProvisionIntentResult,
)
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError, validate_member_account_ids


class ControlSpaceCommandStore(Protocol):
    def create_provision_intent(self, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult: ...
    def request_deletion(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        operation_id: str,
        idempotency_key: str,
    ) -> KnowledgeFSDeletionIntentResult: ...
    def workspace_space_ids(self, tenant_id: str) -> tuple[str, ...]: ...
    def assert_workspace_deletion_allowed(self, *, tenant_id: str) -> None: ...
    def finalize_workspace_deletion(self, *, tenant_id: str) -> int: ...


class KnowledgeFSControlSpaceCommandService:
    def __init__(
        self,
        store: ControlSpaceCommandStore,
        invalidate_tokens: Callable[[str], bool | None],
    ) -> None:
        self._store = store
        self._invalidate_tokens = invalidate_tokens

    def create_provision_intent(self, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult:
        validate_member_account_ids(owner_account_id=intent.owner_account_id, account_ids=intent.member_account_ids)
        if bool(intent.member_account_ids) != (intent.visibility is KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS):
            raise KnowledgeFSControlPlaneInvariantError("Initial members must match partial member visibility")
        return self._store.create_provision_intent(intent)

    def request_deletion(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        operation_id: str,
        idempotency_key: str,
    ) -> KnowledgeFSDeletionIntentResult:
        """Use the same durable path for single, batch, and workspace cleanup."""

        result = self._store.request_deletion(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
        )
        # Evict only after commit, so an intervening request cannot refill from an uncommitted deletion.
        # Authentication also checks the live key and scope atomically if eviction fails or races.
        if result.outcome is DeletionOutcome.CREATED:
            self._invalidate_tokens(tenant_id)
        return result

    def request_workspace_cleanup(self, *, tenant_id: str) -> tuple[KnowledgeFSDeletionIntentResult, ...]:
        """Enumerate independent control-spaces; never hard-delete them with the workspace."""

        control_space_ids = self._store.workspace_space_ids(tenant_id)
        commands: list[KnowledgeFSDeletionIntentResult] = []
        for control_space_id in control_space_ids:
            operation_id = str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"dify-kfs-workspace-cleanup:{tenant_id}:{control_space_id}")
            )
            commands.append(
                self.request_deletion(
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    operation_id=operation_id,
                    idempotency_key=f"workspace-cleanup:{tenant_id}:{control_space_id}",
                )
            )
        return tuple(commands)

    def assert_workspace_deletion_allowed(self, *, tenant_id: str) -> None:
        self._store.assert_workspace_deletion_allowed(tenant_id=tenant_id)

    def finalize_workspace_deletion(self, *, tenant_id: str) -> int:
        return self._store.finalize_workspace_deletion(tenant_id=tenant_id)


__all__ = [
    "KnowledgeFSControlSpaceCommandService",
    "KnowledgeFSControlSpaceIntentConflictError",
    "KnowledgeFSDeletionIntentResult",
    "KnowledgeFSProvisionIntent",
    "KnowledgeFSProvisionIntentResult",
]
