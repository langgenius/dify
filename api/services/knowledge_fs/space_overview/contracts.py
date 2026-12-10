"""The overview of an Agent Knowledge Base: statistics, query outcomes, inventory, health,
findings that need attention, and recent activity.

Records hold what KnowledgeFS reported, already validated. ``SpaceOverviewGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.space_access.contracts import SpaceGrant


class KnowledgeFSOverviewWindow(StrEnum):
    """How far back the overview counts."""

    LAST_24_HOURS = "24h"
    LAST_7_DAYS = "7d"
    LAST_30_DAYS = "30d"


class KnowledgeFSOverviewHealthState(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class KnowledgeFSAttentionActionKind(StrEnum):
    OPEN_RESOURCE = "open-resource"
    REVIEW_PERMISSIONS = "review-permissions"
    REVIEW_MODELS = "review-models"


class KnowledgeFSAttentionResourceType(StrEnum):
    KNOWLEDGE_SPACE = "knowledge-space"
    DOCUMENT = "document"
    SOURCE = "source"
    FAILED_QUERY = "failed-query"


class KnowledgeFSAttentionRule(StrEnum):
    STALE_SOURCE = "stale-source"
    FAILED_DOCUMENT = "failed-document"
    LOW_QUALITY_QUERY = "low-quality-query"
    PERMISSION_READINESS = "permission-readiness"
    MODEL_READINESS = "model-readiness"


class KnowledgeFSAttentionSeverity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class KnowledgeFSAttentionStatus(StrEnum):
    ACTIVE = "active"
    DISMISSED = "dismissed"
    RESOLVED = "resolved"


class KnowledgeFSActivityAction(StrEnum):
    QUERY_REQUESTED = "query.requested"
    QUERY_COMPLETED = "query.completed"
    QUERY_FAILED = "query.failed"
    DOCUMENT_PUBLISHED = "document.published"
    DOCUMENT_FAILED = "document.failed"
    SOURCE_SYNCED = "source.synced"
    SOURCE_FAILED = "source.failed"
    SETTINGS_UPDATED = "settings.updated"
    PERMISSION_UPDATED = "permission.updated"
    PROFILE_PUBLISHED = "profile.published"
    WORKER_FAILED = "worker.failed"


class KnowledgeFSActivityActorType(StrEnum):
    MEMBER = "member"
    SYSTEM = "system"


class KnowledgeFSActivityResourceType(StrEnum):
    KNOWLEDGE_SPACE = "knowledge-space"
    QUERY = "query"
    DOCUMENT = "document"
    SOURCE = "source"
    PERMISSION = "permission"
    PROFILE = "profile"
    PUBLICATION = "publication"
    WORKER = "worker"


class KnowledgeFSActivityResult(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILURE = "failure"
    CANCELED = "canceled"


@dataclass(frozen=True, slots=True)
class StatsWindow:
    answer_rate: float
    answered_query_count: int
    query_count: int
    since: datetime


@dataclass(frozen=True, slots=True)
class CurrentStats:
    fresh_source_count: int
    knowledge_count: int
    latest_source_sync_at: datetime | None
    linked_app_count: int
    source_count: int
    stale_source_count: int


@dataclass(frozen=True, slots=True)
class BaseStats:
    """What KnowledgeFS counts for a knowledge base; the console adds the apps Dify links to it."""

    current: CurrentStats
    generated_at: datetime
    knowledge_space_id: str
    windows: Mapping[KnowledgeFSOverviewWindow, StatsWindow]


@dataclass(frozen=True, slots=True)
class QueryOutcomeCounts:
    answer_rate: float
    answered: int
    low_confidence: int
    no_evidence: int
    query_count: int


@dataclass(frozen=True, slots=True)
class QueryOutcomeBucket:
    answered: int
    end_at: datetime
    low_confidence: int
    no_evidence: int
    query_count: int
    start_at: datetime


@dataclass(frozen=True, slots=True)
class QueryOutcomes:
    buckets: tuple[QueryOutcomeBucket, ...]
    current: QueryOutcomeCounts
    generated_at: datetime
    knowledge_space_id: str
    previous: QueryOutcomeCounts
    previous_since: datetime
    since: datetime
    window: KnowledgeFSOverviewWindow


@dataclass(frozen=True, slots=True)
class CountComparison:
    change_rate: float | None
    previous_value: int
    value: int


@dataclass(frozen=True, slots=True)
class RateComparison:
    change_percentage_points: float
    previous_value: float
    value: float


@dataclass(frozen=True, slots=True)
class OverviewStats:
    """The headline numbers of a knowledge base over one window, compared with the window before."""

    answer_rate: RateComparison
    documents: int
    fresh_source_count: int
    freshness_seconds: int | None
    generated_at: datetime
    knowledge_space_id: str
    latest_source_sync_at: datetime | None
    linked_apps: int
    queries: CountComparison
    source_count: int
    stale_source_count: int
    window: KnowledgeFSOverviewWindow


@dataclass(frozen=True, slots=True)
class SourceCategories:
    crawl: int
    online_documents: int
    online_drives: int
    uploads: int


@dataclass(frozen=True, slots=True)
class InventoryDelta:
    added_last_7d: int
    total: int


@dataclass(frozen=True, slots=True)
class IndexCoverage:
    indexed: int
    percentage: float
    total: int


@dataclass(frozen=True, slots=True)
class Inventory:
    generated_at: datetime
    graph_entities: InventoryDelta
    graph_relations: InventoryDelta
    index_coverage: IndexCoverage
    knowledge_space_id: str
    source_categories: SourceCategories


@dataclass(frozen=True, slots=True)
class HealthComponent:
    codes: tuple[str, ...]
    state: KnowledgeFSOverviewHealthState


@dataclass(frozen=True, slots=True)
class HealthComponents:
    index: HealthComponent
    ingestion: HealthComponent
    profile_publication: HealthComponent
    query_availability: HealthComponent
    source_freshness: HealthComponent
    worker_readiness: HealthComponent


@dataclass(frozen=True, slots=True)
class Health:
    components: HealthComponents
    generated_at: datetime
    knowledge_space_id: str
    state: KnowledgeFSOverviewHealthState


@dataclass(frozen=True, slots=True)
class AttentionAction:
    kind: KnowledgeFSAttentionActionKind
    resource_id: str | None
    resource_type: KnowledgeFSAttentionResourceType


@dataclass(frozen=True, slots=True)
class AttentionEvidence:
    code: str
    observed_at: datetime
    value: float | str | None


@dataclass(frozen=True, slots=True)
class AttentionResource:
    id: str
    type: KnowledgeFSAttentionResourceType


@dataclass(frozen=True, slots=True)
class Attention:
    """One finding about a knowledge base that someone should look at."""

    action: AttentionAction
    dismissed_until: datetime | None
    evidence: tuple[AttentionEvidence, ...]
    issue_key: str
    knowledge_space_id: str
    resource: AttentionResource
    revision: int
    rule_id: KnowledgeFSAttentionRule
    severity: KnowledgeFSAttentionSeverity
    status: KnowledgeFSAttentionStatus
    title: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AttentionList:
    data: tuple[Attention, ...]


@dataclass(frozen=True, slots=True)
class ActivityActor:
    id: str | None
    type: KnowledgeFSActivityActorType


@dataclass(frozen=True, slots=True)
class ActivityResource:
    id: str | None
    type: KnowledgeFSActivityResourceType


@dataclass(frozen=True, slots=True)
class Activity:
    action: KnowledgeFSActivityAction
    actor: ActivityActor
    details: Mapping[str, bool | float | str]
    id: str
    occurred_at: datetime
    resource: ActivityResource
    result: KnowledgeFSActivityResult


@dataclass(frozen=True, slots=True)
class ActivityPage:
    data: tuple[Activity, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ActivityFilter:
    """Which activity to list; every filter left ``None`` is not applied."""

    action: KnowledgeFSActivityAction | None
    actor_id: str | None
    actor_type: KnowledgeFSActivityActorType | None
    cursor: str | None
    from_at: datetime | None
    limit: int
    resource_type: KnowledgeFSActivityResourceType | None
    result: KnowledgeFSActivityResult | None
    to_at: datetime | None


class SpaceOverviewGateway(Protocol):
    def get_stats(self, *, grant: SpaceGrant) -> BaseStats: ...

    def get_query_outcomes(self, *, grant: SpaceGrant, window: KnowledgeFSOverviewWindow) -> QueryOutcomes: ...

    def get_inventory(self, *, grant: SpaceGrant) -> Inventory: ...

    def list_attention(self, *, grant: SpaceGrant, include_dismissed: bool, limit: int) -> AttentionList: ...

    def list_activity(self, *, grant: SpaceGrant, activity_filter: ActivityFilter) -> ActivityPage: ...

    def get_health(self, *, grant: SpaceGrant) -> Health: ...


class LinkedApps(Protocol):
    def count_active(self, *, workspace_id: str, account_id: str, control_space_id: str) -> int:
        """Count the apps actively linked to the knowledge base the account can read.

        Raises ``KnowledgeFSSpaceNotFoundError`` or ``KnowledgeFSAccessDeniedError`` as space access does.
        """
        ...
