"""Console routes of Space settings: the embedding and retrieval models of a knowledge base."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, model_validator

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSRequestRejectedHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from enums.knowledge_fs import KnowledgeFSRetrievalMode
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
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
    RerankProfile,
    RetrievalProfile,
    ScoreThreshold,
    SpaceSettingsChange,
)
from services.knowledge_fs.space_settings.errors import (
    SpaceSettingsChangeRejectedError,
    SpaceSettingsRetrievalProfileUnavailableError,
    SpaceSettingsRevisionConflictError,
)
from services.knowledge_fs.space_settings.public_failures import settings_revision_conflict_failure


class KnowledgeFSProfileModelSelection(BaseModel):
    model: str = Field(min_length=1, max_length=256)
    plugin_id: str = Field(min_length=1, max_length=256, alias="pluginId")
    provider: str = Field(min_length=1, max_length=256)

    model_config = ConfigDict(
        extra="forbid",
        validate_by_alias=True,
        validate_by_name=True,
        serialize_by_alias=True,
    )

    def to_selection(self) -> ModelSelection:
        return ModelSelection(model=self.model, plugin_id=self.plugin_id, provider=self.provider)


class KnowledgeFSProductRerankProfile(BaseModel):
    enabled: bool
    model: KnowledgeFSProfileModelSelection | None = None

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSProductScoreThreshold(BaseModel):
    enabled: bool
    stage: KnowledgeFSScoreThresholdStage = KnowledgeFSScoreThresholdStage.MODE_FINAL
    value: float | None = Field(default=None, ge=0, le=1)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSProductRetrievalProfile(BaseModel):
    default_mode: KnowledgeFSRetrievalMode = Field(alias="defaultMode")
    reasoning_model: KnowledgeFSProfileModelSelection = Field(alias="reasoningModel")
    rerank: KnowledgeFSProductRerankProfile
    score_threshold: KnowledgeFSProductScoreThreshold = Field(alias="scoreThreshold")
    top_k: int = Field(ge=1, le=100, alias="topK")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_mode_threshold(self) -> "KnowledgeFSProductRetrievalProfile":
        if (
            self.default_mode != KnowledgeFSRetrievalMode.RESEARCH
            and self.score_threshold.enabled
            and not self.rerank.enabled
        ):
            raise ValueError("Fast/Deep mode-final score threshold requires rerank")
        return self

    def to_profile(self) -> RetrievalProfile:
        rerank_model = self.rerank.model
        return RetrievalProfile(
            default_mode=self.default_mode,
            reasoning_model=self.reasoning_model.to_selection(),
            rerank=RerankProfile(
                enabled=self.rerank.enabled,
                model=None if rerank_model is None else rerank_model.to_selection(),
            ),
            score_threshold=ScoreThreshold(
                enabled=self.score_threshold.enabled,
                stage=self.score_threshold.stage,
                value=self.score_threshold.value,
            ),
            top_k=self.top_k,
        )


class KnowledgeFSSettingsPayload(BaseModel):
    embedding: KnowledgeFSProfileModelSelection | None = None
    retrieval: KnowledgeFSProductRetrievalProfile | None = None
    expected_revision: int = Field(ge=1, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_setting_present(self) -> "KnowledgeFSSettingsPayload":
        if self.embedding is None and self.retrieval is None:
            raise ValueError("At least one Agent Knowledge Base setting must be supplied")
        if self.retrieval is not None and (not self.retrieval.rerank.enabled or self.retrieval.rerank.model is None):
            raise ValueError("Agent Knowledge Base retrieval requires an enabled rerank model")
        return self

    def to_change(self) -> SpaceSettingsChange:
        return SpaceSettingsChange(
            expected_revision=self.expected_revision,
            embedding=None if self.embedding is None else self.embedding.to_selection(),
            retrieval=None if self.retrieval is None else self.retrieval.to_profile(),
        )


class KnowledgeFSEmbeddingSettingsResponse(ResponseModel):
    model: str
    plugin_id: str
    provider: str
    dimension: int | None = Field(default=None, ge=1)
    revision: int | None = Field(default=None, ge=1)
    vector_space_id: str | None = None


class KnowledgeFSRetrievalSettingsResponse(ResponseModel):
    default_mode: KnowledgeFSRetrievalMode
    reasoning_model: KnowledgeFSEmbeddingSettingsResponse
    rerank: KnowledgeFSProductRerankProfile
    score_threshold: KnowledgeFSProductScoreThreshold
    top_k: int = Field(ge=1, le=100)
    revision: int | None = Field(default=None, ge=1)


class KnowledgeFSReadinessCapabilities(ResponseModel):
    deep: bool
    ingest: bool
    index: bool
    source_sync: bool
    query: bool
    research: bool


class KnowledgeFSReadinessIssue(ResponseModel):
    field: KnowledgeFSReadinessIssueField
    code: KnowledgeFSReadinessIssueCode
    retryable: bool


class KnowledgeFSActiveProfileRevisions(ResponseModel):
    embedding: int | None = Field(default=None, ge=1)
    retrieval: int | None = Field(default=None, ge=1)


class KnowledgeFSSettingsResponse(ResponseModel):
    revision: int = Field(ge=1)
    configuration_state: KnowledgeFSConfigurationState
    active_profile_available: bool
    active_profile_revisions: KnowledgeFSActiveProfileRevisions
    capabilities: KnowledgeFSReadinessCapabilities
    embedding: KnowledgeFSEmbeddingSettingsResponse | None
    issues: list[KnowledgeFSReadinessIssue]
    retrieval: KnowledgeFSRetrievalSettingsResponse | None


class KnowledgeFSProfileMigrationResponse(ResponseModel):
    candidate_publication_fingerprint: str | None = None
    changed_kind: KnowledgeFSProfileKind
    checkpoint: KnowledgeFSProfileMigrationCheckpoint
    completed_at: datetime | None = None
    created_at: datetime
    error_code: str | None = None
    evaluation_summary: dict[str, bool | float | int | str] | None = None
    id: str
    knowledge_space_id: str
    rebuild_scope: KnowledgeFSProfileMigrationRebuildScope
    run_state: KnowledgeFSProfileMigrationRunState
    updated_at: datetime


class KnowledgeFSSettingsUpdateResponse(ResponseModel):
    migration: KnowledgeFSProfileMigrationResponse | None = None
    settings: KnowledgeFSSettingsResponse


register_schema_models(console_ns, KnowledgeFSSettingsPayload)
register_response_schema_models(
    console_ns,
    KnowledgeFSSettingsResponse,
    KnowledgeFSSettingsUpdateResponse,
    KnowledgeFSProfileMigrationResponse,
)


@contextmanager
def _settings_change_errors() -> Generator[None]:
    """Translate why a settings change was refused before it was sent to KnowledgeFS."""
    try:
        yield
    except SpaceSettingsRevisionConflictError as error:
        raise KnowledgeFSConflictHTTPError(settings_revision_conflict_failure()) from error
    except SpaceSettingsChangeRejectedError as error:
        raise KnowledgeFSRequestRejectedHTTPError() from error
    except SpaceSettingsRetrievalProfileUnavailableError as error:
        raise KnowledgeFSOperationUnavailableHTTPError() from error


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/settings")
class KnowledgeFSSpaceSettingsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base settings",
        console_ns.models[KnowledgeFSSettingsResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            settings = application_services().knowledge_fs.space_settings.get_settings(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSSettingsResponse, settings)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSettingsPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base settings updated",
        console_ns.models[KnowledgeFSSettingsUpdateResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSettingsPayload)
    def patch(self, payload: KnowledgeFSSettingsPayload, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors(), _settings_change_errors():
            update = application_services().knowledge_fs.space_settings.update_settings(
                context=request_context, control_space_id=control_space_id, change=payload.to_change()
            )
        return dump_response(KnowledgeFSSettingsUpdateResponse, update)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/settings/migrations/<string:migration_id>")
class KnowledgeFSSpaceSettingsMigrationApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base settings migration",
        console_ns.models[KnowledgeFSProfileMigrationResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, migration_id: str):
        with knowledge_fs_space_call_errors():
            migration = application_services().knowledge_fs.space_settings.get_profile_migration(
                context=request_context, control_space_id=control_space_id, migration_id=migration_id
            )
        return dump_response(KnowledgeFSProfileMigrationResponse, migration)
