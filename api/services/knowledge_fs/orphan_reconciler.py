"""Conservative local/remote reconciliation for KnowledgeFS control-spaces."""

from __future__ import annotations

import uuid
from typing import NamedTuple, Protocol

from domain.knowledge_fs.control_space import (
    ControlSpaceSnapshot,
    KnowledgeFSControlSpaceNotFoundError,
    KnowledgeFSControlSpaceVersionConflictError,
)
from enums.knowledge_fs import KnowledgeFSControlSpaceState
from services.knowledge_fs.control_space_commands import KnowledgeFSControlSpaceCommandService
from services.knowledge_fs.lifecycle_port import (
    KnowledgeFSLifecycleRemotePort,
)


class OrphanStore(Protocol):
    def reconciliation_candidates(
        self, limit: int
    ) -> tuple[tuple[ControlSpaceSnapshot, ...], set[tuple[str, str]]]: ...
    def activate_registration(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        expected_resource_version: int,
        knowledge_space_id: str,
        knowledge_space_revision: int,
        operation_id: str,
        expected_snapshot: ControlSpaceSnapshot,
    ) -> ControlSpaceSnapshot: ...


class KnowledgeFSOrphanReport(NamedTuple):
    repaired_control_space_ids: tuple[str, ...]
    remote_orphan_space_ids: tuple[str, ...]
    local_missing_remote_ids: tuple[str, ...]
    cleanup_control_space_ids: tuple[str, ...]


class KnowledgeFSOrphanReconciler:
    """Match tenant-scoped provisioning keys and repair unchanged snapshots."""

    def __init__(
        self,
        store: OrphanStore,
        remote: KnowledgeFSLifecycleRemotePort,
        commands: KnowledgeFSControlSpaceCommandService,
    ):
        self._store = store
        self._remote = remote
        self._commands = commands

    def reconcile(self, *, limit: int = 500, apply_repairs: bool = True) -> KnowledgeFSOrphanReport:
        local_spaces, local_keys = self._store.reconciliation_candidates(limit)
        control_space_by_tenant: dict[str, str] = {}
        for space in local_spaces:
            control_space_by_tenant.setdefault(space.tenant_id, space.id)
        remote_by_key = {
            (tenant_id, space.provisioning_key): space
            for tenant_id, control_space_id in sorted(control_space_by_tenant.items())
            for space in self._remote.list_spaces(namespace_id=tenant_id, control_space_id=control_space_id)
            if space.namespace_id == tenant_id
        }
        repaired: list[str] = []
        local_missing: list[str] = []
        cleanup: list[str] = []
        for snapshot in local_spaces:
            remote_space = remote_by_key.get((snapshot.tenant_id, snapshot.provisioning_key))
            if apply_repairs and (
                remote_space is not None
                and snapshot.state is KnowledgeFSControlSpaceState.PROVISIONING
                and snapshot.deletion_irreversible_at is None
            ):
                operation_id = snapshot.lifecycle_operation_id or str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"dify-kfs-orphan:{snapshot.tenant_id}:{snapshot.id}:{snapshot.resource_version}",
                    )
                )
                try:
                    self._store.activate_registration(
                        tenant_id=snapshot.tenant_id,
                        control_space_id=snapshot.id,
                        expected_resource_version=snapshot.resource_version,
                        knowledge_space_id=remote_space.knowledge_space_id,
                        knowledge_space_revision=remote_space.revision,
                        operation_id=operation_id,
                        expected_snapshot=snapshot,
                    )
                except (KnowledgeFSControlSpaceNotFoundError, KnowledgeFSControlSpaceVersionConflictError):
                    continue
                repaired.append(snapshot.id)
                continue
            if apply_repairs and snapshot.state is KnowledgeFSControlSpaceState.DELETING:
                operation_id = str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"dify-kfs-orphan-cleanup:{snapshot.tenant_id}:{snapshot.id}",
                    )
                )
                try:
                    result = self._commands.request_deletion(
                        tenant_id=snapshot.tenant_id,
                        control_space_id=snapshot.id,
                        operation_id=operation_id,
                        idempotency_key=f"orphan-cleanup:{snapshot.tenant_id}:{snapshot.id}",
                    )
                except (KnowledgeFSControlSpaceNotFoundError, KnowledgeFSControlSpaceVersionConflictError):
                    continue
                if result.scheduled:
                    cleanup.append(snapshot.id)
                continue
            if snapshot.knowledge_space_id is not None and remote_space is None:
                local_missing.append(snapshot.id)

        remote_orphans = [remote.knowledge_space_id for key, remote in remote_by_key.items() if key not in local_keys]
        return KnowledgeFSOrphanReport(
            repaired_control_space_ids=tuple(sorted(repaired)),
            remote_orphan_space_ids=tuple(sorted(remote_orphans)),
            local_missing_remote_ids=tuple(sorted(local_missing)),
            cleanup_control_space_ids=tuple(sorted(cleanup)),
        )


__all__ = ["KnowledgeFSOrphanReconciler", "KnowledgeFSOrphanReport"]
