"""Durable inputs and receipts shared by the lifecycle commands and their store."""

from datetime import datetime
from enum import StrEnum
from typing import NamedTuple

from enums.knowledge_fs import KnowledgeFSControlSpaceState, KnowledgeFSControlSpaceVisibility
from models.knowledge_fs import (
    KnowledgeFSModelSelectionIntentPayload,
    KnowledgeFSRetrievalProfileIntentPayload,
)


class ControlSpaceStateChange(NamedTuple):
    """Materialized transition times and states, independent of mutable ORM identities."""

    previous: KnowledgeFSControlSpaceState
    entered_at: datetime
    current: KnowledgeFSControlSpaceState
    changed_at: datetime


class KnowledgeFSControlSpaceRegistration(NamedTuple):
    tenant_id: str
    owner_account_id: str
    provisioning_key: str
    knowledge_space_id: str
    knowledge_space_revision: int


class KnowledgeFSProvisionIntent(NamedTuple):
    tenant_id: str
    owner_account_id: str
    provisioning_key: str
    operation_id: str
    idempotency_key: str
    name: str
    slug: str
    icon: str | None
    description: str | None
    model_intent: KnowledgeFSModelSelectionIntentPayload | None
    profile_intent: KnowledgeFSRetrievalProfileIntentPayload | None
    visibility: KnowledgeFSControlSpaceVisibility = KnowledgeFSControlSpaceVisibility.ONLY_ME
    member_account_ids: tuple[str, ...] = ()
    upgrade_job_id: str | None = None


class KnowledgeFSProvisionIntentResult(NamedTuple):
    control_space_id: str
    state: KnowledgeFSControlSpaceState
    outbox_id: str
    model_setup_required: bool


class DeletionOutcome(StrEnum):
    CREATED = "created"
    REACTIVATED = "reactivated"
    REPLAYED = "replayed"
    IN_PROGRESS = "in_progress"
    ALREADY_DELETED = "already_deleted"


class KnowledgeFSDeletionIntentResult(NamedTuple):
    control_space_id: str
    operation_id: str | None
    outbox_id: str | None
    outcome: DeletionOutcome

    @property
    def scheduled(self) -> bool:
        return self.outcome in (DeletionOutcome.CREATED, DeletionOutcome.REACTIVATED)


class KnowledgeFSControlSpaceIntentConflictError(RuntimeError):
    """An idempotency identity was reused for a different lifecycle intent."""
