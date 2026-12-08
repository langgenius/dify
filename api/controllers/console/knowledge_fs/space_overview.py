"""Console routes of the overview of an Agent Knowledge Base."""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus

from flask_restx import Resource
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.space_overview.contracts import (
    ActivityFilter,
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
)


class KnowledgeFSOverviewWindowQuery(BaseModel):
    window: KnowledgeFSOverviewWindow = KnowledgeFSOverviewWindow.LAST_24_HOURS

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSOverviewAttentionListQuery(BaseModel):
    include_dismissed: bool = False
    limit: int = Field(default=50, ge=1, le=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSOverviewActivityListQuery(BaseModel):
    action: KnowledgeFSActivityAction | None = None
    actor_id: str | None = Field(default=None, min_length=1, max_length=255)
    actor_type: KnowledgeFSActivityActorType | None = None
    cursor: str | None = Field(default=None, min_length=1, max_length=512)
    from_at: datetime | None = Field(default=None, validation_alias=AliasChoices("from_at", "from"))
    limit: int = Field(default=50, ge=1, le=100)
    resource_type: KnowledgeFSActivityResourceType | None = None
    result: KnowledgeFSActivityResult | None = None
    to_at: datetime | None = Field(default=None, validation_alias=AliasChoices("to_at", "to"))

    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    @field_validator("from_at", "to_at")
    @classmethod
    def normalize_to_utc(cls, value: datetime | None) -> datetime | None:
        """Read a time without a zone as UTC, so every deployment asks for the same range."""
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_time_range(self) -> KnowledgeFSOverviewActivityListQuery:
        if self.actor_type is KnowledgeFSActivityActorType.SYSTEM and self.actor_id is not None:
            raise ValueError("actor_id cannot be combined with the system actor type")
        if self.from_at is not None and self.to_at is not None and self.from_at > self.to_at:
            raise ValueError("from must not be after to")
        return self

    def to_filter(self) -> ActivityFilter:
        return ActivityFilter(
            action=self.action,
            actor_id=self.actor_id,
            actor_type=self.actor_type,
            cursor=self.cursor,
            from_at=self.from_at,
            limit=self.limit,
            resource_type=self.resource_type,
            result=self.result,
            to_at=self.to_at,
        )


class KnowledgeFSOverviewStatsWindowResponse(ResponseModel):
    answer_rate: float = Field(ge=0, le=1)
    answered_query_count: int = Field(ge=0)
    query_count: int = Field(ge=0)
    since: datetime


class KnowledgeFSOverviewQueryOutcomeCountsResponse(ResponseModel):
    answer_rate: float = Field(ge=0, le=1)
    answered: int = Field(ge=0)
    low_confidence: int = Field(ge=0)
    no_evidence: int = Field(ge=0)
    query_count: int = Field(ge=0)


class KnowledgeFSOverviewQueryOutcomeBucketResponse(ResponseModel):
    answered: int = Field(ge=0)
    end_at: datetime
    low_confidence: int = Field(ge=0)
    no_evidence: int = Field(ge=0)
    query_count: int = Field(ge=0)
    start_at: datetime


class KnowledgeFSOverviewQueryOutcomesResponse(ResponseModel):
    buckets: list[KnowledgeFSOverviewQueryOutcomeBucketResponse]
    current: KnowledgeFSOverviewQueryOutcomeCountsResponse
    generated_at: datetime
    knowledge_space_id: str
    previous: KnowledgeFSOverviewQueryOutcomeCountsResponse
    previous_since: datetime
    since: datetime
    window: KnowledgeFSOverviewWindow


class KnowledgeFSOverviewSourceCategoriesResponse(ResponseModel):
    crawl: int = Field(ge=0)
    online_documents: int = Field(ge=0)
    online_drives: int = Field(ge=0)
    uploads: int = Field(ge=0)


class KnowledgeFSOverviewInventoryDeltaResponse(ResponseModel):
    added_last_7d: int = Field(ge=0)
    total: int = Field(ge=0)


class KnowledgeFSOverviewIndexCoverageResponse(ResponseModel):
    indexed: int = Field(ge=0)
    percentage: float = Field(ge=0, le=100)
    total: int = Field(ge=0)


class KnowledgeFSOverviewInventoryResponse(ResponseModel):
    generated_at: datetime
    graph_entities: KnowledgeFSOverviewInventoryDeltaResponse
    graph_relations: KnowledgeFSOverviewInventoryDeltaResponse
    index_coverage: KnowledgeFSOverviewIndexCoverageResponse
    knowledge_space_id: str
    source_categories: KnowledgeFSOverviewSourceCategoriesResponse


class KnowledgeFSOverviewHealthComponentResponse(ResponseModel):
    codes: list[str]
    state: KnowledgeFSOverviewHealthState


class KnowledgeFSOverviewHealthComponentsResponse(ResponseModel):
    index: KnowledgeFSOverviewHealthComponentResponse
    ingestion: KnowledgeFSOverviewHealthComponentResponse
    profile_publication: KnowledgeFSOverviewHealthComponentResponse
    query_availability: KnowledgeFSOverviewHealthComponentResponse
    source_freshness: KnowledgeFSOverviewHealthComponentResponse
    worker_readiness: KnowledgeFSOverviewHealthComponentResponse


class KnowledgeFSOverviewHealthResponse(ResponseModel):
    components: KnowledgeFSOverviewHealthComponentsResponse
    generated_at: datetime
    knowledge_space_id: str
    state: KnowledgeFSOverviewHealthState


class KnowledgeFSOverviewAttentionActionResponse(ResponseModel):
    kind: KnowledgeFSAttentionActionKind
    resource_id: str | None = None
    resource_type: KnowledgeFSAttentionResourceType


class KnowledgeFSOverviewAttentionEvidenceResponse(ResponseModel):
    code: str
    observed_at: datetime
    value: float | str | None = None


class KnowledgeFSOverviewAttentionResourceResponse(ResponseModel):
    id: str
    type: KnowledgeFSAttentionResourceType


class KnowledgeFSOverviewAttentionResponse(ResponseModel):
    action: KnowledgeFSOverviewAttentionActionResponse
    dismissed_until: datetime | None = None
    evidence: list[KnowledgeFSOverviewAttentionEvidenceResponse]
    issue_key: str
    knowledge_space_id: str
    resource: KnowledgeFSOverviewAttentionResourceResponse
    revision: int = Field(ge=1)
    rule_id: KnowledgeFSAttentionRule
    severity: KnowledgeFSAttentionSeverity
    status: KnowledgeFSAttentionStatus
    title: str
    updated_at: datetime


class KnowledgeFSOverviewAttentionListResponse(ResponseModel):
    data: list[KnowledgeFSOverviewAttentionResponse]


class KnowledgeFSOverviewActivityActorResponse(ResponseModel):
    id: str | None = None
    type: KnowledgeFSActivityActorType


class KnowledgeFSOverviewActivityResourceResponse(ResponseModel):
    id: str | None = None
    type: KnowledgeFSActivityResourceType


class KnowledgeFSOverviewActivityResponse(ResponseModel):
    action: KnowledgeFSActivityAction
    actor: KnowledgeFSOverviewActivityActorResponse
    details: dict[str, bool | float | str]
    id: str
    occurred_at: datetime
    resource: KnowledgeFSOverviewActivityResourceResponse
    result: KnowledgeFSActivityResult


class KnowledgeFSOverviewActivityListResponse(ResponseModel):
    data: list[KnowledgeFSOverviewActivityResponse]
    next_cursor: str | None = None


class KnowledgeFSOverviewCountComparisonResponse(ResponseModel):
    change_rate: float | None
    previous_value: int = Field(ge=0)
    value: int = Field(ge=0)


class KnowledgeFSOverviewRateComparisonResponse(ResponseModel):
    change_percentage_points: float
    previous_value: float = Field(ge=0, le=1)
    value: float = Field(ge=0, le=1)


class KnowledgeFSOverviewStatsResponse(ResponseModel):
    answer_rate: KnowledgeFSOverviewRateComparisonResponse
    documents: int = Field(ge=0)
    fresh_source_count: int = Field(ge=0)
    freshness_seconds: int | None = Field(default=None, ge=0)
    generated_at: datetime
    knowledge_space_id: str
    latest_source_sync_at: datetime | None = None
    linked_apps: int = Field(ge=0)
    queries: KnowledgeFSOverviewCountComparisonResponse
    source_count: int = Field(ge=0)
    stale_source_count: int = Field(ge=0)
    window: KnowledgeFSOverviewWindow


register_schema_models(
    console_ns,
    KnowledgeFSOverviewWindowQuery,
    KnowledgeFSOverviewAttentionListQuery,
    KnowledgeFSOverviewActivityListQuery,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSOverviewActivityListResponse,
    KnowledgeFSOverviewAttentionListResponse,
    KnowledgeFSOverviewHealthResponse,
    KnowledgeFSOverviewInventoryResponse,
    KnowledgeFSOverviewQueryOutcomesResponse,
    KnowledgeFSOverviewStatsResponse,
)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/stats")
class KnowledgeFSSpaceOverviewStatsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSOverviewWindowQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base Overview statistics",
        console_ns.models[KnowledgeFSOverviewStatsResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSOverviewWindowQuery)
    def get(self, query: KnowledgeFSOverviewWindowQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            stats = application_services().knowledge_fs.space_overview.get_stats(
                context=request_context, control_space_id=control_space_id, window=query.window
            )
        return dump_response(KnowledgeFSOverviewStatsResponse, stats)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/query-outcomes")
class KnowledgeFSSpaceOverviewQueryOutcomesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSOverviewWindowQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base query outcomes",
        console_ns.models[KnowledgeFSOverviewQueryOutcomesResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSOverviewWindowQuery)
    def get(self, query: KnowledgeFSOverviewWindowQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            outcomes = application_services().knowledge_fs.space_overview.get_query_outcomes(
                context=request_context, control_space_id=control_space_id, window=query.window
            )
        return dump_response(KnowledgeFSOverviewQueryOutcomesResponse, outcomes)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/inventory")
class KnowledgeFSSpaceOverviewInventoryApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base inventory",
        console_ns.models[KnowledgeFSOverviewInventoryResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            inventory = application_services().knowledge_fs.space_overview.get_inventory(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSOverviewInventoryResponse, inventory)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/attention")
class KnowledgeFSSpaceOverviewAttentionApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSOverviewAttentionListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base attention findings",
        console_ns.models[KnowledgeFSOverviewAttentionListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSOverviewAttentionListQuery)
    def get(self, query: KnowledgeFSOverviewAttentionListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            findings = application_services().knowledge_fs.space_overview.list_attention(
                context=request_context,
                control_space_id=control_space_id,
                include_dismissed=query.include_dismissed,
                limit=query.limit,
            )
        return dump_response(KnowledgeFSOverviewAttentionListResponse, findings)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/activity")
class KnowledgeFSSpaceOverviewActivityApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSOverviewActivityListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base activity",
        console_ns.models[KnowledgeFSOverviewActivityListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSOverviewActivityListQuery)
    def get(self, query: KnowledgeFSOverviewActivityListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            page = application_services().knowledge_fs.space_overview.list_activity(
                context=request_context, control_space_id=control_space_id, activity_filter=query.to_filter()
            )
        return dump_response(KnowledgeFSOverviewActivityListResponse, page)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/overview/health")
class KnowledgeFSSpaceOverviewHealthApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base health",
        console_ns.models[KnowledgeFSOverviewHealthResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            health = application_services().knowledge_fs.space_overview.get_health(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSOverviewHealthResponse, health)
