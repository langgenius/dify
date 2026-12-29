"""Ask the model providers of a workspace whether a text model can run."""

from __future__ import annotations

from typing import override

from machinery.context import RequestContext
from services.app.package_folder_agents import UsableModels
from services.workflow_service import WorkflowService


class UsableModelGateway(UsableModels):
    @override
    def problem(self, context: RequestContext, *, provider: str, model: str) -> str | None:
        try:
            WorkflowService().validate_llm_model_config(context.active_workspace_id, provider, model)
        except ValueError as error:
            return str(error)
        return None
