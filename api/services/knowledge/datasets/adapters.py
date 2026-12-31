"""Session-owning dataset administration adapters."""

import datetime
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from configs import dify_config
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from enums import CloudPlan
from graphon.model_runtime.entities.model_entities import ModelType
from libs.pagination import clamp_pagination
from machinery.context import RequestContext
from models import Dataset, Document
from models.dataset import DatasetPermissionEnum
from models.provider import TenantDefaultModel
from models.provider_ids import ModelProviderID
from repositories.knowledge.dataset_read_repository import (
    get_dataset_list_actor_role,
    list_auto_disabled_document_ids,
    list_dataset_permission_member_ids,
    list_dataset_queries,
    list_related_apps,
    list_visible_datasets,
    list_visible_datasets_by_ids,
)
from repositories.knowledge.dataset_repository import _get_dataset
from repositories.knowledge.document_query_repository import (
    get_document_segment_counts,
    get_error_documents,
    list_dataset_documents,
)
from services.app.query_service import RelatedApps
from services.dataset_knowledge_fs_upgrade_service import (
    KnowledgeFSUpgradeModelPreferences,
    KnowledgeFSUpgradeSnapshotService,
    upgrade_discovery_response,
)
from services.enterprise import rbac_service
from services.feature_service import FeatureService
from services.knowledge.dataset_access import (
    DatasetAccessDeniedError,
    DatasetNotFoundError,
)
from services.knowledge.dataset_read_service import (
    get_dataset_queries,
    load_dataset_detail,
    load_dataset_details,
)
from services.knowledge.datasets.availability import is_embedding_available
from services.knowledge.datasets.contracts import (
    DatasetListFilter,
    DatasetVisibility,
)
from services.knowledge.entities.datasets import (
    DatasetAvailabilityFilter,
    DatasetDetailRecord,
    DatasetPage,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.product_dto import KnowledgeFSUpgradeModelChoice
from services.rbac import contracts as rbac_contracts
from services.rbac.members import MemberService
from services.tag_application_service import TagTargetQuery
from tasks.initialize_created_app_rbac_access_task import initialize_created_app_rbac_access_task


def require_dataset(session: Session, ref: DatasetRef) -> Dataset:
    dataset = _get_dataset(session, ref)
    if dataset is None:
        raise DatasetNotFoundError()
    return dataset


def _normalize_provider(item: DatasetDetailRecord) -> DatasetDetailRecord:
    item["embedding_model_provider"] = _canonical_embedding_provider(
        item["indexing_technique"], item["embedding_model_provider"]
    )
    return item


def _canonical_embedding_provider(indexing_technique: str | None, embedding_model_provider: str | None) -> str | None:
    """Return a stored provider id in the canonical form used by list responses.

    Preconditions: both values come from the same dataset row.
    Postconditions: an empty value is preserved and a value the plugin identifier
    rejects is returned unchanged so one malformed legacy row cannot fail a whole
    filtered list request. No state is mutated.
    """
    if indexing_technique != IndexTechniqueType.HIGH_QUALITY or not embedding_model_provider:
        return embedding_model_provider
    try:
        return str(ModelProviderID(embedding_model_provider))
    except (ValueError, NotFound):
        return embedding_model_provider


def _unavailable_dataset_ids(
    session: Session,
    *,
    tenant_id: str,
    embedding_models: set[str],
    dataset_ids: Sequence[str] | None = None,
) -> set[str]:
    """Return the tenant's dataset ids whose embedding configuration is unusable.

    Preconditions: ``session`` is a read session, ``embedding_models`` holds the
    workspace's active ``"<model>:<provider>"`` keys, and ``dataset_ids`` limits
    the scan to a requested id set (``None`` scans every dataset of the tenant).
    Postconditions: returns the ids for which the shared list availability rule
    is false. The scan reads configuration columns only and never mutates state.
    """
    stmt = select(
        Dataset.id,
        Dataset.indexing_technique,
        Dataset.embedding_model,
        Dataset.embedding_model_provider,
    ).where(Dataset.tenant_id == tenant_id)
    if dataset_ids is not None:
        stmt = stmt.where(Dataset.id.in_(dataset_ids))
    return {
        row.id
        for row in session.execute(stmt)
        if not is_embedding_available(
            indexing_technique=row.indexing_technique,
            embedding_model=row.embedding_model,
            embedding_model_provider=_canonical_embedding_provider(
                row.indexing_technique, row.embedding_model_provider
            ),
            embedding_models=embedding_models,
            listing=True,
        )
    }


def _upgrade_model_choice(provider: object, model: object) -> KnowledgeFSUpgradeModelChoice | None:
    """Return a complete model choice; invalid legacy values map to ``None``."""
    if not isinstance(provider, str) or not provider or not isinstance(model, str) or not model:
        return None
    return KnowledgeFSUpgradeModelChoice(provider=provider, model=model)


def _status(document: Document, counts: tuple[int, int] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": document.id,
        "indexing_status": document.indexing_status,
        "processing_started_at": document.processing_started_at,
        "parsing_completed_at": document.parsing_completed_at,
        "cleaning_completed_at": document.cleaning_completed_at,
        "splitting_completed_at": document.splitting_completed_at,
        "completed_at": document.completed_at,
        "paused_at": document.paused_at,
        "error": document.error,
        "stopped_at": document.stopped_at,
    }
    if counts is not None:
        result.update(completed_segments=counts[0], total_segments=counts[1])
    return result


class SQLAlchemyDatasetOperations:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        tags: TagTargetQuery,
        app_queries: RelatedApps,
        members: MemberService,
    ) -> None:
        self._sessions = session_factory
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
        """Return choices and defaults for one tenant-owned dataset.

        ``ref`` supplies the complete tenant and dataset scope. The result includes
        only that tenant's defaults; invalid legacy choices become ``None``. A
        missing or foreign-scoped dataset raises ``DatasetNotFoundError``.
        """
        with self._sessions() as session:
            dataset = require_dataset(session, ref)
            defaults: dict[ModelType, KnowledgeFSUpgradeModelChoice] = {}
            rows = session.scalars(
                select(TenantDefaultModel).where(
                    TenantDefaultModel.tenant_id == ref.tenant_id,
                    TenantDefaultModel.model_type.in_((ModelType.TEXT_EMBEDDING, ModelType.RERANK, ModelType.LLM)),
                )
            )
            for row in rows:
                choice = _upgrade_model_choice(row.provider_name, row.model_name)
                if choice is not None:
                    defaults[row.model_type] = choice
            retrieval = dataset.retrieval_model if isinstance(dataset.retrieval_model, Mapping) else {}
            reranking = retrieval.get("reranking_model") or {}
            if not isinstance(reranking, Mapping):
                reranking = {}
            return str(dataset.provider or ""), KnowledgeFSUpgradeModelPreferences(
                embedding=_upgrade_model_choice(dataset.embedding_model_provider, dataset.embedding_model),
                rerank=_upgrade_model_choice(
                    reranking.get("reranking_provider_name"),
                    reranking.get("reranking_model_name"),
                ),
                defaults=defaults,
            )

    def list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
        *,
        embedding_models: set[str] | None = None,
    ) -> DatasetPage:
        """List datasets visible to the account actor within its resolved scope.

        Fails with ``DatasetAccessDeniedError`` when the actor is not a member
        of the active workspace.
        """
        return self._list_datasets(
            context, query, accessible_ids, include_own, account_visibility=True, embedding_models=embedding_models
        )

    def list_workspace_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        resource_ids: list[str] | None,
        *,
        embedding_models: set[str] | None = None,
    ) -> DatasetPage:
        """List workspace datasets without applying any account's dataset ACL.

        The caller must already be admitted to the whole workspace (Dataset
        Service API). The result is bounded by the active workspace and, when
        ``resource_ids`` is not ``None``, by that resource grant; the context
        account's role, legacy permissions and ``query.include_all`` do not
        affect it.
        """
        return self._list_datasets(
            context, query, resource_ids, False, account_visibility=False, embedding_models=embedding_models
        )

    def _list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
        *,
        account_visibility: bool,
        embedding_models: set[str] | None,
    ) -> DatasetPage:
        """Return one filtered, paginated page of datasets for the active workspace.

        Preconditions: ``embedding_models`` holds the workspace's active
        ``"<model>:<provider>"`` keys. The availability filter is resolved before
        pagination so page contents and ``total`` describe the same rows.
        Postconditions: the page, ``total`` and ``has_more`` reflect the keyword,
        tag, creator, permission and availability filters together.
        """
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
        with self._sessions() as session:
            # The role only feeds account visibility; workspace-scope callers are
            # not acting as a member and must not be rejected for lacking one.
            actor_role = (
                get_dataset_list_actor_role(
                    session,
                    tenant_id=context.active_workspace_id,
                    actor_id=context.account_id,
                )
                if account_visibility
                else None
            )
            if account_visibility and actor_role is None:
                raise DatasetAccessDeniedError()
            unavailable_dataset_ids = (
                None
                if query.availability is DatasetAvailabilityFilter.ALL
                else _unavailable_dataset_ids(
                    session,
                    tenant_id=context.active_workspace_id,
                    embedding_models=embedding_models
                    if embedding_models is not None
                    else self.embedding_models(context.active_workspace_id),
                    dataset_ids=list(query.ids) if query.ids else None,
                )
            )
            if query.ids and not query.for_selection:
                datasets, total = list_visible_datasets_by_ids(
                    session,
                    tenant_id=context.active_workspace_id,
                    dataset_ids=query.ids,
                    actor_id=context.account_id,
                    actor_role=actor_role,
                    rbac_enabled=dify_config.RBAC_ENABLED,
                    include_all=query.include_all,
                    accessible_dataset_ids=accessible_ids,
                    include_own_datasets=include_own,
                    account_visibility=account_visibility,
                    creator_ids=query.creator_ids,
                    only_unavailable=query.availability is DatasetAvailabilityFilter.UNAVAILABLE,
                    unavailable_dataset_ids=unavailable_dataset_ids,
                )
            else:
                datasets, total = list_visible_datasets(
                    session,
                    tenant_id=context.active_workspace_id,
                    actor_id=context.account_id,
                    actor_role=actor_role,
                    rbac_enabled=dify_config.RBAC_ENABLED,
                    include_all=query.include_all,
                    accessible_dataset_ids=accessible_ids,
                    include_own_datasets=include_own,
                    account_visibility=account_visibility,
                    keyword=query.keyword,
                    tag_target_ids=tag_target_ids,
                    page=page,
                    per_page=limit,
                    creator_ids=query.creator_ids,
                    for_selection=query.for_selection,
                    dataset_ids=query.ids or None,
                    only_unavailable=query.availability is DatasetAvailabilityFilter.UNAVAILABLE,
                    unavailable_dataset_ids=unavailable_dataset_ids,
                )
            data = load_dataset_details(datasets, session=session)
            partial_ids = [item["id"] for item in data if item["permission"] == "partial_members"]
            members = list_dataset_permission_member_ids(
                session,
                tenant_id=context.active_workspace_id,
                dataset_ids=partial_ids,
            )
            upgrade_jobs = KnowledgeFSUpgradeSnapshotService(self._sessions).get_latest_by_dataset_ids(
                tenant_id=context.active_workspace_id,
                dataset_ids=[item["id"] for item in data],
                session=session,
            )
            knowledge_fs_enabled = get_knowledge_fs_features().enabled
            for item in data:
                _normalize_provider(item)
                item["partial_member_list"] = list(members.get(item["id"], ()))
                item["knowledge_fs_upgrade"] = upgrade_discovery_response(
                    upgrade_jobs.get(item["id"]),
                    feature_enabled=knowledge_fs_enabled,
                    dataset_provider=str(item["provider"]),
                ).model_dump(mode="json")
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
        with self._sessions() as session:
            dataset = require_dataset(session, ref)
            result = load_dataset_detail(dataset, session=session)
            if dataset.permission == DatasetPermissionEnum.PARTIAL_TEAM:
                result["partial_member_list"] = self._members(session, ref)
            return _normalize_provider(result)

    def is_in_use(self, ref: DatasetRef) -> bool:
        with self._sessions() as session:
            require_dataset(session, ref)
            return bool(list_related_apps(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id))

    def queries(self, ref: DatasetRef, *, page: int, limit: int) -> dict[str, Any]:
        page, limit = clamp_pagination(page, limit, 100)
        with self._sessions() as session:
            require_dataset(session, ref)
            queries, total = list_dataset_queries(
                session,
                tenant_id=ref.tenant_id,
                dataset_id=ref.dataset_id,
                page=page,
                per_page=limit,
            )
            data = [
                {
                    "id": query.id,
                    "queries": get_dataset_queries(query, session=session),
                    "source": query.source,
                    "source_app_id": query.source_app_id,
                    "created_by_role": query.created_by_role,
                    "created_by": query.created_by,
                    "created_at": query.created_at,
                }
                for query in queries
            ]
            return {"data": data, "has_more": page * limit < total, "total": total, "page": page, "limit": limit}

    def related_apps(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            require_dataset(session, ref)
            joins = list_related_apps(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
            app_ids = [join.app_id for join in joins]
        apps = self._app_queries.related_apps(ref.tenant_id, app_ids)
        return {"data": apps, "total": len(apps)}

    def indexing_status(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            require_dataset(session, ref)
            documents = list_dataset_documents(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
            counts = get_document_segment_counts(session, documents)
            return {"data": [_status(document, counts.get(document.id, (0, 0))) for document in documents]}

    def error_documents(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            require_dataset(session, ref)
            documents = get_error_documents(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
            return {"data": [_status(document) for document in documents], "total": len(documents)}

    @staticmethod
    def _members(session: Session, ref: DatasetRef) -> list[str]:
        members = list_dataset_permission_member_ids(
            session,
            tenant_id=ref.tenant_id,
            dataset_ids=(ref.dataset_id,),
        )
        return list(members.get(ref.dataset_id, ()))

    def partial_members(self, ref: DatasetRef) -> list[str]:
        with self._sessions() as session:
            require_dataset(session, ref)
            return self._members(session, ref)

    def auto_disable_logs(self, ref: DatasetRef) -> dict[str, Any]:
        if not FeatureService.has_knowledge_subscription_limits():
            return {"document_ids": [], "count": 0}
        if FeatureService.get_workspace_plan(ref.tenant_id) == CloudPlan.SANDBOX:
            return {"document_ids": [], "count": 0}
        with self._sessions() as session:
            require_dataset(session, ref)
            document_ids = list_auto_disabled_document_ids(
                session,
                tenant_id=ref.tenant_id,
                dataset_id=ref.dataset_id,
                created_after=datetime.datetime.now() - datetime.timedelta(days=30),
            )
            return {"document_ids": document_ids, "count": len(document_ids)}
