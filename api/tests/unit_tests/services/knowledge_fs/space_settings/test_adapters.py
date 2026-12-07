"""The Space settings gateway: what it sends KnowledgeFS and how it reads the replies."""

from datetime import UTC, datetime

import pytest
from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_settings.adapters import RemoteSpaceSettingsGateway
from services.knowledge_fs.space_settings.contracts import (
    ActiveProfileRevisions,
    KnowledgeFSConfigurationState,
    KnowledgeFSProfileKind,
    KnowledgeFSProfileMigrationCheckpoint,
    KnowledgeFSProfileMigrationRebuildScope,
    KnowledgeFSProfileMigrationRunState,
    KnowledgeFSReadinessIssueCode,
    KnowledgeFSReadinessIssueField,
    KnowledgeFSScoreThresholdStage,
    ModelSelection,
    ModelSettings,
    ReadinessIssue,
    RerankProfile,
    RetrievalProfile,
    RetrievalSettings,
    ScoreThreshold,
    SpaceSettingsChange,
)
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import space_grant
from tests.unit_tests.controllers.console.knowledge_fs.space_settings_cases import (
    ACTIVE,
    DRAFT,
    EMBEDDING,
    MIGRATION_REPLY,
    MIGRATION_SNAKE_CASE,
    RETRIEVAL,
    SNAKE_CASE,
)

MODEL = ModelSelection(model="embed-v2", plugin_id="plugin-2", provider="provider-2")
MODEL_BODY: dict[str, JsonValue] = {"model": "embed-v2", "pluginId": "plugin-2", "provider": "provider-2"}
PROFILE = RetrievalProfile(
    default_mode=KnowledgeFSRetrievalMode.RESEARCH,
    reasoning_model=MODEL,
    rerank=RerankProfile(enabled=True, model=MODEL),
    score_threshold=ScoreThreshold(enabled=True, stage=KnowledgeFSScoreThresholdStage.RERANK, value=0.6),
    top_k=6,
)
PROFILE_BODY: dict[str, JsonValue] = {
    "defaultMode": "research",
    "reasoningModel": MODEL_BODY,
    "rerank": {"enabled": True, "model": MODEL_BODY},
    "scoreThreshold": {"enabled": True, "stage": "rerank", "value": 0.6},
    "topK": 6,
}


def _gateway(reply: JsonValue) -> tuple[RemoteSpaceSettingsGateway, RecordingRemote]:
    remote = RecordingRemote(reply=reply)
    return RemoteSpaceSettingsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)), remote


def test_active_settings_are_read_with_their_models_revisions_and_issues() -> None:
    gateway, remote = _gateway(ACTIVE)

    settings = gateway.get_settings(grant=space_grant(KnowledgeFSOperation.GET_SETTINGS))

    assert settings.revision == 5
    assert settings.configuration_state is KnowledgeFSConfigurationState.ACTIVE
    assert settings.active_profile_revisions == ActiveProfileRevisions(embedding=2, retrieval=3)
    assert settings.embedding == ModelSettings(
        model="text-embedding-3-large",
        plugin_id="langgenius/openai",
        provider="openai",
        dimension=3072,
        revision=2,
        vector_space_id="vs-1",
    )
    assert settings.issues == (
        ReadinessIssue(
            field=KnowledgeFSReadinessIssueField.RERANK, code=KnowledgeFSReadinessIssueCode.UNAVAILABLE, retryable=True
        ),
    )
    assert settings.retrieval == RetrievalSettings(
        default_mode=KnowledgeFSRetrievalMode.FAST,
        reasoning_model=ModelSettings(
            model="gpt-5",
            plugin_id="langgenius/openai",
            provider="openai",
            dimension=None,
            revision=None,
            vector_space_id=None,
        ),
        rerank=RerankProfile(
            enabled=True, model=ModelSelection(model="rerank-3", plugin_id="langgenius/cohere", provider="cohere")
        ),
        score_threshold=ScoreThreshold(enabled=True, stage=KnowledgeFSScoreThresholdStage.RERANK, value=0.5),
        top_k=8,
        revision=3,
    )
    assert remote.requests[0]["method"] == "GET"
    assert remote.requests[0]["path"] == "/knowledge-spaces/ks-1/product-settings"
    assert remote.requests[0]["payload"] is None


def test_draft_settings_and_snake_case_replies_are_read_the_same_way() -> None:
    draft = _gateway(DRAFT)[0].get_settings(grant=space_grant(KnowledgeFSOperation.GET_SETTINGS))
    snake = _gateway(SNAKE_CASE)[0].get_settings(grant=space_grant(KnowledgeFSOperation.GET_SETTINGS))

    assert draft.active_profile_revisions == ActiveProfileRevisions(embedding=None, retrieval=None)
    assert (draft.embedding, draft.retrieval) == (None, None)
    assert snake.configuration_state is KnowledgeFSConfigurationState.PENDING_VALIDATION
    assert snake.capabilities.source_sync is True
    assert snake.retrieval is not None
    assert snake.retrieval.rerank == RerankProfile(enabled=False, model=None)
    # The stage KnowledgeFS leaves out is the final one of the retrieval mode.
    assert snake.retrieval.score_threshold == ScoreThreshold(
        enabled=False, stage=KnowledgeFSScoreThresholdStage.MODE_FINAL, value=None
    )


