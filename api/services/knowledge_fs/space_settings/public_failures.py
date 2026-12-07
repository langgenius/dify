"""How a refused settings change is described to API clients, on every transport that reports it."""

from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse


def settings_revision_conflict_failure() -> KnowledgeFSPublicFailureResponse:
    """The failure clients show when the settings changed after the revision they sent was read."""
    return KnowledgeFSPublicFailureResponse(
        code="KNOWLEDGE_SPACE_SETTINGS_REVISION_CONFLICT",
        category="conflict",
        message="Knowledge space settings have changed.",
        retry_policy="manual",
        action="retry",
    )
