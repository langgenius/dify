"""Failures of knowledge pipeline DSL documents. Each message is the text the importer is shown."""


class PipelineDslError(Exception):
    """Base class of every expected failure of the pipeline DSL slice, in the domain and around it."""


class InvalidPipelineDslError(PipelineDslError):
    """The document is not valid YAML, or its envelope, version or declared dependencies are invalid."""


class PipelineDslWorkflowError(PipelineDslError):
    """The document's workflow, its variables or its Knowledge Index node cannot be used."""


class ChunkStructureConflictError(PipelineDslError):
    """A published pipeline was given a document with another chunk structure."""

    def __init__(self) -> None:
        super().__init__("Chunk structure is not compatible with the published pipeline")
