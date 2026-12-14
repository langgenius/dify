"""Run knowledge pipelines for admitted dataset API keys using workspace-visible credentials."""

from collections.abc import Callable
from typing import Any, Protocol

from machinery.context import RequestContext
from services.credentials.query import CredentialQuery
from services.entities.upload_file import UploadFileRecord
from services.knowledge.entities.resource_scope import DatasetRef
from services.rag_pipeline.datasource_parameters import datasource_variable_names
from services.rag_pipeline.entity.pipeline_service_api_entities import PipelineRunApiEntity
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.runs import PipelineExecution
from services.rag_pipeline.workflows import WorkflowStepInputs


class PipelineFileUpload(Protocol):
    def __call__(
        self, context: RequestContext, *, filename: str, content: bytes, mimetype: str
    ) -> UploadFileRecord: ...


class DatasetPipelineApiService:
    def __init__(
        self,
        *,
        binding: Callable[[DatasetRef], str],
        versions: WorkflowStepInputs,
        execution: PipelineExecution,
        credentials: CredentialQuery,
        upload_file: PipelineFileUpload,
    ) -> None:
        self.upload_file = upload_file
        self._binding = binding
        self._versions = versions
        self._execution = execution
        self._credentials = credentials

    def _scope(self, context: RequestContext, dataset_id: str) -> PipelineScope:
        """Resolve the current binding inside the workspace established by dataset-token admission."""
        return PipelineScope(context, dataset_id, self._binding(DatasetRef(context.active_workspace_id, dataset_id)))

    def datasource_plugins(self, context: RequestContext, dataset_id: str, *, published: bool) -> list[dict[str, Any]]:
        """List datasource nodes in graph order with only public credential metadata and referenced variables."""
        scope = self._scope(context, dataset_id)
        steps = self._versions.step_inputs(scope, draft=not published)
        if steps is None:
            raise ValueError("Pipeline or workflow not found")
        variables = {item["variable"]: item for item in steps.variables}
        plugins = []
        for node in steps.nodes:
            data = node.get("data", {})
            if data.get("type") == "datasource":
                referenced = datasource_variable_names(data.get("datasource_parameters"))
                provider, plugin = data.get("provider_name"), data.get("plugin_id")
                credentials = (
                    self._credentials.list_datasources(
                        workspace_id=context.active_workspace_id,
                        provider=provider,
                        plugin_id=plugin,
                        actor_id=None,
                    )
                    if provider and plugin
                    else ()
                )
                plugins.append(
                    {
                        "node_id": node.get("id"),
                        "plugin_id": plugin,
                        "provider_name": provider,
                        "datasource_type": data.get("provider_type"),
                        "title": data.get("title"),
                        "user_input_variables": [value for name, value in variables.items() if name in referenced],
                        "credentials": [
                            {"id": item.id, "name": item.name, "type": item.auth_type, "is_default": item.is_default}
                            for item in credentials
                        ],
                    }
                )
        return plugins

    def run_datasource(
        self,
        context: RequestContext,
        dataset_id: str,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
        *,
        published: bool,
    ):
        """Stream the selected node under the token's credential visibility even when executing as workspace owner."""
        return self._execution.datasource(
            self._scope(context, dataset_id),
            node_id,
            inputs,
            datasource_type,
            credential_id,
            published=published,
            credential_actor_id=None,
        )

    def run(self, context: RequestContext, dataset_id: str, payload: PipelineRunApiEntity):
        """Run the selected version; published jobs return batch metadata and drafts honor the response mode."""
        return self._execution.generate(
            self._scope(context, dataset_id),
            payload.model_dump(),
            published=payload.is_published,
            preview=not payload.is_published,
            streaming=payload.response_mode == "streaming",
            credential_actor_id=None,
        )
