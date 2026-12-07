"""The rule that decides how a settings change is applied, condition by condition."""

import pytest

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.space_settings.change_rule import (
    DraftEdit,
    EmbeddingProfileReplacement,
    RetrievalProfileReplacement,
    plan_settings_change,
)
from services.knowledge_fs.space_settings.contracts import (
    ActiveProfileRevisions,
    KnowledgeFSScoreThresholdStage,
    ModelSelection,
    RerankProfile,
    RetrievalProfile,
    ScoreThreshold,
    SpaceSettingsChange,
)
from services.knowledge_fs.space_settings.errors import (
    SpaceSettingsChangeRejectedError,
    SpaceSettingsError,
    SpaceSettingsRetrievalProfileUnavailableError,
    SpaceSettingsRevisionConflictError,
)

MODEL = ModelSelection(model="embed-v2", plugin_id="plugin-2", provider="provider-2")
PROFILE = RetrievalProfile(
    default_mode=KnowledgeFSRetrievalMode.DEEP,
    reasoning_model=MODEL,
    rerank=RerankProfile(enabled=True, model=MODEL),
    score_threshold=ScoreThreshold(enabled=False, stage=KnowledgeFSScoreThresholdStage.MODE_FINAL, value=None),
    top_k=10,
)
NO_PROFILE = ActiveProfileRevisions(embedding=None, retrieval=None)
BOTH_ACTIVE = ActiveProfileRevisions(embedding=3, retrieval=4)
EMBEDDING_ONLY = ActiveProfileRevisions(embedding=3, retrieval=None)
RETRIEVAL_ONLY = ActiveProfileRevisions(embedding=None, retrieval=4)


def _change(
    *, revision: int = 9, embedding: ModelSelection | None = None, retrieval: RetrievalProfile | None = None
) -> SpaceSettingsChange:
    return SpaceSettingsChange(expected_revision=revision, embedding=embedding, retrieval=retrieval)


@pytest.mark.parametrize(
    "change",
    [
        _change(embedding=MODEL),
        _change(retrieval=PROFILE),
        _change(embedding=MODEL, retrieval=PROFILE),
        # A draft is edited whatever revision the caller read: KnowledgeFS checks it.
        _change(revision=1, embedding=MODEL),
    ],
)
def test_settings_without_an_active_profile_are_edited_as_a_draft(change: SpaceSettingsChange) -> None:
    assert plan_settings_change(revision=9, active=NO_PROFILE, change=change) == DraftEdit()


@pytest.mark.parametrize("active", [BOTH_ACTIVE, EMBEDDING_ONLY, RETRIEVAL_ONLY])
def test_one_active_profile_is_enough_to_require_the_revision_the_settings_are_at(
    active: ActiveProfileRevisions,
) -> None:
    with pytest.raises(SpaceSettingsRevisionConflictError):
        plan_settings_change(revision=9, active=active, change=_change(revision=8, embedding=MODEL))


def test_a_stale_revision_is_reported_before_any_other_refusal() -> None:
    with pytest.raises(SpaceSettingsRevisionConflictError):
        plan_settings_change(
            revision=9, active=EMBEDDING_ONLY, change=_change(revision=8, embedding=MODEL, retrieval=PROFILE)
        )


@pytest.mark.parametrize("active", [BOTH_ACTIVE, EMBEDDING_ONLY, RETRIEVAL_ONLY])
def test_an_active_embedding_model_is_replaced_on_its_own(active: ActiveProfileRevisions) -> None:
    step = plan_settings_change(revision=9, active=active, change=_change(embedding=MODEL))

    assert step == EmbeddingProfileReplacement(model=MODEL)


def test_an_active_retrieval_profile_is_replaced_at_its_own_revision_not_the_settings_revision() -> None:
    step = plan_settings_change(revision=9, active=BOTH_ACTIVE, change=_change(retrieval=PROFILE))

    assert step == RetrievalProfileReplacement(expected_revision=4, profile=PROFILE)


def test_both_active_profiles_cannot_be_replaced_in_one_change() -> None:
    with pytest.raises(SpaceSettingsChangeRejectedError):
        plan_settings_change(revision=9, active=BOTH_ACTIVE, change=_change(embedding=MODEL, retrieval=PROFILE))


def test_a_change_naming_no_profile_is_refused_once_a_profile_is_active() -> None:
    with pytest.raises(SpaceSettingsChangeRejectedError):
        plan_settings_change(revision=9, active=BOTH_ACTIVE, change=_change())


def test_a_retrieval_profile_that_was_never_activated_cannot_be_replaced() -> None:
    with pytest.raises(SpaceSettingsRetrievalProfileUnavailableError):
        plan_settings_change(revision=9, active=EMBEDDING_ONLY, change=_change(retrieval=PROFILE))


def test_every_refusal_is_a_space_settings_error() -> None:
    assert issubclass(SpaceSettingsRevisionConflictError, SpaceSettingsError)
    assert issubclass(SpaceSettingsChangeRejectedError, SpaceSettingsError)
    assert issubclass(SpaceSettingsRetrievalProfileUnavailableError, SpaceSettingsError)
