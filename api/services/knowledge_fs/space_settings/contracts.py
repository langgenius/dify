"""Commands, results and the gateway of the Space settings use cases.

KnowledgeFS owns the settings. A knowledge base that has no active profile yet keeps them as a
draft; once a profile is active, changing a model replaces that profile and may rebuild indexes
in a migration the caller can follow.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.space_access.contracts import SpaceGrant


# The enums carry no docstring on purpose: pydantic would publish it as the schema description.
class KnowledgeFSConfigurationState(StrEnum):
    ACTIVE = "active"
    PENDING_VALIDATION = "pending-validation"
    SETUP_REQUIRED = "setup-required"
    VALIDATION_FAILED = "validation-failed"


class KnowledgeFSRetrievalMode(StrEnum):
    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSScoreThresholdStage(StrEnum):
    MODE_FINAL = "mode-final"
    RERANK = "rerank"


class KnowledgeFSReadinessIssueField(StrEnum):
    EMBEDDING = "embedding"
    REASONING = "reasoning"
    RERANK = "rerank"
    PUBLICATION = "publication"


class KnowledgeFSReadinessIssueCode(StrEnum):
    MISSING = "missing"
    UNAVAILABLE = "unavailable"
    INCOMPATIBLE = "incompatible"
    VALIDATION_FAILED = "validation_failed"
    BINDING_MISSING = "binding_missing"


class KnowledgeFSProfileKind(StrEnum):
    EMBEDDING = "embedding"
    RETRIEVAL = "retrieval"


class KnowledgeFSProfileMigrationCheckpoint(StrEnum):
    QUEUED = "queued"
    CANDIDATE_BUILT = "candidate-built"
    EVALUATED = "evaluated"
    ACTIVATED = "activated"


class KnowledgeFSProfileMigrationRebuildScope(StrEnum):
    CLONE_PUBLICATION = "clone-publication"
    FULL_PAGE_INDEX_SUMMARY_OUTLINE = "full-page-index-summary-outline"
    FULL_VECTOR_SPACE = "full-vector-space"


class KnowledgeFSProfileMigrationRunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


@dataclass(frozen=True, slots=True)
class ModelSelection:
    """A model of a model provider plugin, as the caller picks it."""

    model: str
    plugin_id: str
    provider: str


@dataclass(frozen=True, slots=True)
class RerankProfile:
    enabled: bool
    # ``None`` while no rerank model is chosen.
    model: ModelSelection | None


@dataclass(frozen=True, slots=True)
class ScoreThreshold:
    enabled: bool
    stage: KnowledgeFSScoreThresholdStage
    # ``None`` leaves the cut-off to KnowledgeFS.
    value: float | None


@dataclass(frozen=True, slots=True)
class RetrievalProfile:
    """How the knowledge base answers queries: mode, reasoning model, reranking and cut-offs."""

    default_mode: KnowledgeFSRetrievalMode
    reasoning_model: ModelSelection
    rerank: RerankProfile
    score_threshold: ScoreThreshold
    top_k: int


@dataclass(frozen=True, slots=True)
class SpaceSettingsChange:
    """New models for a knowledge base, based on the settings revision the caller read.

    ``None`` leaves that part of the settings as it is.
    """

    expected_revision: int
    embedding: ModelSelection | None
    retrieval: RetrievalProfile | None


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """A configured model. The optional facts are known only for an embedding model in use."""

    model: str
    plugin_id: str
    provider: str
    dimension: int | None
    revision: int | None
    vector_space_id: str | None


@dataclass(frozen=True, slots=True)
class RetrievalSettings:
    default_mode: KnowledgeFSRetrievalMode
    reasoning_model: ModelSettings
    rerank: RerankProfile
    score_threshold: ScoreThreshold
    top_k: int
    # ``None`` until the profile has been activated once.
    revision: int | None


@dataclass(frozen=True, slots=True)
class ReadinessCapabilities:
    """What the knowledge base can do with its current settings."""

    deep: bool
    ingest: bool
    index: bool
    source_sync: bool
    query: bool
    research: bool


@dataclass(frozen=True, slots=True)
class ReadinessIssue:
    field: KnowledgeFSReadinessIssueField
    code: KnowledgeFSReadinessIssueCode
    retryable: bool


@dataclass(frozen=True, slots=True)
class ActiveProfileRevisions:
    """Revisions of the profiles in use; ``None`` while that profile has never been activated."""

    embedding: int | None
    retrieval: int | None


@dataclass(frozen=True, slots=True)
class SpaceSettings:
    revision: int
    configuration_state: KnowledgeFSConfigurationState
    active_profile_available: bool
    active_profile_revisions: ActiveProfileRevisions
    capabilities: ReadinessCapabilities
    # ``None`` while no embedding model is chosen.
    embedding: ModelSettings | None
    issues: tuple[ReadinessIssue, ...]
    # ``None`` while no retrieval profile is chosen.
    retrieval: RetrievalSettings | None


@dataclass(frozen=True, slots=True)
class ProfileMigration:
    """The rebuild KnowledgeFS runs to move a knowledge base onto a changed profile."""

    id: str
    knowledge_space_id: str
    changed_kind: KnowledgeFSProfileKind
    checkpoint: KnowledgeFSProfileMigrationCheckpoint
    rebuild_scope: KnowledgeFSProfileMigrationRebuildScope
    run_state: KnowledgeFSProfileMigrationRunState
    created_at: datetime
    updated_at: datetime
    # ``None`` while the migration is not finished.
    completed_at: datetime | None
    candidate_publication_fingerprint: str | None
    error_code: str | None
    # ``None`` until the candidate has been evaluated.
    evaluation_summary: Mapping[str, bool | float | int | str] | None


@dataclass(frozen=True, slots=True)
class SpaceSettingsUpdate:
    """The outcome of a settings change.

    With a ``migration`` the change is still being applied and ``settings`` are the ones in use
    before it; without one, ``settings`` already contain the change.
    """

    settings: SpaceSettings
    migration: ProfileMigration | None


class SpaceSettingsGateway(Protocol):
    """Settings operations of the remote KnowledgeFS service, each run under a grant for that operation.

    Every method raises ``KnowledgeFSRemoteReplyInvalidError`` when KnowledgeFS answers outside the
    operation's contract, and the remote errors of ``services.knowledge_fs.errors`` otherwise.
    """

    def get_settings(self, *, grant: SpaceGrant) -> SpaceSettings: ...

    def update_draft(self, *, grant: SpaceGrant, change: SpaceSettingsChange) -> SpaceSettings:
        """Edit settings that have no active profile yet, in place."""
        ...

    def replace_embedding_profile(self, *, grant: SpaceGrant, model: ModelSelection) -> ProfileMigration | None:
        """Replace the active embedding model; ``None`` when the change needed no migration."""
        ...

    def replace_retrieval_profile(
        self, *, grant: SpaceGrant, expected_revision: int, profile: RetrievalProfile
    ) -> ProfileMigration | None:
        """Replace the active retrieval profile at ``expected_revision``; ``None`` when no migration was needed."""
        ...

    def get_profile_migration(self, *, grant: SpaceGrant, migration_id: str) -> ProfileMigration: ...
