class RagPipelineResourceNotFoundError(Exception):
    pass


class PipelineNotFoundError(RagPipelineResourceNotFoundError):
    """No pipeline is bound to the admitted workspace dataset."""


class PipelineTemplateNameConflictError(ValueError):
    """A template in this workspace already uses the requested name."""
