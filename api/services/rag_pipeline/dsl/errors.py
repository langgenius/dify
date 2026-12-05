"""Expected failures of the knowledge pipeline DSL slice.

Every failure a caller can cause or a dependency can report is one of these types, and each carries the
message the caller is shown. An import use case turns a ``PipelineDslError`` into a failed import. Any
other exception is a fault and is not caught.

The document's own rules raise the domain's errors, which are the same classes re-exported here, so
callers outside the slice import from this module only.
"""

from domain.rag_pipeline.errors import (
    ChunkStructureConflictError,
    InvalidPipelineDslError,
    PipelineDslError,
    PipelineDslWorkflowError,
)


class PipelineDslSourceError(PipelineDslError):
    """The DSL source is missing, too large, empty, or could not be fetched."""


class PipelineNotFoundError(PipelineDslError):
    """The pipeline does not exist in the caller's workspace."""


class PendingImportError(PipelineDslError):
    """The pending import is unknown, expired, unreadable, or belongs to another caller."""


class PipelineDslDependencyError(PipelineDslError):
    """The dependency record remembered for a pipeline cannot be read."""


class PipelineExportError(PipelineDslError):
    """The pipeline cannot be exported in its current state."""


__all__ = [
    "ChunkStructureConflictError",
    "InvalidPipelineDslError",
    "PendingImportError",
    "PipelineDslDependencyError",
    "PipelineDslError",
    "PipelineDslSourceError",
    "PipelineDslWorkflowError",
    "PipelineExportError",
    "PipelineNotFoundError",
]
