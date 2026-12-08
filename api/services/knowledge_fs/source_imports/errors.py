"""Why an import could not be committed or finished."""


class PreviewWorkflowSourceMismatchError(Exception):
    """The crawl preview run named by a commit belongs to another source; nothing was imported."""

    def __init__(self) -> None:
        super().__init__("KnowledgeFS crawl preview workflow does not belong to this Source")


class ImportWorkflowSourceMismatchError(Exception):
    """KnowledgeFS started the import run for another source than the one asked for."""

    def __init__(self) -> None:
        super().__init__("KnowledgeFS import workflow returned a different Source")


class SourceImportNotReadyError(Exception):
    """The import cannot be finished yet: its run is still active, or its cleanup still holds the sync policy."""
