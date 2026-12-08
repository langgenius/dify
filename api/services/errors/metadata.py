class MetadataResourceNotFoundError(Exception):
    pass


class InvalidMetadataValueError(ValueError):
    """Raised when a document metadata value does not match its field type."""


class MetadataInvalidActionError(ValueError):
    """Raised when a built-in metadata action is outside the supported command set."""
