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
