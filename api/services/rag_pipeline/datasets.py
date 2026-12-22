"""Application use cases for creating a console RAG pipeline knowledge base."""

from collections.abc import Callable
from typing import Protocol

from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import (
    IconInfo,
    default_pipeline_dataset_icon,
)
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.knowledge.datasets.contracts import RagPipelineDatasetCreateMutation
from services.knowledge.entities.datasets import DatasetDetailRecord
from services.rag_pipeline.dataset_from_dsl import CreateDatasetFromDslCommand, PipelineDatasetFromDslService
from services.rag_pipeline.dsl.contracts import DatasetIconChoice, PipelineImportResult


class PipelineDatasetStore(Protocol):
    def create_rag_pipeline_dataset(self, mutation: RagPipelineDatasetCreateMutation) -> str: ...


class PipelineDatasetCreation:
    def __init__(
        self,
        store: PipelineDatasetStore,
        importer: PipelineDatasetFromDslService,
        finish_created_dataset: Callable[[RequestContext, str], DatasetDetailRecord],
        permission_keys: Callable[[RequestContext, str], list[str]],
    ) -> None:
        self._store = store
        self._importer = importer
        self._finish_created_dataset = finish_created_dataset
        self._permission_keys = permission_keys

    def create_from_template(
        self, context: RequestContext, *, yaml_content: str, icon: IconInfo | None
    ) -> PipelineImportResult:
        if context.resource_dataset_ids is not None:
            raise DatasetAccessDeniedError()
        return self._importer.create(
            context,
            CreateDatasetFromDslCommand(
                yaml_content=yaml_content,
                icon=DatasetIconChoice(**(icon or default_pipeline_dataset_icon()).model_dump()),
            ),
        )

    def create_empty(self, context: RequestContext) -> DatasetDetailRecord:
        if context.resource_dataset_ids is not None:
            raise DatasetAccessDeniedError()
        dataset_id = self._store.create_rag_pipeline_dataset(
            RagPipelineDatasetCreateMutation(
                tenant_id=context.active_workspace_id,
                actor_id=context.account_id,
                name=None,
                description="",
                permission="only_me",
                icon_info=default_pipeline_dataset_icon().model_dump(),
            )
        )
        dataset = self._finish_created_dataset(context, dataset_id)
        dataset["permission_keys"] = self._permission_keys(context, dataset_id)
        return dataset
