class RagPipelineResourceNotFoundError(Exception):
    pass


class PipelineNotFoundError(RagPipelineResourceNotFoundError):
    """No pipeline is bound to the admitted workspace dataset."""
