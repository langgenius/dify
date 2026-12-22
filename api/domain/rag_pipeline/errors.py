"""Failures of knowledge pipeline DSL documents. Each message is the text the importer is shown."""


class PipelineDslError(Exception):
    """A document breaks a rule of the pipeline DSL. Failures of an operation around it are not domain errors."""


class InvalidPipelineDslError(PipelineDslError):
    """The document is not valid YAML, or its envelope, version or declared dependencies are invalid."""


class PipelineDslSyntaxError(InvalidPipelineDslError):
    """The document is not YAML. The parser's message can quote the document, secrets included."""


class PipelineDslEnvelopeError(InvalidPipelineDslError):
    """The document is not a mapping, or has no ``rag_pipeline`` section."""


class PipelineDslWorkflowError(PipelineDslError):
    """The document's workflow, its variables or its Knowledge Index node cannot be used."""


class ChunkStructureConflictError(PipelineDslError):
    """A published pipeline was given a document with another chunk structure."""

    def __init__(self) -> None:
        super().__init__("Chunk structure is not compatible with the published pipeline")
