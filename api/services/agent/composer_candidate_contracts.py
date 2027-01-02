"""Storage-neutral failures for revision-aware Composer candidate writes."""


class ComposerRevisionConflictError(Exception):
    """A write is stale or an existing operation key describes a different request."""


class ComposerCandidateUnavailableError(Exception):
    """The requested candidate cannot be added through this Composer operation."""
