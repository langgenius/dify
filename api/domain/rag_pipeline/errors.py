"""Business failures of knowledge pipeline DSL documents; the application slice translates them into its errors."""


class PipelineDslDomainError(Exception):
    """A DSL rule refused a document; the message states the rule."""


class InvalidPipelineDslError(PipelineDslDomainError):
    """The document's envelope is not a knowledge pipeline DSL."""


class InvalidPipelineWorkflowError(PipelineDslDomainError):
    """The document's workflow is missing, malformed, or has no Knowledge Index node."""


class ChunkStructureConflictError(PipelineDslDomainError):
    """A published pipeline was given a document with another chunk structure."""

    def __init__(self) -> None:
        super().__init__("Chunk structure is not compatible with the published pipeline")
