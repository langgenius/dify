"""Session-owning dataset administration adapters."""

from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from configs import dify_config
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from graphon.model_runtime.entities.model_entities import ModelType
from libs.pagination import clamp_pagination
from machinery.context import RequestContext
from models import Account, Dataset, Document
from models.dataset import DatasetPermission, DatasetPermissionEnum
from models.provider_ids import ModelProviderID
from repositories.knowledge.dataset_read_repository import get_external_knowledge_info
from repositories.knowledge.dataset_repository import _get_dataset
from services.app.query_service import RelatedApps
from services.dataset_knowledge_fs_upgrade_service import KnowledgeFSUpgradeSnapshotService, upgrade_discovery_response
from services.enterprise import rbac_service
from services.errors.base import NoPermissionError
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.dataset_read_service import get_dataset_queries, load_dataset_detail, load_dataset_details
from services.knowledge.dataset_service import DatasetPermissionService, DatasetService, DocumentService
from services.knowledge.datasets.application import (
    DatasetListFilter,
    DatasetVisibility,
)
from services.knowledge.datasets.availability import is_embedding_available
from services.knowledge.entities.datasets import (
    DatasetAvailabilityFilter,
    DatasetDetailRecord,
    DatasetPage,
)
from services.knowledge.resource_scope import DatasetRef
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.rbac import contracts as rbac_contracts
from services.rbac.members import MemberService
from services.tag_application_service import TagTargetQuery


@contextmanager
def _translate_permissions() -> Generator[None]:
    try:
        yield
    except NoPermissionError as error:
        raise DatasetAccessDeniedError() from error


def require_dataset(session: Session, ref: DatasetRef) -> Dataset:
    dataset = _get_dataset(session, ref)
    if dataset is None:
        raise DatasetNotFoundError()
    return dataset


def load_actor(session: Session, context: RequestContext) -> Account:
    account = session.get(Account, context.account_id)
    if account is None:
        raise DatasetAccessDeniedError()
    account.set_tenant_id_with_session(context.active_workspace_id, session=session)
    return account


