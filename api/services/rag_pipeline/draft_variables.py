"""Draft-variable use cases of knowledge pipelines.

A pipeline exposes every group of its draft variables to the member who produced them. The
owner reader raises ``RagPipelineResourceNotFoundError`` for a pipeline outside the workspace.
"""

from services.workflow.draft_variables.owner_use_cases import OwnerDraftVariables


class PipelineDraftVariables(OwnerDraftVariables):
    """Entry point of the knowledge pipeline transport layer."""
