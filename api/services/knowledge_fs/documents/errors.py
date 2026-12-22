"""Why a document of an Agent Knowledge Base, or its stored file, cannot be served."""


class DocumentsError(Exception):
    """Base of the refusals of the Documents use cases."""


class LogicalDocumentNotDownloadableError(DocumentsError):
    """The document has no revision to download, or the asset of that revision changed since."""


class DocumentFileNotFoundError(DocumentsError):
    """The stored file is gone, has another size than KnowledgeFS recorded, or is damaged."""


class DocumentFileStorageUnavailableError(DocumentsError):
    """The file storage refused, or the file's key is malformed."""


class DocumentArchiveTooLargeError(DocumentsError):
    """The files asked for together are larger than one ZIP download may be."""
