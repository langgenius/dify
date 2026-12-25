"""Dataset administration gateways and response presentation."""

import datetime
from collections.abc import Sequence
from typing import Any, Protocol

from configs import dify_config
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.tools.signature import sign_upload_file_preview_url
from enums import CloudPlan
from graphon.model_runtime.entities.model_entities import ModelType
from libs.pagination import clamp_pagination
from machinery.context import RequestContext
from models.provider_ids import ModelProviderID
from services.app.query_service import RelatedApps
from services.enterprise import rbac_service
from services.feature_service import FeatureService
from services.knowledge.datasets.contracts import (
    DatasetListFilter,
    DatasetVisibility,
)
from services.knowledge.entities.datasets import DatasetDetailRecord, DatasetPage
from services.knowledge.entities.read_results import (
    ErrorDocuments,
    IndexingStatuses,
    QueryContent,
    QueryPage,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.upgrades.application import upgrade_discovery_response
from services.knowledge.upgrades.contracts import (
    KnowledgeFSUpgradeModelPreferences,
    UpgradeJob,
)
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.rbac import contracts as rbac_contracts
from services.rbac.members import MemberService
from services.tag_application_service import TagTargetQuery
from tasks.initialize_created_app_rbac_access_task import initialize_created_app_rbac_access_task


def _normalize_provider(item: DatasetDetailRecord) -> DatasetDetailRecord:
    if item["indexing_technique"] == "high_quality" and item["embedding_model_provider"]:
        item["embedding_model_provider"] = str(ModelProviderID(item["embedding_model_provider"]))
    return item


class DatasetReads(Protocol):
    def get_upgrade_model_preferences(self, ref: DatasetRef) -> tuple[str, KnowledgeFSUpgradeModelPreferences]: ...
    def visible_page(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
        account_visibility: bool,
        rbac_enabled: bool,
        tag_target_ids: Sequence[str] | None,
        page: int,
        limit: int,
    ) -> tuple[list[DatasetDetailRecord], int, dict[str, UpgradeJob]]: ...
    def get_dataset(self, ref: DatasetRef) -> DatasetDetailRecord: ...
    def queries(self, ref: DatasetRef, *, page: int, limit: int) -> QueryPage: ...
    def related_app_ids(self, ref: DatasetRef) -> list[str]: ...
    def indexing_status(self, ref: DatasetRef) -> IndexingStatuses: ...
    def error_documents(self, ref: DatasetRef) -> ErrorDocuments: ...
    def partial_members(self, ref: DatasetRef) -> list[str]: ...
    def auto_disabled_document_ids(self, ref: DatasetRef, created_after: datetime.datetime) -> list[str]: ...


class DatasetOperationsAdapter:
    def __init__(
        self,
        *,
        datasets: DatasetReads,
        tags: TagTargetQuery,
        app_queries: RelatedApps,
        members: MemberService,
    ) -> None:
        self._datasets = datasets
        self._tags = tags
        self._app_queries = app_queries
        self._members_service = members

    def visibility(self, context: RequestContext) -> DatasetVisibility:
        permissions = self._members_service.permissions(context.active_workspace_id, context.account_id)
        scope = (
            rbac_service.RBACService.DatasetAccess.whitelist_resources(context.active_workspace_id, context.account_id)
            if dify_config.RBAC_ENABLED
            else None
        )
        return DatasetVisibility(
            default_permissions=permissions.dataset.default_permission_keys,
            workspace_permissions=permissions.workspace.permission_keys,
            overrides={item.resource_id: item.permission_keys for item in permissions.dataset.overrides},
            unrestricted=scope is None or scope.unrestricted,
            whitelist_ids=scope.resource_ids if scope is not None else (),
        )

    def embedding_models(self, workspace_id: str) -> set[str]:
        manager = create_plugin_provider_manager(tenant_id=workspace_id)
        models = manager.get_configurations(tenant_id=workspace_id).get_models(
            model_type=ModelType.TEXT_EMBEDDING, only_active=True
        )
        return {f"{model.model}:{model.provider.provider}" for model in models}

    def get_upgrade_model_preferences(self, ref: DatasetRef) -> tuple[str, KnowledgeFSUpgradeModelPreferences]:
        return self._datasets.get_upgrade_model_preferences(ref)

    def list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
    ) -> DatasetPage:
        """List datasets visible to the account actor within its resolved scope.

        Fails with ``DatasetAccessDeniedError`` when the actor is not a member
        of the active workspace.
        """
        return self._list_datasets(context, query, accessible_ids, include_own, account_visibility=True)

    def list_workspace_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        resource_ids: list[str] | None,
    ) -> DatasetPage:
        """List workspace datasets without applying any account's dataset ACL.

        The caller must already be admitted to the whole workspace (Dataset
        Service API). The result is bounded by the active workspace and, when
        ``resource_ids`` is not ``None``, by that resource grant; the context
        account's role, legacy permissions and ``query.include_all`` do not
        affect it.
        """
        return self._list_datasets(context, query, resource_ids, False, account_visibility=False)

    def _list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
        *,
        account_visibility: bool,
    ) -> DatasetPage:
        page, limit = clamp_pagination(query.page, query.limit, 100)
        tag_target_ids = (
            self._tags.find_target_ids(
                tenant_id=context.active_workspace_id,
                tag_type="knowledge",
                tag_ids=list(query.tag_ids),
                match_all=True,
            )
            if query.tag_ids and not query.ids
            else None
        )
        data, total, upgrade_jobs = self._datasets.visible_page(
            tenant_id=context.active_workspace_id,
            actor_id=context.account_id,
            query=query,
            accessible_ids=accessible_ids,
            include_own=include_own,
            account_visibility=account_visibility,
            rbac_enabled=dify_config.RBAC_ENABLED,
            tag_target_ids=tag_target_ids,
            page=page,
            limit=limit,
        )
        knowledge_fs_enabled = get_knowledge_fs_features().enabled
        for item in data:
            _normalize_provider(item)
            item["knowledge_fs_upgrade"] = upgrade_discovery_response(
                upgrade_jobs.get(item["id"]),
                feature_enabled=knowledge_fs_enabled,
                dataset_provider=str(item["provider"]),
            ).model_dump(mode="json", exclude={"models"})
        return {
            "data": data,
            "has_more": (query.for_selection or not query.ids) and page * limit < total,
            "total": total,
            "page": page,
            "limit": limit,
        }

    @staticmethod
    def initialize_creator_access(context: RequestContext, dataset_id: str) -> None:
        if not dify_config.RBAC_ENABLED:
            return
        auto_include = dify_config.RBAC_DATASET_AUTO_INCLUDE_WORKSPACE_MEMBERS
        rbac_service.RBACService.DatasetAccess.replace_whitelist(
            context.active_workspace_id,
            context.account_id,
            dataset_id,
            rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=auto_include),
        )
        rbac_service.sync_creator_access_policy_member_bindings(
            context.active_workspace_id,
            context.account_id,
            rbac_contracts.RBACResourceType.DATASET,
            dataset_id,
        )
        if auto_include:
            initialize_created_app_rbac_access_task.delay(
                context.active_workspace_id, context.account_id, dataset_id=dataset_id
            )

    def get_dataset(self, context: RequestContext, ref: DatasetRef) -> DatasetDetailRecord:
        return _normalize_provider(self._datasets.get_dataset(ref))

    def is_in_use(self, ref: DatasetRef) -> bool:
        return bool(self._datasets.related_app_ids(ref))

    def queries(self, ref: DatasetRef, *, page: int, limit: int) -> QueryPage:
        page, limit = clamp_pagination(page, limit, 100)
        result = self._datasets.queries(ref, page=page, limit=limit)
        for query in result["data"]:
            sign_query_files(query["queries"])
        return result

    def related_apps(self, ref: DatasetRef) -> dict[str, Any]:
        app_ids = self._datasets.related_app_ids(ref)
        apps = self._app_queries.related_apps(ref.tenant_id, app_ids)
        return {"data": apps, "total": len(apps)}

    def indexing_status(self, ref: DatasetRef) -> IndexingStatuses:
        return self._datasets.indexing_status(ref)

    def error_documents(self, ref: DatasetRef) -> ErrorDocuments:
        return self._datasets.error_documents(ref)

    def partial_members(self, ref: DatasetRef) -> list[str]:
        return self._datasets.partial_members(ref)

    def auto_disable_logs(self, ref: DatasetRef) -> dict[str, Any]:
        if not FeatureService.has_knowledge_subscription_limits():
            return {"document_ids": [], "count": 0}
        if FeatureService.get_workspace_plan(ref.tenant_id) == CloudPlan.SANDBOX:
            return {"document_ids": [], "count": 0}
        document_ids = self._datasets.auto_disabled_document_ids(
            ref, datetime.datetime.now() - datetime.timedelta(days=30)
        )
        return {"document_ids": document_ids, "count": len(document_ids)}


def sign_query_files(records: list[QueryContent]) -> None:
    for record in records:
        if file := record.get("file_info"):
            file["source_url"] = sign_upload_file_preview_url(file["id"], file["extension"])
