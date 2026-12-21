"""Why a knowledge base request was refused."""

from services.knowledge_fs.errors import KnowledgeFSFailure


class SpacesError(Exception):
    """Base of the knowledge base refusals."""


class SpaceIntentConflictError(SpacesError):
    """The knowledge base is being created or deleted by another request."""


class SpaceRequestInvalidError(SpacesError):
    """The request breaks a rule of Dify's records, such as members that are not in the workspace."""


class SpaceMetadataRevisionConflictError(SpacesError):
    """KnowledgeFS holds a newer metadata revision than the one the change was made against.

    ``failure`` is what KnowledgeFS reported, kept for the client.
    """

    def __init__(self, message: str, *, failure: KnowledgeFSFailure | None) -> None:
        super().__init__(message)
        self.failure = failure


class SpaceTagsInvalidError(SpacesError):
    """A tag does not exist in the workspace or is not a knowledge tag."""


class KnowledgeFSInitialSourceError(RuntimeError):
    """The initial import does not have a usable space, account or provider."""


class KnowledgeFSInitialSourceNotReadyError(KnowledgeFSInitialSourceError):
    """The Space, connection, or Source workflow is progressing and should be retried."""

    def __init__(self, message: str, *, workflow_id: str | None = None) -> None:
        super().__init__(message)
        self.workflow_id = workflow_id
