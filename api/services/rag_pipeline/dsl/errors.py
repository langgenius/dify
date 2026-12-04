"""Expected failures of the knowledge pipeline DSL slice.

Every failure a caller can cause or a dependency can report is one of these types, and each carries the
message the caller is shown. An import use case turns a ``PipelineDslError`` into a failed import. Any
other exception is a fault and is not caught.
"""

from collections.abc import Generator
from contextlib import contextmanager

from domain.rag_pipeline.errors import (
    ChunkStructureConflictError as ChunkStructureConflictDomainError,
)
from domain.rag_pipeline.errors import (
    InvalidPipelineDslError as InvalidPipelineDslDomainError,
)
from domain.rag_pipeline.errors import (
    InvalidPipelineWorkflowError,
)


class PipelineDslError(Exception):
    """Base class of the slice's expected failures."""


class PipelineDslSourceError(PipelineDslError):
    """The DSL source is missing, too large, empty, or could not be fetched."""


class InvalidPipelineDslError(PipelineDslError):
    """The document is not valid YAML, or its envelope, version or declared dependencies are invalid."""


class PipelineDslWorkflowError(PipelineDslError):
    """The document's workflow, its variables or its Knowledge Index node cannot be used."""


class PipelineNotFoundError(PipelineDslError):
    """The pipeline does not exist in the caller's workspace."""


class ChunkStructureConflictError(PipelineDslError):
    """The document would change the chunk structure of a published pipeline."""


class PendingImportError(PipelineDslError):
    """The pending import is unknown, expired, unreadable, or belongs to another caller."""


class PipelineDslDependencyError(PipelineDslError):
    """The dependency record remembered for a pipeline cannot be read."""


class PipelineExportError(PipelineDslError):
    """The pipeline cannot be exported in its current state."""


@contextmanager
def domain_rules() -> Generator[None]:
    """Run domain rules and re-raise their failures as slice errors with the same message."""
    try:
        yield
    except InvalidPipelineDslDomainError as error:
        raise InvalidPipelineDslError(str(error)) from error
    except InvalidPipelineWorkflowError as error:
        raise PipelineDslWorkflowError(str(error)) from error
    except ChunkStructureConflictDomainError as error:
        raise ChunkStructureConflictError(str(error)) from error
