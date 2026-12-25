"""State and registration invariants for KnowledgeFS control spaces."""

from collections.abc import Mapping
from datetime import datetime
from typing import NamedTuple

from enums.knowledge_fs import KnowledgeFSControlSpaceState


class ControlSpaceSnapshot(NamedTuple):
    tenant_id: str
    id: str
    provisioning_key: str
    state: KnowledgeFSControlSpaceState
    resource_version: int
    lifecycle_operation_id: str | None
    knowledge_space_id: str | None
    knowledge_space_revision: int
    deletion_irreversible_at: datetime | None


class KnowledgeFSControlSpaceLifecycleError(RuntimeError):
    """Base error for a rejected local control-space lifecycle operation."""


class KnowledgeFSControlSpaceNotFoundError(KnowledgeFSControlSpaceLifecycleError):
    pass


class KnowledgeFSControlSpaceVersionConflictError(KnowledgeFSControlSpaceLifecycleError):
    pass


class KnowledgeFSInvalidLifecycleTransitionError(KnowledgeFSControlSpaceLifecycleError):
    pass


class KnowledgeFSSpaceRegistrationConflictError(KnowledgeFSControlSpaceLifecycleError):
    pass


class KnowledgeFSWorkspaceDeletionBlockedError(KnowledgeFSControlSpaceLifecycleError):
    def __init__(self, control_space_ids: tuple[str, ...], reason: str = "non-terminal KnowledgeFS control-spaces"):
        self.control_space_ids = control_space_ids
        super().__init__(f"Workspace deletion is blocked by {reason}")


_ALLOWED_TRANSITIONS: Mapping[KnowledgeFSControlSpaceState, frozenset[KnowledgeFSControlSpaceState]] = {
    KnowledgeFSControlSpaceState.PROVISIONING: frozenset(
        {
            KnowledgeFSControlSpaceState.ACTIVE,
            KnowledgeFSControlSpaceState.DELETING,
            KnowledgeFSControlSpaceState.ERROR,
        }
    ),
    KnowledgeFSControlSpaceState.ACTIVE: frozenset(
        {KnowledgeFSControlSpaceState.DELETING, KnowledgeFSControlSpaceState.ERROR}
    ),
    KnowledgeFSControlSpaceState.DELETING: frozenset(
        {KnowledgeFSControlSpaceState.DELETED, KnowledgeFSControlSpaceState.ERROR}
    ),
    KnowledgeFSControlSpaceState.ERROR: frozenset(
        {
            KnowledgeFSControlSpaceState.PROVISIONING,
            KnowledgeFSControlSpaceState.ACTIVE,
            KnowledgeFSControlSpaceState.DELETING,
        }
    ),
    KnowledgeFSControlSpaceState.DELETED: frozenset(),
}


def validate_transition(
    control_space: ControlSpaceSnapshot,
    *,
    expected_resource_version: int,
    new_state: KnowledgeFSControlSpaceState,
    knowledge_space_id: str | None,
    knowledge_space_revision: int | None,
) -> None:
    if control_space.resource_version != expected_resource_version:
        raise KnowledgeFSControlSpaceVersionConflictError("KnowledgeFS control-space resource version changed")
    if control_space.deletion_irreversible_at is not None and new_state in {
        KnowledgeFSControlSpaceState.ACTIVE,
        KnowledgeFSControlSpaceState.PROVISIONING,
    }:
        raise KnowledgeFSInvalidLifecycleTransitionError(
            "KnowledgeFS control-space deletion is irreversible and cannot be recovered"
        )
    if new_state not in _ALLOWED_TRANSITIONS[control_space.state]:
        raise KnowledgeFSInvalidLifecycleTransitionError(
            f"Cannot transition KnowledgeFS control-space from {control_space.state} to {new_state}"
        )

    registered_space_id = control_space.knowledge_space_id
    if registered_space_id is not None and knowledge_space_id not in {None, registered_space_id}:
        raise KnowledgeFSSpaceRegistrationConflictError("KnowledgeFS Space registration is immutable")
    effective_space_id = knowledge_space_id or registered_space_id
    if new_state is KnowledgeFSControlSpaceState.ACTIVE and effective_space_id is None:
        raise KnowledgeFSSpaceRegistrationConflictError("An active control-space must have a KnowledgeFS Space ID")
    if knowledge_space_revision is not None and knowledge_space_revision < control_space.knowledge_space_revision:
        raise KnowledgeFSControlSpaceVersionConflictError("KnowledgeFS Space revision moved backwards")
