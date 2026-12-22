"""Why the detail of a document, or one of its stored files, cannot be served."""


class DocumentDetailError(Exception):
    """Base of the refusals of the Document detail use cases."""


class DocumentMultimodalManifestNotFoundError(DocumentDetailError):
    """The manifest KnowledgeFS returned belongs to another document than the one asked for."""


class DocumentMultimodalAssetNotFoundError(DocumentDetailError):
    """The document has no such item, the item has no such file, or the file is not the document's."""


class DocumentMultimodalAssetTooLargeError(DocumentDetailError):
    """The stored file is larger than the console serves."""


class DocumentAssetStorageUnavailableError(DocumentDetailError):
    """The file storage could not answer, or what it holds for the file is damaged."""
