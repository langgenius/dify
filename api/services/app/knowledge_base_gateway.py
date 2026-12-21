"""Resolve the knowledge bases an app folder names, as the caller's own knowledge base list shows them."""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, override

from machinery.context import RequestContext
from services.app.package_folder_rules import KnowledgeBases
from services.app_dsl_service import AppDslService
from services.knowledge.datasets.contracts import DatasetListFilter
from services.knowledge.entities.datasets import DatasetPage


class AccessibleDatasets(Protocol):
    def list_accessible_datasets(self, context: RequestContext, query: DatasetListFilter) -> DatasetPage: ...


class KnowledgeBaseGateway(KnowledgeBases):
    def __init__(self, *, datasets: AccessibleDatasets) -> None:
        self._datasets = datasets

    @override
    def usable(self, context: RequestContext, references: Collection[str]) -> Collection[str]:
        workspace_id = context.active_workspace_id
        ids = {ref: AppDslService.decrypt_dataset_id(encrypted_data=ref, tenant_id=workspace_id) for ref in references}
        known = sorted({dataset_id for dataset_id in ids.values() if dataset_id})
        if not known:
            return frozenset()
        page = self._datasets.list_accessible_datasets(context, DatasetListFilter(ids=known, limit=len(known)))
        accessible = {record["id"] for record in page["data"]}
        return frozenset(reference for reference, dataset_id in ids.items() if dataset_id in accessible)
