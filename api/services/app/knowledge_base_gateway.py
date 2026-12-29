"""Resolve the knowledge bases an app folder names, as the caller's own knowledge base list shows them."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from itertools import batched
from typing import Final, Protocol, override

from machinery.context import RequestContext
from services.app.package_folder_references import KnowledgeBases
from services.app_dsl_service import AppDslService
from services.knowledge.datasets.contracts import DatasetListFilter
from services.knowledge.entities.datasets import DatasetPage

# The most a listing returns at once.
_LOOKUP_BATCH: Final = 100


class AccessibleDatasets(Protocol):
    def list_accessible_datasets(self, context: RequestContext, query: DatasetListFilter) -> DatasetPage: ...


class KnowledgeBaseGateway(KnowledgeBases):
    def __init__(self, *, datasets: AccessibleDatasets) -> None:
        self._datasets = datasets

    @override
    def usable(self, context: RequestContext, references: Collection[str]) -> Mapping[str, str]:
        workspace_id = context.active_workspace_id
        ids = {ref: AppDslService.decrypt_dataset_id(encrypted_data=ref, tenant_id=workspace_id) for ref in references}
        known = sorted({dataset_id for dataset_id in ids.values() if dataset_id})
        accessible = {
            record["id"]
            for batch in batched(known, _LOOKUP_BATCH, strict=False)
            # A listing for selection does not ask the model providers, whose outage says nothing about access.
            for record in self._datasets.list_accessible_datasets(
                context, DatasetListFilter(ids=list(batch), limit=_LOOKUP_BATCH, for_selection=True)
            )["data"]
        }
        return {
            reference: AppDslService.encrypt_dataset_id(dataset_id=dataset_id, tenant_id=workspace_id)
            for reference, dataset_id in ids.items()
            if dataset_id is not None and dataset_id in accessible
        }
