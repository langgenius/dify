"""Agent Knowledge Base (KnowledgeFS) values shared by more than one capability."""

from enum import StrEnum


class KnowledgeFSRetrievalMode(StrEnum):
    """How deep a retrieval run searches a knowledge base."""

    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSDocumentRevisionState(StrEnum):
    """Where one uploaded version of a document stands: only the ``active`` one is searched."""

    ACTIVE = "active"
    CANDIDATE = "candidate"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class KnowledgeFSStagedUploadStatus(StrEnum):
    """Where a file staged in the workspace stands on its way into one knowledge base.

    ``uploaded`` waits for a claim; ``claiming`` is a claim under way; ``claimed`` is final once
    KnowledgeFS accepted the file; ``failed`` waits for a retried claim; ``aborted`` and
    ``expired`` are final and no longer hold the file.
    """

    UPLOADED = "uploaded"
    CLAIMING = "claiming"
    CLAIMED = "claimed"
    FAILED = "failed"
    ABORTED = "aborted"
    EXPIRED = "expired"
