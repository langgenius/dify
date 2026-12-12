"""The rule that decides how a settings change is applied.

Every transport that changes settings follows this one rule, so a draft is always edited in place
and an active profile is always replaced one model at a time against the revision the caller read.
"""

from dataclasses import dataclass

from services.knowledge_fs.space_settings.contracts import (
    ActiveProfileRevisions,
    ModelSelection,
    RetrievalProfile,
    SpaceSettingsChange,
)
from services.knowledge_fs.space_settings.errors import (
    SpaceSettingsChangeRejectedError,
    SpaceSettingsRetrievalProfileUnavailableError,
    SpaceSettingsRevisionConflictError,
)


@dataclass(frozen=True, slots=True)
class DraftEdit:
    """No profile is active yet: KnowledgeFS edits the draft and checks the revision itself."""


@dataclass(frozen=True, slots=True)
class EmbeddingProfileReplacement:
    model: ModelSelection


@dataclass(frozen=True, slots=True)
class RetrievalProfileReplacement:
    # Revision of the active retrieval profile the replacement is based on.
    expected_revision: int
    profile: RetrievalProfile


type SettingsChangeStep = DraftEdit | EmbeddingProfileReplacement | RetrievalProfileReplacement


def plan_settings_change(
    *, revision: int, active: ActiveProfileRevisions, change: SpaceSettingsChange
) -> SettingsChangeStep:
    """Decide the one step that applies ``change`` to settings at ``revision`` with ``active`` profiles.

    Raises ``SpaceSettingsRevisionConflictError`` when a profile is active and the change is based on
    another revision, ``SpaceSettingsChangeRejectedError`` when it would replace both active profiles
    or none, and ``SpaceSettingsRetrievalProfileUnavailableError`` when it replaces a retrieval
    profile that was never activated.
    """
    if active.embedding is None and active.retrieval is None:
        return DraftEdit()
    if revision != change.expected_revision:
        raise SpaceSettingsRevisionConflictError("Knowledge space settings have changed.")
    if change.embedding is not None and change.retrieval is not None:
        raise SpaceSettingsChangeRejectedError("Active embedding and retrieval profiles change one at a time")
    if change.embedding is not None:
        return EmbeddingProfileReplacement(model=change.embedding)
    if change.retrieval is None:
        raise SpaceSettingsChangeRejectedError("A settings change names at least one profile")
    if active.retrieval is None:
        raise SpaceSettingsRetrievalProfileUnavailableError(
            "KnowledgeFS active retrieval profile revision is unavailable"
        )
    return RetrievalProfileReplacement(expected_revision=active.retrieval, profile=change.retrieval)
