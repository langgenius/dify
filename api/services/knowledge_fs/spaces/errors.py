"""Why a knowledge base request was refused."""


class SpacesError(Exception):
    """Base of the knowledge base refusals."""


class SpaceIntentConflictError(SpacesError):
    """The knowledge base is being created or deleted by another request."""


class SpaceRequestInvalidError(SpacesError):
    """The request breaks a rule of Dify's records, such as members that are not in the workspace."""


class SpaceTagsInvalidError(SpacesError):
    """A tag does not exist in the workspace or is not a knowledge tag."""
