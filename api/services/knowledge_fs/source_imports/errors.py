"""Why an import could not be committed or finished."""

from services.knowledge_fs.errors import KnowledgeFSProductRequestRejectedError


class PreviewWorkflowSourceMismatchError(Exception):
    """The crawl preview run named by a commit belongs to another source; nothing was imported."""

    def __init__(self) -> None:
        super().__init__("KnowledgeFS crawl preview workflow does not belong to this Source")


class ImportWorkflowSourceMismatchError(Exception):
    """KnowledgeFS started the import run for another source than the one asked for."""

    def __init__(self) -> None:
        super().__init__("KnowledgeFS import workflow returned a different Source")


class SourceImportRefusalError(KnowledgeFSProductRequestRejectedError):
    """A KnowledgeFS refusal the import use cases recover from; elsewhere it answers like the refusal it names."""

    def __init__(self, refusal: KnowledgeFSProductRequestRejectedError) -> None:
        super().__init__(status_code=refusal.status_code, violations=refusal.violations, failure=refusal.failure)


class SourceRunConflictError(SourceImportRefusalError):
    """KnowledgeFS refused to retry a run because its state moved on, for example a concurrent retry."""


class SourceStateConflictError(SourceImportRefusalError):
    """The source changed after its version was read, so its import markers were not written."""


class SyncPolicyConflictError(SourceImportRefusalError):
    """The sync policy or the source moved past the revision or version the write expected."""


class SyncPolicyRefusedError(SourceImportRefusalError):
    """KnowledgeFS refused the sync policy as invalid for the source as it stands (HTTP 400)."""


class SourceImportNotReadyError(Exception):
    """The import cannot be finished yet: its run is still active, or its cleanup still holds the sync policy."""
