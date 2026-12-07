"""Space settings over the remote KnowledgeFS service: request bodies out, validated replies in."""

from datetime import datetime

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.space_settings.contracts import (
    KnowledgeFSConfigurationState,
    KnowledgeFSProfileKind,
    KnowledgeFSProfileMigrationCheckpoint,
    KnowledgeFSProfileMigrationRebuildScope,
    KnowledgeFSProfileMigrationRunState,
    KnowledgeFSReadinessIssueCode,
    KnowledgeFSReadinessIssueField,
    KnowledgeFSScoreThresholdStage,
    ModelSelection,
    ProfileMigration,
    RetrievalProfile,
    SpaceSettings,
    SpaceSettingsChange,
)

# The fields by which KnowledgeFS marks the reply to a profile replacement as a started migration.
_MIGRATION_MARKERS = frozenset({"runState", "run_state"})


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _StrictReply(BaseModel):
    """A reply part KnowledgeFS echoes from a request: an unknown field means another contract."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, validate_by_alias=True, extra="forbid")


class _ModelSelectionReply(_StrictReply):
    model: str = Field(min_length=1, max_length=256)
    plugin_id: str = Field(min_length=1, max_length=256)
    provider: str = Field(min_length=1, max_length=256)


class _RerankReply(_StrictReply):
    enabled: bool
    model: _ModelSelectionReply | None = None


class _ScoreThresholdReply(_StrictReply):
    enabled: bool
    stage: KnowledgeFSScoreThresholdStage = KnowledgeFSScoreThresholdStage.MODE_FINAL
    value: float | None = Field(default=None, ge=0, le=1)


class _ModelSettingsReply(_Reply):
    model: str
    plugin_id: str
    provider: str
    dimension: int | None = Field(default=None, ge=1)
    revision: int | None = Field(default=None, ge=1)
    vector_space_id: str | None = None


class _RetrievalSettingsReply(_Reply):
    default_mode: KnowledgeFSRetrievalMode
    reasoning_model: _ModelSettingsReply
    rerank: _RerankReply
    score_threshold: _ScoreThresholdReply
    top_k: int = Field(ge=1, le=100)
    revision: int | None = Field(default=None, ge=1)


class _CapabilitiesReply(_Reply):
    deep: bool
    ingest: bool
    index: bool
    source_sync: bool
    query: bool
    research: bool


class _IssueReply(_Reply):
    field: KnowledgeFSReadinessIssueField
    code: KnowledgeFSReadinessIssueCode
    retryable: bool


class _ActiveProfileRevisionsReply(_Reply):
    embedding: int | None = Field(default=None, ge=1)
    retrieval: int | None = Field(default=None, ge=1)


class _SettingsReply(_Reply):
    revision: int = Field(ge=1)
    configuration_state: KnowledgeFSConfigurationState
    active_profile_available: bool
    active_profile_revisions: _ActiveProfileRevisionsReply
    capabilities: _CapabilitiesReply
    embedding: _ModelSettingsReply | None
    issues: list[_IssueReply]
    retrieval: _RetrievalSettingsReply | None


class _MigrationReply(_Reply):
    id: str
    knowledge_space_id: str
    changed_kind: KnowledgeFSProfileKind
    checkpoint: KnowledgeFSProfileMigrationCheckpoint
    rebuild_scope: KnowledgeFSProfileMigrationRebuildScope
    run_state: KnowledgeFSProfileMigrationRunState
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    candidate_publication_fingerprint: str | None = None
    error_code: str | None = None
    evaluation_summary: dict[str, bool | float | int | str] | None = None


_SETTINGS = TypeAdapter(SpaceSettings)
_MIGRATION = TypeAdapter(ProfileMigration)


def _validated[ReplyT: BaseModel](reply: type[ReplyT], body: JsonValue) -> ReplyT:
    try:
        return reply.model_validate(body)
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid settings reply") from error


def _settings(body: JsonValue) -> SpaceSettings:
    return _SETTINGS.validate_python(_validated(_SettingsReply, body).model_dump())


def _migration(body: JsonValue) -> ProfileMigration:
    return _MIGRATION.validate_python(_validated(_MigrationReply, body).model_dump())


def _started_migration(body: JsonValue, *, applied: type[BaseModel]) -> ProfileMigration | None:
    """Read the reply to a profile replacement: a started migration, or the ``applied`` profile."""
    if isinstance(body, dict) and not _MIGRATION_MARKERS.isdisjoint(body):
        return _migration(body)
    _validated(applied, body)
    return None


def _model_body(model: ModelSelection) -> dict[str, JsonValue]:
    return {"model": model.model, "pluginId": model.plugin_id, "provider": model.provider}


def _optional(*items: tuple[str, JsonValue]) -> dict[str, JsonValue]:
    """A request body without the fields the caller left unset; KnowledgeFS refuses explicit nulls."""
    return {name: value for name, value in items if value is not None}


def _retrieval_body(profile: RetrievalProfile) -> dict[str, JsonValue]:
    rerank_model = profile.rerank.model
    return {
        "defaultMode": profile.default_mode.value,
        "reasoningModel": _model_body(profile.reasoning_model),
        "rerank": _optional(
            ("enabled", profile.rerank.enabled),
            ("model", None if rerank_model is None else _model_body(rerank_model)),
        ),
        "scoreThreshold": _optional(
            ("enabled", profile.score_threshold.enabled),
            ("stage", profile.score_threshold.stage.value),
            ("value", profile.score_threshold.value),
        ),
        "topK": profile.top_k,
    }


class RemoteSpaceSettingsGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def get_settings(self, *, grant: SpaceGrant) -> SpaceSettings:
        return _settings(self._remote.json(grant=grant))

    def update_draft(self, *, grant: SpaceGrant, change: SpaceSettingsChange) -> SpaceSettings:
        body = _optional(
            ("embedding", None if change.embedding is None else _model_body(change.embedding)),
            ("retrieval", None if change.retrieval is None else _retrieval_body(change.retrieval)),
            ("expectedRevision", change.expected_revision),
        )
        return _settings(self._remote.json(grant=grant, payload=body))

    def replace_embedding_profile(self, *, grant: SpaceGrant, model: ModelSelection) -> ProfileMigration | None:
        reply = self._remote.json(grant=grant, payload=_model_body(model))
        return _started_migration(reply, applied=_ModelSettingsReply)

    def replace_retrieval_profile(
        self, *, grant: SpaceGrant, expected_revision: int, profile: RetrievalProfile
    ) -> ProfileMigration | None:
        body: dict[str, JsonValue] = {"expectedRevision": expected_revision, "profile": _retrieval_body(profile)}
        reply = self._remote.json(grant=grant, payload=body)
        return _started_migration(reply, applied=_RetrievalSettingsReply)

    def get_profile_migration(self, *, grant: SpaceGrant, migration_id: str) -> ProfileMigration:
        reply = self._remote.json(grant=grant, path_parameters=(("migrationId", migration_id),))
        return _migration(reply)
