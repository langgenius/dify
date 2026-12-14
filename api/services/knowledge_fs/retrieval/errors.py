"""Why a retrieval request was refused before KnowledgeFS was asked."""


class RetrievalRequestError(Exception):
    """Base of the retrieval refusals."""


class QueryImageNotFoundError(RetrievalRequestError):
    """A query image is not an upload the account can still use."""


class QueryImageTooLargeError(RetrievalRequestError):
    """The query images are too many, or one or all of them are too big."""


class QueryImageRejectedError(RetrievalRequestError):
    """A query image cannot be used for another reason, such as an unsupported type."""
