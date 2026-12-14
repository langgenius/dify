class RagPipelineResourceNotFoundError(Exception):
    pass


class RagPipelinePublicationError(ValueError):
    """The proposed Pipeline cannot be published with its current configuration."""


class PipelineNotFoundError(RagPipelineResourceNotFoundError):
    """No pipeline is bound to the admitted workspace dataset."""


class PipelineTemplateNameConflictError(ValueError):
    """A template in this workspace already uses the requested name."""
