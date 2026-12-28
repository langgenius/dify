"""Why a change to the settings of an Agent Knowledge Base is refused before it is sent."""


class SpaceSettingsError(Exception):
    """Base of the refusals of the Space settings use cases."""


class SpaceSettingsRevisionConflictError(SpaceSettingsError):
    """The settings changed after the caller read the revision the change is based on."""


class SpaceSettingsChangeRejectedError(SpaceSettingsError):
    """The change cannot be applied to active settings as one step."""


class SpaceSettingsRetrievalProfileUnavailableError(SpaceSettingsError):
    """The knowledge base has active settings but no active retrieval profile to replace."""