def test_a_draft_edit_sends_only_what_the_caller_set() -> None:
    gateway, remote = _gateway(DRAFT)
    unset = RetrievalProfile(
        default_mode=KnowledgeFSRetrievalMode.FAST,
        reasoning_model=MODEL,
        rerank=RerankProfile(enabled=False, model=None),
        score_threshold=ScoreThreshold(enabled=False, stage=KnowledgeFSScoreThresholdStage.MODE_FINAL, value=None),
        top_k=3,
    )
    grant = space_grant(KnowledgeFSOperation.UPDATE_SETTINGS)

    gateway.update_draft(grant=grant, change=SpaceSettingsChange(expected_revision=1, embedding=MODEL, retrieval=None))
    gateway.update_draft(grant=grant, change=SpaceSettingsChange(expected_revision=2, embedding=None, retrieval=unset))

    assert [request["method"] for request in remote.requests] == ["PATCH", "PATCH"]
    assert remote.requests[0]["path"] == "/knowledge-spaces/ks-1/product-settings"
    assert remote.requests[0]["payload"] == {"embedding": MODEL_BODY, "expectedRevision": 1}
    assert remote.requests[1]["payload"] == {
        "retrieval": {
            "defaultMode": "fast",
            "reasoningModel": MODEL_BODY,
            "rerank": {"enabled": False},
            "scoreThreshold": {"enabled": False, "stage": "mode-final"},
            "topK": 3,
        },
        "expectedRevision": 2,
    }


def test_replacing_a_profile_reports_the_migration_knowledge_fs_started() -> None:
    gateway, remote = _gateway(MIGRATION_REPLY)

    embedding = gateway.replace_embedding_profile(
        grant=space_grant(KnowledgeFSOperation.UPDATE_EMBEDDING_PROFILE), model=MODEL
    )
    retrieval = gateway.replace_retrieval_profile(
        grant=space_grant(KnowledgeFSOperation.UPDATE_RETRIEVAL_PROFILE), expected_revision=4, profile=PROFILE
    )

    assert embedding is not None
    assert embedding == retrieval
    assert embedding.changed_kind is KnowledgeFSProfileKind.EMBEDDING
    assert embedding.checkpoint is KnowledgeFSProfileMigrationCheckpoint.CANDIDATE_BUILT
    assert embedding.rebuild_scope is KnowledgeFSProfileMigrationRebuildScope.FULL_VECTOR_SPACE
    assert embedding.run_state is KnowledgeFSProfileMigrationRunState.RUNNING
    assert embedding.created_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert embedding.evaluation_summary == {"passed": True, "score": 0.9, "samples": 12, "note": "ok"}
    assert [(request["method"], request["path"], request["payload"]) for request in remote.requests] == [
        ("PUT", "/knowledge-spaces/ks-1/embedding-profile", MODEL_BODY),
        ("PUT", "/knowledge-spaces/ks-1/retrieval-profile", {"expectedRevision": 4, "profile": PROFILE_BODY}),
    ]


def test_a_profile_knowledge_fs_applied_at_once_starts_no_migration() -> None:
    embedding = _gateway(EMBEDDING)[0].replace_embedding_profile(
        grant=space_grant(KnowledgeFSOperation.UPDATE_EMBEDDING_PROFILE), model=MODEL
    )
    retrieval = _gateway(RETRIEVAL)[0].replace_retrieval_profile(
        grant=space_grant(KnowledgeFSOperation.UPDATE_RETRIEVAL_PROFILE), expected_revision=4, profile=PROFILE
    )

    assert (embedding, retrieval) == (None, None)


def test_a_migration_is_read_by_its_id() -> None:
    gateway, remote = _gateway(MIGRATION_SNAKE_CASE)

    migration = gateway.get_profile_migration(
        grant=space_grant(KnowledgeFSOperation.GET_PROFILE_MIGRATION), migration_id="migration-1"
    )

    assert migration.run_state is KnowledgeFSProfileMigrationRunState.SUCCEEDED
    assert migration.completed_at == datetime(2026, 1, 2, tzinfo=UTC)
    assert migration.error_code == "E1"
    assert migration.evaluation_summary is None
    assert remote.requests[0]["path"] == "/knowledge-spaces/ks-1/profile-migrations/migration-1"


@pytest.mark.parametrize(
    "reply",
    [
        None,
        [],
        "settings",
        {**ACTIVE, "revision": 0},
        {**ACTIVE, "revision": "five"},
        {**ACTIVE, "configurationState": "unknown"},
        {**ACTIVE, "issues": [{"field": "rerank", "code": "new-code", "retryable": True}]},
        {**ACTIVE, "retrieval": {**RETRIEVAL, "topK": 101}},
        {**ACTIVE, "retrieval": {**RETRIEVAL, "rerank": {"enabled": True, "surprise": 1}}},
        {**ACTIVE, "activeProfileRevisions": {"embedding": 0}},
        {key: value for key, value in ACTIVE.items() if key != "capabilities"},
    ],
)
def test_settings_outside_the_contract_are_refused_not_repaired(reply: JsonValue) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.get_settings(grant=space_grant(KnowledgeFSOperation.GET_SETTINGS))


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {},
        {**MIGRATION_REPLY, "runState": "paused"},
        {**MIGRATION_REPLY, "createdAt": "yesterday"},
        {"runState": "running"},
        {**EMBEDDING, "dimension": 0},
    ],
)
def test_a_replacement_reply_that_is_neither_a_migration_nor_the_profile_is_refused(reply: JsonValue) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.replace_embedding_profile(grant=space_grant(KnowledgeFSOperation.UPDATE_EMBEDDING_PROFILE), model=MODEL)


def test_a_reply_carrying_both_spellings_of_a_field_is_read_by_its_snake_case_one() -> None:
    reply: dict[str, JsonValue] = {**ACTIVE, "configuration_state": "setup-required"}

    settings = _gateway(reply)[0].get_settings(grant=space_grant(KnowledgeFSOperation.GET_SETTINGS))

    assert settings.configuration_state is KnowledgeFSConfigurationState.SETUP_REQUIRED
