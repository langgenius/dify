"""Operator registration and repair of KnowledgeFS control spaces."""

import uuid
from typing import NamedTuple, Protocol

from domain.knowledge_fs.control_space import ControlSpaceSnapshot
from services.knowledge_fs.spaces.intents import KnowledgeFSControlSpaceRegistration


class KnowledgeFSControlSpaceDryRunReport(NamedTuple):
    total: int
    by_state: dict[str, int]
    irreversible_deletions: int


class ManagementStore(Protocol):
    def inventory_counts(self, tenant_id: str | None) -> tuple[tuple[str, int, int], ...]: ...
    def register(
        self, registration: KnowledgeFSControlSpaceRegistration, operation_id: str
    ) -> tuple[ControlSpaceSnapshot, bool]: ...
    def activate_registration(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        expected_resource_version: int,
        knowledge_space_id: str,
        knowledge_space_revision: int,
        operation_id: str,
    ) -> ControlSpaceSnapshot: ...


class KnowledgeFSControlSpaceManagementService:
    def __init__(self, store: ManagementStore):
        self._store = store

    def dry_run(self, *, tenant_id: str | None = None) -> KnowledgeFSControlSpaceDryRunReport:
        counts = self._store.inventory_counts(tenant_id)
        return KnowledgeFSControlSpaceDryRunReport(
            total=sum(count for _, count, _ in counts),
            by_state={state: count for state, count, _ in counts},
            irreversible_deletions=sum(irreversible for _, _, irreversible in counts),
        )

    def register(self, registration: KnowledgeFSControlSpaceRegistration) -> tuple[ControlSpaceSnapshot, bool]:
        operation_id = uuid.uuid5(
            uuid.NAMESPACE_URL, f"dify-kfs-register:{registration.tenant_id}:{registration.knowledge_space_id}"
        )
        return self._store.register(registration, str(operation_id))

    def repair_registration(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        expected_resource_version: int,
        knowledge_space_id: str,
        knowledge_space_revision: int,
    ) -> ControlSpaceSnapshot:
        operation_id = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"dify-kfs-repair:{tenant_id}:{control_space_id}:{expected_resource_version}:{knowledge_space_id}:{knowledge_space_revision}",
        )
        return self._store.activate_registration(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            expected_resource_version=expected_resource_version,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
            operation_id=str(operation_id),
        )
