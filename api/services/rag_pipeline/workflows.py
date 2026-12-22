"""Console RAG workflow use cases and their persistence ports."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from fields.workflow_version_fields import WorkflowResponse
from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import KnowledgeConfiguration
from services.errors.app import WorkflowNotFoundError
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.dataset_access import DatasetAccess, DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.datasets.application import (
    DatasetModelConfigurationGateway,
    prepare_rag_pipeline_dataset_update,
)
from services.knowledge.datasets.contracts import (
    DatasetUpdateSnapshot,
    PreparedRagPipelineDatasetUpdate,
    RagPipelineDatasetSettings,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.rag_pipeline.datasource_parameters import datasource_variable_names
from services.rag_pipeline.entity.workflow import (
    DraftChanges,
    DraftRevision,
    PipelineScope,
    PublicationSource,
    StepInputs,
)


class PipelineDatasets(Protocol):
    def get_dataset_id_by_pipeline(self, workspace_id: str, pipeline_id: str) -> str | None: ...
    def get_update_snapshot(self, ref: DatasetRef, /) -> DatasetUpdateSnapshot | None: ...


class WorkflowStepInputs(Protocol):
    def step_inputs(self, scope: PipelineScope, *, draft: bool) -> StepInputs | None: ...


class WorkflowVersions(WorkflowStepInputs, Protocol):
    def read(self, scope: PipelineScope, *, draft: bool) -> WorkflowResponse | None: ...
    def list_versions(
        self, scope: PipelineScope, page: int, limit: int, user_id: str | None, named_only: bool
    ) -> tuple[list[WorkflowResponse], bool]: ...
    def sync(self, scope: PipelineScope, changes: DraftChanges) -> DraftRevision: ...
    def restore(self, scope: PipelineScope, workflow_id: str) -> DraftRevision: ...
    def publication_source(self, scope: PipelineScope) -> PublicationSource: ...
    def publish(
        self, scope: PipelineScope, source: PublicationSource, changes: Sequence[PreparedRagPipelineDatasetUpdate]
    ) -> datetime: ...
    def update(self, scope: PipelineScope, workflow_id: str, fields: dict[str, Any]) -> WorkflowResponse: ...
    def delete(self, scope: PipelineScope, workflow_id: str) -> list[str]: ...


class RetireWorkflowAgents(Protocol):
    def __call__(self, *, tenant_id: str, agent_ids: Sequence[str], account_id: str) -> None: ...


class PipelineWorkflows:
    def __init__(
        self,
        versions: WorkflowVersions,
        datasets: PipelineDatasets,
        access: DatasetAccess,
        models: DatasetModelConfigurationGateway,
        retire_agents: RetireWorkflowAgents,
    ) -> None:
        self._versions = versions
        self._datasets = datasets
        self._access = access
        self._models = models
        self._retire_agents = retire_agents

    def scope(self, context: RequestContext, pipeline_id: str) -> PipelineScope:
        """Resolve the owning dataset and enforce visibility before any workflow operation."""
        dataset_id = self._datasets.get_dataset_id_by_pipeline(context.active_workspace_id, pipeline_id)
        if dataset_id is None:
            raise PipelineNotFoundError()
        self._access.require_accessible(context, dataset_id)
        return PipelineScope(context, dataset_id, pipeline_id)

    def history(self, scope: PipelineScope, page: int, limit: int, user_id: str | None, named_only: bool):
        """List versions for the authorized dataset, optionally filtering by the signed-in author."""
        if user_id and user_id != scope.context.account_id:
            raise DatasetAccessDeniedError()
        items, has_more = self._versions.list_versions(scope, page, limit, user_id, named_only)
        return {"items": items, "has_more": has_more, "page": page, "limit": limit}

    def publish(self, scope: PipelineScope) -> datetime:
        """Prepare provider-backed dataset settings without holding the publication transaction open."""
        source = self._versions.publication_source(scope)
        changes = []
        for node in json.loads(source.graph).get("nodes", []):
            data = node.get("data", {})
            if data.get("type") == "knowledge-index":
                configuration = KnowledgeConfiguration.model_validate(data)
                snapshot = self._datasets.get_update_snapshot(scope.dataset)
                if snapshot is None:
                    raise DatasetNotFoundError()
                changes.append(
                    prepare_rag_pipeline_dataset_update(
                        tenant_id=scope.dataset.tenant_id,
                        dataset_id=scope.dataset_id,
                        actor_id=scope.context.account_id,
                        snapshot=snapshot,
                        has_published=source.is_published,
                        models=self._models,
                        settings=RagPipelineDatasetSettings(
                            chunk_structure=configuration.chunk_structure,
                            indexing_technique=configuration.indexing_technique,
                            embedding_model_provider=configuration.embedding_model_provider or None,
                            embedding_model=configuration.embedding_model or None,
                            keyword_number=configuration.keyword_number,
                            retrieval_model=configuration.retrieval_model.model_dump(),
                            summary_index_setting=configuration.summary_index_setting,
                        ),
                    )
                )
        return self._versions.publish(scope, source, changes)

    def delete(self, scope: PipelineScope, workflow_id: str) -> None:
        """Retire inline agents only after the version deletion has committed."""
        candidates = self._versions.delete(scope, workflow_id)
        if candidates:
            self._retire_agents(
                tenant_id=scope.dataset.tenant_id, agent_ids=candidates, account_id=scope.context.account_id
            )

    def draft(self, scope: PipelineScope) -> WorkflowResponse:
        """A missing draft is a domain failure; an unpublished pipeline may still have a draft."""
        workflow = self._versions.read(scope, draft=True)
        if workflow is None:
            raise DraftMissingError()
        return workflow

    def published(self, scope: PipelineScope) -> WorkflowResponse | None:
        """Return the active published version or the public null result."""
        return self._versions.read(scope, draft=False)

    def save(self, scope: PipelineScope, changes: DraftChanges) -> DraftRevision:
        """Save the parsed draft only against its supplied graph revision."""
        return self._versions.sync(scope, changes)

    def restore(self, scope: PipelineScope, workflow_id: str) -> DraftRevision:
        """Copy the selected published snapshot to the draft."""
        return self._versions.restore(scope, workflow_id)

    def update(self, scope: PipelineScope, workflow_id: str, fields: dict[str, Any]) -> WorkflowResponse:
        """Apply supplied version labels, refusing empty updates."""
        if not fields:
            raise ValueError("No valid fields to update")
        return self._versions.update(scope, workflow_id, fields)

    def parameters(
        self, scope: PipelineScope, node_id: str, *, draft: bool, preprocessing: bool
    ) -> list[dict[str, Any]]:
        """Return referenced datasource inputs first, then remaining node or shared processing inputs."""
        inputs = self._versions.step_inputs(scope, draft=draft)
        if inputs is None:
            raise ValueError("Workflow not initialized")
        node = next((n.get("data") for n in inputs.nodes if n.get("id") == node_id), None)
        if preprocessing and not node:
            raise ValueError("Datasource node data not found")
        used = datasource_variable_names(node.get("datasource_parameters") if node else None)
        variables = {variable["variable"]: variable for variable in inputs.variables}
        if preprocessing:
            return [variable for name, variable in variables.items() if name in used]
        return [
            variable
            for name, variable in variables.items()
            if name not in used and variable.get("belong_to_node_id") in (node_id, "shared")
        ]


class DraftMissingError(WorkflowNotFoundError):
    """The console editor has not initialized its draft."""
