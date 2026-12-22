"""Expected failures of the knowledge pipeline DSL use cases.

These are failures of an operation: its source, its target, a pending import, a dependency record, an
export. Each carries the message the caller is shown. Failures of the document itself are the domain's
``PipelineDslError``, defined in ``domain.rag_pipeline.errors``. An import use case turns both kinds
into a failed import. Any other exception is a fault and is not caught.
"""


class PipelineDslOperationError(Exception):
    """An import, confirmation, dependency check or export was refused for a reason outside the document."""


class PipelineDslSourceError(PipelineDslOperationError):
    """The DSL source is missing, too large, empty, or could not be fetched."""


class PipelineNotFoundError(PipelineDslOperationError):
    """The pipeline does not exist in the caller's workspace."""


class PendingImportError(PipelineDslOperationError):
    """The pending import is unknown, expired, unreadable, belongs to another caller, or cannot be removed."""


class PendingImportNotFoundError(PendingImportError):
    """The pending import is unknown, expired, or belongs to another caller."""


class PipelineDslDependencyError(PipelineDslOperationError):
    """The dependency record remembered for a pipeline cannot be read."""


class PipelineExportError(PipelineDslOperationError):
    """The pipeline cannot be exported in its current state."""


class PipelineImportCommitUnknownError(RuntimeError):
    """The connection was lost during commit and retrying could create a second dataset."""
