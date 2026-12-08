"""KnowledgeFS adapter of the overview use cases, and the count of apps Dify links to a knowledge base."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.space_overview.contracts import (
    ActivityFilter,
    ActivityPage,
    AttentionList,
    BaseStats,
    Health,
    Inventory,
    KnowledgeFSActivityAction,
    KnowledgeFSActivityActorType,
    KnowledgeFSActivityResourceType,
    KnowledgeFSActivityResult,
    KnowledgeFSAttentionActionKind,
    KnowledgeFSAttentionResourceType,
    KnowledgeFSAttentionRule,
    KnowledgeFSAttentionSeverity,
    KnowledgeFSAttentionStatus,
    KnowledgeFSOverviewHealthState,
    KnowledgeFSOverviewWindow,
    QueryOutcomes,
)


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _StatsWindowReply(_Reply):
    answer_rate: float = Field(ge=0, le=1)
    answered_query_count: int = Field(ge=0)
    query_count: int = Field(ge=0)
    since: datetime


class _CurrentStatsReply(_Reply):
    fresh_source_count: int = Field(ge=0)
    knowledge_count: int = Field(ge=0)
    latest_source_sync_at: datetime | None = None
    linked_app_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    stale_source_count: int = Field(ge=0)


class _BaseStatsReply(_Reply):
    current: _CurrentStatsReply
    generated_at: datetime
    knowledge_space_id: str
    windows: dict[KnowledgeFSOverviewWindow, _StatsWindowReply]


class _OutcomeCountsReply(_Reply):
    answer_rate: float = Field(ge=0, le=1)
    answered: int = Field(ge=0)
    low_confidence: int = Field(ge=0)
    no_evidence: int = Field(ge=0)
    query_count: int = Field(ge=0)


class _OutcomeBucketReply(_Reply):
    answered: int = Field(ge=0)
    end_at: datetime
    low_confidence: int = Field(ge=0)
    no_evidence: int = Field(ge=0)
    query_count: int = Field(ge=0)
    start_at: datetime


class _QueryOutcomesReply(_Reply):
    buckets: list[_OutcomeBucketReply]
    current: _OutcomeCountsReply
    generated_at: datetime
    knowledge_space_id: str
    previous: _OutcomeCountsReply
    previous_since: datetime
    since: datetime
    window: KnowledgeFSOverviewWindow


class _SourceCategoriesReply(_Reply):
    crawl: int = Field(ge=0)
    online_documents: int = Field(ge=0)
    online_drives: int = Field(ge=0)
    uploads: int = Field(ge=0)


class _InventoryDeltaReply(_Reply):
    added_last_7d: int = Field(ge=0, validation_alias=AliasChoices("added_last_7d", "addedLast7d"))
    total: int = Field(ge=0)


class _IndexCoverageReply(_Reply):
    indexed: int = Field(ge=0)
    percentage: float = Field(ge=0, le=100)
    total: int = Field(ge=0)


class _InventoryReply(_Reply):
    generated_at: datetime
    graph_entities: _InventoryDeltaReply
    graph_relations: _InventoryDeltaReply
    index_coverage: _IndexCoverageReply
    knowledge_space_id: str
    source_categories: _SourceCategoriesReply


class _HealthComponentReply(_Reply):
    codes: list[str]
    state: KnowledgeFSOverviewHealthState


class _HealthComponentsReply(_Reply):
    index: _HealthComponentReply
    ingestion: _HealthComponentReply
    profile_publication: _HealthComponentReply
    query_availability: _HealthComponentReply
    source_freshness: _HealthComponentReply
    worker_readiness: _HealthComponentReply


class _HealthReply(_Reply):
    components: _HealthComponentsReply
    generated_at: datetime
    knowledge_space_id: str
    state: KnowledgeFSOverviewHealthState


class _AttentionActionReply(_Reply):
    kind: KnowledgeFSAttentionActionKind
    resource_id: str | None = None
    resource_type: KnowledgeFSAttentionResourceType


class _AttentionEvidenceReply(_Reply):
    code: str
    observed_at: datetime
    value: float | str | None = None


class _AttentionResourceReply(_Reply):
    id: str
    type: KnowledgeFSAttentionResourceType


class _AttentionReply(_Reply):
    action: _AttentionActionReply
    dismissed_until: datetime | None = None
    evidence: list[_AttentionEvidenceReply]
    issue_key: str
    knowledge_space_id: str
    resource: _AttentionResourceReply
    revision: int = Field(ge=1)
    rule_id: KnowledgeFSAttentionRule
    severity: KnowledgeFSAttentionSeverity
    status: KnowledgeFSAttentionStatus
    title: str
    updated_at: datetime


class _AttentionListReply(_Reply):
    data: list[_AttentionReply] = Field(validation_alias=AliasChoices("data", "items"))


class _ActivityActorReply(_Reply):
    id: str | None = None
    type: KnowledgeFSActivityActorType


class _ActivityResourceReply(_Reply):
    id: str | None = None
    type: KnowledgeFSActivityResourceType


class _ActivityReply(_Reply):
    action: KnowledgeFSActivityAction
    actor: _ActivityActorReply
    details: dict[str, bool | float | str]
    id: str
    occurred_at: datetime
    resource: _ActivityResourceReply
    result: KnowledgeFSActivityResult


class _ActivityPageReply(_Reply):
    data: list[_ActivityReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


_BASE_STATS = TypeAdapter(BaseStats)
_QUERY_OUTCOMES = TypeAdapter(QueryOutcomes)
_INVENTORY = TypeAdapter(Inventory)
_HEALTH = TypeAdapter(Health)
_ATTENTION_LIST = TypeAdapter(AttentionList)
_ACTIVITY_PAGE = TypeAdapter(ActivityPage)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump())
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid overview reply") from error


def _wire_time(value: datetime) -> str:
    # A time without a zone is read in the server's zone, as the console always has.
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _activity_query(activity_filter: ActivityFilter) -> tuple[tuple[str, str], ...]:
    items: tuple[tuple[str, str | None], ...] = (
        ("action", activity_filter.action),
        ("actorId", activity_filter.actor_id),
        ("actorType", activity_filter.actor_type),
        ("cursor", activity_filter.cursor),
        ("from", None if activity_filter.from_at is None else _wire_time(activity_filter.from_at)),
        ("limit", str(activity_filter.limit)),
        ("resourceType", activity_filter.resource_type),
        ("result", activity_filter.result),
        ("to", None if activity_filter.to_at is None else _wire_time(activity_filter.to_at)),
    )
    return tuple((name, str(value)) for name, value in items if value is not None)


class RemoteSpaceOverviewGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def get_stats(self, *, grant: SpaceGrant) -> BaseStats:
        return _read(_BaseStatsReply, _BASE_STATS, self._remote.json(grant=grant))

    def get_query_outcomes(self, *, grant: SpaceGrant, window: KnowledgeFSOverviewWindow) -> QueryOutcomes:
        return _read(
            _QueryOutcomesReply, _QUERY_OUTCOMES, self._remote.json(grant=grant, query=(("window", window.value),))
        )

    def get_inventory(self, *, grant: SpaceGrant) -> Inventory:
        return _read(_InventoryReply, _INVENTORY, self._remote.json(grant=grant))

    def list_attention(self, *, grant: SpaceGrant, include_dismissed: bool, limit: int) -> AttentionList:
        query = (("includeDismissed", str(include_dismissed).lower()), ("limit", str(limit)))
        return _read(_AttentionListReply, _ATTENTION_LIST, self._remote.json(grant=grant, query=query))

    def list_activity(self, *, grant: SpaceGrant, activity_filter: ActivityFilter) -> ActivityPage:
        return _read(
            _ActivityPageReply,
            _ACTIVITY_PAGE,
            self._remote.json(grant=grant, query=_activity_query(activity_filter)),
        )

    def get_health(self, *, grant: SpaceGrant) -> Health:
        return _read(_HealthReply, _HEALTH, self._remote.json(grant=grant))


class ActiveAppCounter(Protocol):
    def count_active(self, *, tenant_id: str, actor_account_id: str, control_space_id: str) -> int: ...


class AppBindingLinkedApps:
    """Counts linked apps with the app binding rules, which check read access to the knowledge base first."""

    def __init__(self, *, load_counter: Callable[[], ActiveAppCounter]) -> None:
        self._load_counter = load_counter

    def count_active(self, *, workspace_id: str, account_id: str, control_space_id: str) -> int:
        try:
            return self._load_counter().count_active(
                tenant_id=workspace_id, actor_account_id=account_id, control_space_id=control_space_id
            )
        except KnowledgeFSProductNotFoundError as error:
            raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
        except PermissionError as error:
            raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
