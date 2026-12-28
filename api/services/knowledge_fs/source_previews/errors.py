"""Why a datasource preview was refused."""


class SourcePreviewError(Exception):
    """Base of the preview refusals."""


class PreviewUrlMissingError(SourcePreviewError):
    """A website preview names no URL to crawl."""


class PreviewJobNotFoundError(SourcePreviewError):
    """The preview job does not exist for this member, or it expired."""


class PreviewRejectedError(SourcePreviewError):
    """The datasource answered with something the preview cannot describe."""
