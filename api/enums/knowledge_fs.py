"""Agent Knowledge Base (KnowledgeFS) values shared by more than one capability."""

from enum import StrEnum


class KnowledgeFSRetrievalMode(StrEnum):
    """How deep a retrieval run searches a knowledge base."""

    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"
