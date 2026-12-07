"""Space settings use cases: which operations they ask for, in which order, and what they return."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from machinery.context import RequestContext
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.space_settings.contracts import (
    ActiveProfileRevisions,
    KnowledgeFSConfigurationState,
    KnowledgeFSProfileKind,
    KnowledgeFSProfileMigrationCheckpoint,
    KnowledgeFSProfileMigrationRebuildScope,
    KnowledgeFSProfileMigrationRunState,
    KnowledgeFSScoreThresholdStage,
    ModelSelection,
    ProfileMigration,
    ReadinessCapabilities,
    RerankProfile,
    RetrievalProfile,
    ScoreThreshold,
    SpaceSettings,
    SpaceSettingsChange,
    SpaceSettingsUpdate,
)
from services.knowledge_fs.space_settings.errors import (
    SpaceSettingsChangeRejectedError,
    SpaceSettingsRetrievalProfileUnavailableError,
    SpaceSettingsRevisionConflictError,
)
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "space-1"
MODEL = ModelSelection(model="embed-v2", plugin_id="plugin-2", provider="provider-2")
PROFILE = RetrievalProfile(
    default_mode=KnowledgeFSRetrievalMode.FAST,
    reasoning_model=MODEL,
    rerank=RerankProfile(enabled=True, model=MODEL),
    score_threshold=ScoreThreshold(enabled=False, stage=KnowledgeFSScoreThresholdStage.MODE_FINAL, value=None),
    top_k=5,
)
MIGRATION = ProfileMigration(
    id="migration-1",
    knowledge_space_id="ks-1",
    changed_kind=KnowledgeFSProfileKind.EMBEDDING,
    checkpoint=KnowledgeFSProfileMigrationCheckpoint.QUEUED,
    rebuild_scope=KnowledgeFSProfileMigrationRebuildScope.FULL_VECTOR_SPACE,
    run_state=KnowledgeFSProfileMigrationRunState.QUEUED,
    created_at=datetime(2026, 11, 1, tzinfo=UTC),
    updated_at=datetime(2026, 11, 1, tzinfo=UTC),
    completed_at=None,
    candidate_publication_fingerprint=None,
    error_code=None,
    evaluation_summary=None,
)

GET = KnowledgeFSOperation.GET_SETTINGS
EDIT_DRAFT = KnowledgeFSOperation.UPDATE_SETTINGS
REPLACE_EMBEDDING = KnowledgeFSOperation.UPDATE_EMBEDDING_PROFILE
REPLACE_RETRIEVAL = KnowledgeFSOperation.UPDATE_RETRIEVAL_PROFILE


def _settings(*, revision: int, embedding: int | None, retrieval: int | None) -> SpaceSettings:
    return SpaceSettings(
        revision=revision,
        configuration_state=KnowledgeFSConfigurationState.ACTIVE,
        active_profile_available=embedding is not None,
        active_profile_revisions=ActiveProfileRevisions(embedding=embedding, retrieval=retrieval),
        capabilities=ReadinessCapabilities(
            deep=True, ingest=True, index=True, source_sync=True, query=True, research=True
        ),
        embedding=None,
        issues=(),
        retrieval=None,
    )


DRAFT = _settings(revision=2, embedding=None, retrieval=None)
ACTIVE = _settings(revision=9, embedding=3, retrieval=4)
EDITED = _settings(revision=3, embedding=None, retrieval=None)
REFRESHED = _settings(revision=10, embedding=4, retrieval=4)


@dataclass
class RecordingSettingsGateway:
    """Answers with the given settings in the order they are read and records every call."""

    settings: list[SpaceSettings]
    migration: ProfileMigration | None = None
    calls: list[tuple[str, KnowledgeFSOperation, tuple[object, ...]]] = field(default_factory=list)

    def get_settings(self, *, grant: SpaceGrant) -> SpaceSettings:
        self.calls.append(("get_settings", grant.operation, ()))
        return self.settings.pop(0)

    def update_draft(self, *, grant: SpaceGrant, change: SpaceSettingsChange) -> SpaceSettings:
        self.calls.append(("update_draft", grant.operation, (change,)))
        return EDITED

    def replace_embedding_profile(self, *, grant: SpaceGrant, model: ModelSelection) -> ProfileMigration | None:
        self.calls.append(("replace_embedding_profile", grant.operation, (model,)))
        return self.migration

    def replace_retrieval_profile(
        self, *, grant: SpaceGrant, expected_revision: int, profile: RetrievalProfile
    ) -> ProfileMigration | None:
        self.calls.append(("replace_retrieval_profile", grant.operation, (expected_revision, profile)))
        return self.migration

    def get_profile_migration(self, *, grant: SpaceGrant, migration_id: str) -> ProfileMigration:
        self.calls.append(("get_profile_migration", grant.operation, (migration_id,)))
        return MIGRATION


def _service(gateway: RecordingSettingsGateway) -> tuple[SpaceSettingsService, RecordingSpaceAccess]:
    access = RecordingSpaceAccess()
    return SpaceSettingsService(space_access=access, gateway=gateway), access


def _change(
    *, revision: int, embedding: ModelSelection | None = None, retrieval: RetrievalProfile | None = None
) -> SpaceSettingsChange:
    return SpaceSettingsChange(expected_revision=revision, embedding=embedding, retrieval=retrieval)


def test_reading_settings_and_a_migration_each_ask_for_their_own_operation_as_the_caller() -> None:
    gateway = RecordingSettingsGateway(settings=[ACTIVE])
    service, access = _service(gateway)

    assert service.get_settings(context=CONTEXT, control_space_id=SPACE) is ACTIVE
    migration = service.get_profile_migration(context=CONTEXT, control_space_id=SPACE, migration_id="migration-1")

    assert migration is MIGRATION
    assert gateway.calls == [
        ("get_settings", GET, ()),
        ("get_profile_migration", KnowledgeFSOperation.GET_PROFILE_MIGRATION, ("migration-1",)),
    ]
    assert access.asked == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "operation": operation,
            "resource_id": None,
        }
        for operation in (GET, KnowledgeFSOperation.GET_PROFILE_MIGRATION)
    ]


def test_a_draft_is_edited_in_place_and_the_edited_settings_are_returned() -> None:
    gateway = RecordingSettingsGateway(settings=[DRAFT])
    service, access = _service(gateway)
    change = _change(revision=1, embedding=MODEL, retrieval=PROFILE)

    update = service.update_settings(context=CONTEXT, control_space_id=SPACE, change=change)

    assert update == SpaceSettingsUpdate(settings=EDITED, migration=None)
    assert gateway.calls == [("get_settings", GET, ()), ("update_draft", EDIT_DRAFT, (change,))]
    assert [asked["operation"] for asked in access.asked] == [GET, EDIT_DRAFT]


def test_a_replacement_that_starts_a_migration_returns_it_with_the_settings_still_in_use() -> None:
    gateway = RecordingSettingsGateway(settings=[ACTIVE], migration=MIGRATION)
    service, access = _service(gateway)

    update = service.update_settings(
        context=CONTEXT, control_space_id=SPACE, change=_change(revision=9, embedding=MODEL)
    )

    assert update == SpaceSettingsUpdate(settings=ACTIVE, migration=MIGRATION)
    assert gateway.calls == [("get_settings", GET, ()), ("replace_embedding_profile", REPLACE_EMBEDDING, (MODEL,))]
    assert [asked["operation"] for asked in access.asked] == [GET, REPLACE_EMBEDDING]


def test_a_replacement_applied_at_once_returns_the_settings_read_again() -> None:
    gateway = RecordingSettingsGateway(settings=[ACTIVE, REFRESHED])
    service, access = _service(gateway)

    update = service.update_settings(
        context=CONTEXT, control_space_id=SPACE, change=_change(revision=9, retrieval=PROFILE)
    )

    assert update == SpaceSettingsUpdate(settings=REFRESHED, migration=None)
    assert gateway.calls == [
        ("get_settings", GET, ()),
        # The retrieval profile is replaced at its own revision (4), not the settings revision (9).
        ("replace_retrieval_profile", REPLACE_RETRIEVAL, (4, PROFILE)),
        ("get_settings", GET, ()),
    ]
    assert [asked["operation"] for asked in access.asked] == [GET, REPLACE_RETRIEVAL, GET]


@pytest.mark.parametrize(
    ("current", "change", "refusal"),
    [
        (ACTIVE, _change(revision=8, embedding=MODEL), SpaceSettingsRevisionConflictError),
        (ACTIVE, _change(revision=9, embedding=MODEL, retrieval=PROFILE), SpaceSettingsChangeRejectedError),
        (
            _settings(revision=9, embedding=3, retrieval=None),
            _change(revision=9, retrieval=PROFILE),
            SpaceSettingsRetrievalProfileUnavailableError,
        ),
    ],
)
def test_a_refused_change_is_never_sent_and_asks_for_no_permission_to_change(
    current: SpaceSettings, change: SpaceSettingsChange, refusal: type[Exception]
) -> None:
    gateway = RecordingSettingsGateway(settings=[current])
    service, access = _service(gateway)

    with pytest.raises(refusal):
        service.update_settings(context=CONTEXT, control_space_id=SPACE, change=change)

    assert gateway.calls == [("get_settings", GET, ())]
    assert [asked["operation"] for asked in access.asked] == [GET]


def test_a_caller_who_may_read_but_not_change_settings_is_stopped_before_the_change_is_sent() -> None:
    gateway = RecordingSettingsGateway(settings=[ACTIVE])
    access = RecordingSpaceAccess(
        refusal=KnowledgeFSAccessDeniedError("not allowed"), refused_operation=REPLACE_EMBEDDING
    )
    service = SpaceSettingsService(space_access=access, gateway=gateway)

    with pytest.raises(KnowledgeFSAccessDeniedError):
        service.update_settings(context=CONTEXT, control_space_id=SPACE, change=_change(revision=9, embedding=MODEL))

    assert gateway.calls == [("get_settings", GET, ())]
