"""Upgrade inputs and detached job state shared by application and persistence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, with_config

from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
from graphon.model_runtime.entities.model_entities import ModelType
from services.knowledge_fs.model_intent import KnowledgeFSModelIntent, KnowledgeFSRetrievalProfileIntent

ACTIVE_JOB_STATUSES = (KnowledgeFSUpgradeJobStatus.QUEUED, KnowledgeFSUpgradeJobStatus.RUNNING)
FILE_LEASE_TTL = timedelta(days=7)
# A checkpoint runs in a prefork child with a hard limit. Only reclaim after that
# child must have stopped, with headroom for termination and broker delivery.
UPGRADE_CHECKPOINT_TIME_LIMIT_SECONDS = 600
UPGRADE_DELIVERY_TIMEOUT = timedelta(seconds=UPGRADE_CHECKPOINT_TIME_LIMIT_SECONDS + 60)


class KnowledgeFSUpgradeModelChoice(BaseModel):
    provider: str = Field(min_length=1, max_length=255)
    model: str = Field(min_length=1, max_length=255)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSUpgradeModelsPayload(BaseModel):
    embedding: KnowledgeFSUpgradeModelChoice
    rerank: KnowledgeFSUpgradeModelChoice
    reasoning: KnowledgeFSUpgradeModelChoice

    model_config = ConfigDict(extra="forbid")


KnowledgeFSUpgradeModelUnavailableReason = Literal[
    "missing",
    "not_found",
    "deprecated",
    "no-configure",
    "quota-exceeded",
    "no-permission",
    "disabled",
    "credential-removed",
]


class KnowledgeFSUpgradeModelRecommendationResponse(BaseModel):
    value: KnowledgeFSUpgradeModelChoice | None
    source: Literal["legacy", "workspace_default"] | None
    available: bool
    unavailable_reason: KnowledgeFSUpgradeModelUnavailableReason | None = None


class KnowledgeFSUpgradeModelRecommendationsResponse(BaseModel):
    embedding: KnowledgeFSUpgradeModelRecommendationResponse
    rerank: KnowledgeFSUpgradeModelRecommendationResponse
    reasoning: KnowledgeFSUpgradeModelRecommendationResponse


class KnowledgeFSUpgradeModelIssueResponse(BaseModel):
    field: Literal["embedding", "reasoning", "rerank"]
    reason: KnowledgeFSUpgradeModelUnavailableReason
    provider: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class KnowledgeFSUpgradeModelPreferences:
    """Legacy choices and saved workspace defaults read before model-provider I/O."""

    embedding: KnowledgeFSUpgradeModelChoice | None
    rerank: KnowledgeFSUpgradeModelChoice | None
    defaults: Mapping[ModelType, KnowledgeFSUpgradeModelChoice]


@dataclass(frozen=True)
class KnowledgeFSUpgradeResolvedModels:
    """Validated model identities; never reselect them after a job is accepted."""

    embedding: KnowledgeFSModelIntent
    rerank: KnowledgeFSModelIntent
    reasoning: KnowledgeFSModelIntent


class UpgradeJob(BaseModel, frozen=True):
    """An upgrade's public progress, with no snapshot, credentials or worker claims."""

    id: str
    old_dataset_id: str
    new_control_space_id: str | None = None
    status: KnowledgeFSUpgradeJobStatus
    stage: KnowledgeFSUpgradeStage
    snapshot_at: datetime
    total_documents: int = Field(ge=0)
    completed_documents: int = Field(ge=0)
    total_sources: int = Field(ge=0)
    completed_sources: int = Field(ge=0)
    last_error_code: str | None = None
    last_error_message: str | None = None
    completed_at: datetime | None = None


type KnowledgeFSUpgradeBlockReason = Literal[
    "feature_disabled",
    "unsupported_dataset_provider",
    "upgrade_in_progress",
    "retry_required",
    "already_upgraded",
]


class UpgradeDiscovery(BaseModel, frozen=True):
    job: UpgradeJob | None = None
    can_upgrade: bool
    can_retry: bool
    block_reason: KnowledgeFSUpgradeBlockReason | None = None
    models: KnowledgeFSUpgradeModelRecommendationsResponse | None = None


