import json
from collections.abc import Mapping

from models.model import App
from models.workflow import Workflow


def unsaved_draft(*, app_model: App, graph: Mapping[str, object], **_kwargs: object) -> Workflow:
    """The draft a stubbed ``sync_draft_workflow`` answers: real ids and graph, but no row."""
    return Workflow.new(
        tenant_id=app_model.tenant_id,
        app_id=app_model.id,
        type="workflow",
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(graph),
        features="{}",
        created_by=str(app_model.created_by),
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