def _normalize_provider(item: DatasetDetailRecord) -> DatasetDetailRecord:
    if item["indexing_technique"] == "high_quality" and item["embedding_model_provider"]:
        item["embedding_model_provider"] = str(ModelProviderID(item["embedding_model_provider"]))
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

    def list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        *,
        embedding_models: set[str],
    ) -> DatasetPage:
        """Return one filtered, paginated page of datasets for the active workspace.

        Preconditions: ``embedding_models`` holds the workspace's active
        ``"<model>:<provider>"`` keys. The availability filter is resolved before
        pagination so page contents and ``total`` describe the same rows.
        Postconditions: the page, ``total`` and ``has_more`` reflect the keyword,
        tag, creator, permission and availability filters together.
        """
        page, limit = clamp_pagination(query.page, query.limit, 100)
        with self._sessions() as session:
            account = load_actor(session, context)
            unavailable_dataset_ids = (
                None
                if query.availability is DatasetAvailabilityFilter.ALL
                else _unavailable_dataset_ids(
                    session,
                    tenant_id=context.active_workspace_id,
                    embedding_models=embedding_models,
                    dataset_ids=list(query.ids) if query.ids else None,
                )
            )
            if query.ids and not query.for_selection:
                datasets, total = DatasetService.get_datasets_by_ids(
                    list(query.ids),
                    context.active_workspace_id,
                    user=account,
                    accessible_dataset_ids=accessible_ids,
                    session=session,
                    availability=query.availability,
                    unavailable_dataset_ids=unavailable_dataset_ids,
                )
            else:
                datasets, total = DatasetService.get_datasets(
                    page,
                    limit,
                    session,
                    context.active_workspace_id,
                    account,
                    query.keyword,
                    list(query.tag_ids),
                    query.include_all,
                    creator_ids=list(query.creator_ids),
                    tags=self._tags,
                    for_selection=query.for_selection,
                    ids=list(query.ids) if query.ids else None,
                    accessible_dataset_ids=accessible_ids,
                    availability=query.availability,
                    unavailable_dataset_ids=unavailable_dataset_ids,
                )
            data = load_dataset_details(datasets, session=session)
            partial_ids = [item["id"] for item in data if item["permission"] == "partial_members"]
            members: dict[str, list[str]] = {}
            if partial_ids:
                for dataset_id, account_id in session.execute(
                    select(DatasetPermission.dataset_id, DatasetPermission.account_id).where(
                        DatasetPermission.dataset_id.in_(partial_ids),
                        DatasetPermission.tenant_id == context.active_workspace_id,
                    )
                ):
                    members.setdefault(dataset_id, []).append(account_id)
            upgrade_jobs = KnowledgeFSUpgradeSnapshotService(self._sessions).get_latest_by_dataset_ids(
                tenant_id=context.active_workspace_id,
                dataset_ids=[item["id"] for item in data],
                session=session,
            )
            knowledge_fs_enabled = get_knowledge_fs_features().enabled
            for item in data:
                _normalize_provider(item)
                item["partial_member_list"] = members.get(item["id"], [])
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

    def _detail(self, session: Session, context: RequestContext, dataset: Dataset) -> DatasetDetailRecord:
        result = load_dataset_detail(dataset, session=session)
        permissions = self._members_service.resource_permissions(
            context.active_workspace_id, context.account_id, rbac_contracts.RBACResourceType.DATASET, [dataset.id]
        )
        result["permission_keys"] = permissions.get(dataset.id, [])
        return result

    def get_dataset(self, context: RequestContext, ref: DatasetRef) -> DatasetDetailRecord:
        with self._sessions() as session:
            dataset = require_dataset(session, ref)
            result = load_dataset_detail(dataset, session=session)
            permissions = self._members_service.permissions(
                context.active_workspace_id, context.account_id, dataset_id=ref.dataset_id
            )
            result["permission_keys"] = permissions.dataset.permission_keys_by_resource_ids([dataset.id]).get(
                dataset.id, []
            )
            if dataset.permission == DatasetPermissionEnum.PARTIAL_TEAM:
                result["partial_member_list"] = self._members(session, ref)
            return _normalize_provider(result)

    def create_dataset(self, context: RequestContext, values: Mapping[str, Any]) -> DatasetDetailRecord:
        with _translate_permissions(), self._sessions() as session:
            dataset = DatasetService.create_empty_dataset(
                session=session,
                tenant_id=context.active_workspace_id,
                account=load_actor(session, context),
                **dict(values),
            )
            result = self._detail(session, context, dataset)
            result["partial_member_list"] = None
            dataset_id = dataset.id
            session.commit()
        if dify_config.RBAC_ENABLED:
            rbac_service.RBACService.DatasetAccess.replace_whitelist(
                context.active_workspace_id,
                context.account_id,
                dataset_id,
                rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=False),
            )
        return result

    def update_dataset(
        self, context: RequestContext, ref: DatasetRef, values: Mapping[str, Any]
    ) -> DatasetDetailRecord:
        data = dict(values)
        if (
            data.get("indexing_technique") == "high_quality"
            and data.get("embedding_model_provider") is not None
            and data.get("embedding_model") is not None
        ):
            data["is_multimodal"] = DatasetService.check_is_multimodal_model(
                ref.tenant_id, data["embedding_model_provider"], data["embedding_model"]
            )
        with _translate_permissions(), self._sessions() as session:
            dataset = require_dataset(session, ref)
            account = load_actor(session, context)
            if not dify_config.RBAC_ENABLED:
                DatasetPermissionService.check_permission(
                    account, dataset, data.get("permission"), data.get("partial_member_list"), session=session
                )
            binding_fields = ("external_knowledge_id", "external_knowledge_api_id")
            if dataset.provider == "external" and any(key not in data for key in binding_fields):
                binding = get_external_knowledge_info(dataset, session=session)
                if binding is None:
                    raise ValueError("External knowledge binding not found.")
                for key in binding_fields:
                    data.setdefault(key, binding[key])
            # The legacy updater consumes fields from its input; retain the
            # member selection for the permission update in this transaction.
            dataset = DatasetService.update_dataset(ref.dataset_id, dict(data), account, session=session)
            if dataset is None:
                raise DatasetNotFoundError()
            result = self._detail(session, context, dataset)
            if (
                data.get("partial_member_list") is not None
                and data.get("permission") == DatasetPermissionEnum.PARTIAL_TEAM
            ):
                DatasetPermissionService.update_partial_member_list(
                    ref.tenant_id, ref.dataset_id, data["partial_member_list"], session
                )
            elif data.get("permission") in {DatasetPermissionEnum.ONLY_ME, DatasetPermissionEnum.ALL_TEAM}:
                DatasetPermissionService.clear_partial_member_list(ref.dataset_id, session)
            result["partial_member_list"] = self._members(session, ref)
            session.commit()
            return result

    def delete_dataset(self, context: RequestContext, ref: DatasetRef) -> None:
        with _translate_permissions(), self._sessions() as session:
            require_dataset(session, ref)
            if not DatasetService.delete_dataset(ref.dataset_id, load_actor(session, context), session):
                raise DatasetNotFoundError()
            DatasetPermissionService.clear_partial_member_list(ref.dataset_id, session)
            session.commit()

    def is_in_use(self, ref: DatasetRef) -> bool:
        with self._sessions() as session:
            require_dataset(session, ref)
            return DatasetService.dataset_use_check(ref, session)

    def queries(self, ref: DatasetRef, *, page: int, limit: int) -> dict[str, Any]:
        page, limit = clamp_pagination(page, limit, 100)
        with self._sessions() as session:
            require_dataset(session, ref)
            queries, total = DatasetService.get_dataset_queries(
                dataset_id=ref.dataset_id, page=page, per_page=limit, session=session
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
            joins = DatasetService.get_related_apps(ref.dataset_id, session)
            app_ids = [join.app_id for join in joins]
        apps = self._app_queries.related_apps(ref.tenant_id, app_ids)
        return {"data": apps, "total": len(apps)}

    def indexing_status(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            require_dataset(session, ref)
            documents = session.scalars(
                select(Document).where(Document.dataset_id == ref.dataset_id, Document.tenant_id == ref.tenant_id)
            ).all()
            counts = DocumentService.get_document_segment_counts(documents, session=session)
            return {"data": [_status(document, counts.get(document.id, (0, 0))) for document in documents]}

    def error_documents(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            require_dataset(session, ref)
            documents = DocumentService.get_error_documents_by_dataset_ref(ref, session)
            return {"data": [_status(document) for document in documents], "total": len(documents)}

    @staticmethod
    def _members(session: Session, ref: DatasetRef) -> list[str]:
        return list(
            session.scalars(
                select(DatasetPermission.account_id).where(
                    DatasetPermission.dataset_id == ref.dataset_id, DatasetPermission.tenant_id == ref.tenant_id
                )
            ).all()
        )

    def partial_members(self, ref: DatasetRef) -> list[str]:
        with self._sessions() as session:
            require_dataset(session, ref)
            return self._members(session, ref)

    def auto_disable_logs(self, ref: DatasetRef) -> dict[str, Any]:
        with self._sessions() as session:
            return dict(DatasetService.get_dataset_auto_disable_logs(ref, session))

    def set_api_enabled(self, context: RequestContext, ref: DatasetRef, enabled: bool) -> None:
        with self._sessions() as session:
            DatasetService.update_dataset_api_status(
                require_dataset(session, ref), enabled, load_actor(session, context), session
            )
            session.commit()