class UpgradeClaims(Protocol):
    """Claim queued work under a row lock. Release only an unchanged delivery ID."""

    def claim_enqueue(self, *, tenant_id: str, job_id: str, task_id: str) -> bool: ...
    def release_enqueue_claim(self, *, tenant_id: str, job_id: str, task_id: str) -> None: ...


class ResolvedConfiguration(BaseModel, frozen=True):
    """Model identities and retrieval policy stored together at the space checkpoint."""

    embedding: KnowledgeFSModelIntent
    retrieval: KnowledgeFSRetrievalProfileIntent


class _MetadataField(TypedDict):
    name: str
    type: str


@with_config(ConfigDict(extra="allow"))
class _RerankingModel(TypedDict, total=False):
    reranking_provider_name: str | None
    reranking_model_name: str | None


@with_config(ConfigDict(extra="allow"))
class _RetrievalSnapshot(TypedDict, total=False):
    reranking_model: _RerankingModel | None
    top_k: int | None
    score_threshold_enabled: bool
    score_threshold: float | None


@with_config(ConfigDict(extra="allow"))
class _ClassicSummarySettings(TypedDict, total=False):
    enable: bool
    model_name: str | None
    model_provider_name: str | None
    summary_prompt: str | None


@with_config(ConfigDict(extra="allow"))
class UpgradeConfigSnapshot(TypedDict, total=False):
    """Older jobs omit model preferences. Preserve additional Classic settings for replay."""

    name: str
    description: str | None
    icon: str | None
    indexing_technique: str | None
    embedding_model: str | None
    embedding_model_provider: str | None
    retrieval_model: _RetrievalSnapshot | None
    summary_index_setting: _ClassicSummarySettings
    built_in_field_enabled: bool
    enable_api: bool
    metadata_fields: list[_MetadataField]


upgrade_config_adapter = TypeAdapter(UpgradeConfigSnapshot)


class _PermissionSnapshot(TypedDict, total=False):
    visibility: str
    member_account_ids: list[str]


class AppBindingSnapshot(TypedDict):
    app_id: str
    caller_kind: str


class _NotionSelection(TypedDict):
    name: str
    page_id: str
    provider_item_id: str
    type: str
    workspace_id: str


class _WebsiteSelection(TypedDict):
    source_url: str
    title: str


@with_config(ConfigDict(extra="allow"))
class _NotionSource(TypedDict):
    kind: Literal["online_document"]
    name: str
    legacy_credential_id: str
    legacy_workspace_id: str
    selection: list[_NotionSelection]


@with_config(ConfigDict(extra="allow"))
class _WebsiteSource(TypedDict):
    kind: Literal["website_crawl"]
    name: str
    root_url: str
    selection: list[_WebsiteSelection]


type SourceSnapshot = _NotionSource | _WebsiteSource


source_snapshot_adapter = TypeAdapter(SourceSnapshot)


@with_config(ConfigDict(extra="allow"))
class _DocumentSource(TypedDict, total=False):
    notion_workspace_id: str | None
    workspace_id: str | None
    notion_page_id: str | None
    url: str | None


class UpgradeExecution(BaseModel, frozen=True, from_attributes=True):
    """Internal worker state. Never expose the configuration on progress responses."""

    id: str
    tenant_id: str
    owner_account_id: str
    old_dataset_id: str
    status: KnowledgeFSUpgradeJobStatus
    stage: KnowledgeFSUpgradeStage
    celery_task_id: str | None = None
    new_control_space_id: str | None
    config_snapshot: UpgradeConfigSnapshot
    permission_snapshot: _PermissionSnapshot
    app_binding_snapshot: list[AppBindingSnapshot]
    tag_ids_snapshot: list[str]
    resolved_configuration: ResolvedConfiguration | None


@dataclass(frozen=True)
class UpgradeSource:
    id: str
    payload: SourceSnapshot
    source_id: str | None
    connection_id: str | None
    requires_import: bool


class UpgradeDocumentState(BaseModel, from_attributes=True):
    id: str
    old_document_id: str
    new_document_asset_id: str | None
    new_logical_document_id: str | None
    source_key: str | None
    data_source_type: str
    data_source_info: _DocumentSource
    desired_enabled: bool
    availability_reconciled_at: datetime | None
    state_reconcile_attempt_count: int = 0
    metadata_snapshot: dict[str, object]
