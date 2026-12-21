"""Dataset administration policies independent of HTTP and persistence."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from libs.url_utils import normalize_api_base_url
from machinery.context import RequestContext
from services.errors.dataset import DatasetNameDuplicateError
from services.knowledge.dataset_access import (
    DatasetAccess,
    DatasetAccessDeniedError,
    DatasetNotFoundError,
    validate_permission_change,
)
from services.knowledge.datasets.contracts import (
    DatasetConcurrentUpdateError,
    DatasetCreateMutation,
    DatasetCreationRecoveryError,
    DatasetIndexAction,
    DatasetListFilter,
    DatasetNameConflictError,
    DatasetPermissionChangeSnapshot,
    DatasetUpdateMutation,
    DatasetUpdateSnapshot,
    DatasetVisibility,
    PreparedRagPipelineDatasetSettings,
    PreparedRagPipelineDatasetUpdate,
    RagPipelineDatasetSettings,
)
from services.knowledge.datasets.member_access import (
    DatasetMemberAccess,
    DatasetMemberAccessRequiresRBACError,
    DatasetMemberAccessUnavailableError,
    DatasetMemberNotInWorkspaceError,
    DatasetWhitelist,
    plan_whitelist_change,
    read_member_access,
)
from services.knowledge.datasets.retrieval import retrieval_methods
from services.knowledge.entities.datasets import DatasetCleanupRecord, DatasetDetailRecord, DatasetPage
from services.knowledge.entities.model_configuration import EmbeddingModelConfiguration
from services.knowledge.entities.resource_scope import DatasetRef


class DatasetOperations(Protocol):
    """Materialize owned values and complete writes before returning."""

    def visibility(self, context: RequestContext) -> DatasetVisibility: ...
    def list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        accessible_ids: list[str] | None,
        include_own: bool,
    ) -> DatasetPage: ...
    def list_workspace_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        resource_ids: list[str] | None,
    ) -> DatasetPage:
        """List workspace datasets bounded only by tenant and ``resource_ids``; no account ACL."""
        ...

    def embedding_models(self, workspace_id: str) -> set[str]: ...
    def get_dataset(self, context: RequestContext, ref: DatasetRef) -> DatasetDetailRecord: ...
    def initialize_creator_access(self, context: RequestContext, dataset_id: str) -> None: ...
    def is_in_use(self, ref: DatasetRef) -> bool: ...
    def queries(self, ref: DatasetRef, *, page: int, limit: int) -> dict[str, Any]: ...
    def related_apps(self, ref: DatasetRef) -> dict[str, Any]: ...
    def indexing_status(self, ref: DatasetRef) -> dict[str, Any]: ...
    def error_documents(self, ref: DatasetRef) -> dict[str, Any]: ...
    def partial_members(self, ref: DatasetRef) -> list[str]: ...
    def auto_disable_logs(self, ref: DatasetRef) -> dict[str, Any]: ...


class DatasetMutationStore(Protocol):
    def create_dataset(self, mutation: DatasetCreateMutation) -> str: ...
    def get_update_snapshot(self, ref: DatasetRef, /) -> DatasetUpdateSnapshot | None: ...
    def get_permission_change_snapshot(
        self, ref: DatasetRef, /, *, actor_id: str
    ) -> DatasetPermissionChangeSnapshot | None: ...
    def update_dataset(self, mutation: DatasetUpdateMutation) -> bool: ...
    def external_api_exists(self, tenant_id: str, api_id: str) -> bool: ...
    def set_api_enabled(self, ref: DatasetRef, /, *, actor_id: str, enabled: bool) -> bool: ...
    def delete_with_relations(self, ref: DatasetRef, /) -> DatasetCleanupRecord | None: ...


class DatasetMemberAccessGateway(Protocol):
    """RBAC whitelist reads and writes; each write is idempotent and done when the call returns."""

    def whitelists(self, context: RequestContext, dataset_ids: list[str]) -> Mapping[str, DatasetWhitelist]: ...
    def include_workspace_members(self, context: RequestContext, dataset_id: str, *, enabled: bool) -> None: ...
    def add_member(self, context: RequestContext, dataset_id: str, account_id: str) -> None: ...
    def remove_member(self, context: RequestContext, dataset_id: str, account_id: str) -> None: ...
    def non_members(self, context: RequestContext, account_ids: Sequence[str]) -> tuple[str, ...]: ...


class DatasetModelConfigurationGateway(Protocol):
    def resolve_default_embedding_model(self, *, tenant_id: str) -> EmbeddingModelConfiguration: ...
    def resolve_embedding_model(self, *, tenant_id: str, provider: str, model: str) -> EmbeddingModelConfiguration: ...
    def validate_reranking_model(self, *, tenant_id: str, provider: str, model: str) -> None: ...


def prepare_rag_pipeline_dataset_update(
    *,
    tenant_id: str,
    dataset_id: str,
    actor_id: str,
    snapshot: DatasetUpdateSnapshot,
    settings: RagPipelineDatasetSettings,
    has_published: bool,
    models: DatasetModelConfigurationGateway,
) -> PreparedRagPipelineDatasetUpdate:
    """Resolve and validate one caller-owned dataset snapshot without opening persistence."""

    if has_published and snapshot.chunk_structure and snapshot.chunk_structure != settings.chunk_structure:
        raise ValueError("Chunk structure is not allowed to be updated.")
    if has_published and snapshot.indexing_technique == "high_quality" and settings.indexing_technique == "economy":
        raise ValueError("Knowledge base indexing technique is not allowed to be updated to economy.")

    resolved: EmbeddingModelConfiguration | None = None
    action: DatasetIndexAction | None = None
    if settings.indexing_technique == "high_quality":
        provider = _non_empty_string(settings.embedding_model_provider)
        model = _non_empty_string(settings.embedding_model)
        if not provider or not model:
            raise ValueError("Embedding model provider and model are required for high quality indexing")
        resolved = models.resolve_embedding_model(tenant_id=tenant_id, provider=provider, model=model)
        if (
            snapshot.indexing_technique != "high_quality"
            or resolved.provider != snapshot.embedding_model_provider
            or resolved.model != snapshot.embedding_model
        ):
            action = (
                DatasetIndexAction.ADD if snapshot.indexing_technique != "high_quality" else DatasetIndexAction.UPDATE
            )
    elif settings.indexing_technique != "economy":
        raise ValueError("Invalid index method")
    elif snapshot.indexing_technique == "high_quality":
        action = DatasetIndexAction.REMOVE

    reranking = _reranking_configuration(settings.retrieval_model)
    if reranking is not None:
        models.validate_reranking_model(tenant_id=tenant_id, provider=reranking[0], model=reranking[1])
    prepared = PreparedRagPipelineDatasetSettings(
        settings=settings,
        resolved_embedding_model_provider=resolved.provider if resolved else None,
        resolved_embedding_model=resolved.model if resolved else None,
        is_multimodal=resolved.supports_vision if resolved else False,
        index_action=action,
    )
    return PreparedRagPipelineDatasetUpdate(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        actor_id=actor_id,
        expected=snapshot,
        prepared=prepared,
    )


def _mapping(value: object) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        return dict(value)
    raise ValueError("Expected an object value")


def _non_empty_string(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _reranking_configuration(retrieval_model: Mapping[str, Any] | None) -> tuple[str, str] | None:
    if not retrieval_model:
        return None
    reranking = _mapping(retrieval_model.get("reranking_model"))
    if not reranking:
        return None
    provider = _non_empty_string(reranking.get("reranking_provider_name"))
    model = _non_empty_string(reranking.get("reranking_model_name"))
    return (provider, model) if provider and model else None


def _partial_member_ids(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError("partial_member_list must be a list")
    result: list[str] = []
    for item in value:
        member_id: object
        if isinstance(item, str):
            member_id = item
        elif isinstance(item, Mapping):
            member_id = item.get("user_id")
        else:
            raise ValueError("partial_member_list items must contain user_id")
        normalized = _non_empty_string(member_id)
        if normalized is None:
            raise ValueError("partial_member_list items must contain user_id")
        if normalized not in result:
            result.append(normalized)
    return tuple(result)


def _owner_ids(record: DatasetDetailRecord) -> frozenset[str]:
    return frozenset(owner_id for owner_id in (record["created_by"], record["maintainer"]) if owner_id)


class DatasetApplicationService:
    def __init__(
        self,
        *,
        dataset_access: DatasetAccess,
        operations: DatasetOperations,
        mutations: DatasetMutationStore,
        models: DatasetModelConfigurationGateway,
        cleanup_dataset: Callable[[DatasetCleanupRecord], None],
        member_access: DatasetMemberAccessGateway,
        rbac_enabled: bool,
        service_api_url: str,
        vector_store: str | None,
        tidb_fulltext: bool,
    ) -> None:
        self._dataset_access = dataset_access
        self._operations = operations
        self._mutations = mutations
        self._models = models
        self._cleanup_dataset = cleanup_dataset
        self._member_access = member_access
        self._rbac_enabled = rbac_enabled
        self._service_api_url = service_api_url
        self._vector_store = vector_store
        self._tidb_fulltext = tidb_fulltext

    def _dataset(self, context: RequestContext, dataset_id: str) -> DatasetRef:
        dataset = self._dataset_access.require_accessible(context, dataset_id)
        return DatasetRef(dataset.workspace_id, dataset.id)

    def require_accessible(self, context: RequestContext, dataset_id: str) -> DatasetRef:
        """Resolve an authorized dataset reference for non-HTTP application callers."""

        return self._dataset(context, dataset_id)

    @staticmethod
    def _embedding_available(item: DatasetDetailRecord, models: set[str], *, listing: bool) -> None:
        high_quality = item["indexing_technique"] == "high_quality"
        item["embedding_available"] = (
            not high_quality
            or (listing and not item["embedding_model_provider"])
            or f"{item['embedding_model']}:{item['embedding_model_provider']}" in models
        )

    def _list_datasets(
        self,
        context: RequestContext,
        query: DatasetListFilter,
        *,
        accessible_ids: list[str] | None,
        include_own: bool,
        account_visibility: bool,
    ) -> DatasetPage:
        """Read the resolved scope; absent IDs admit all datasets in the workspace.

        ``account_visibility=False`` is the workspace-scope listing: the context
        account's dataset ACL is not applied and only the tenant boundary and
        the resource grant, when present, bound the result.
        """
        if context.resource_dataset_ids is not None:
            resource_ids = context.resource_dataset_ids
            accessible_ids = sorted(
                resource_ids if accessible_ids is None else resource_ids.intersection(accessible_ids)
            )
            include_own = False
        result = (
            self._operations.list_datasets(context, query, accessible_ids, include_own)
            if account_visibility
            else self._operations.list_workspace_datasets(context, query, accessible_ids)
        )
        if query.for_selection:
            return result
        models = self._operations.embedding_models(context.active_workspace_id)
        for item in result["data"]:
            self._embedding_available(item, models, listing=True)
        return result

    def list_accessible_datasets(self, context: RequestContext, query: DatasetListFilter) -> DatasetPage:
        """List datasets visible to the account actor after resolving its RBAC scope."""
        visibility = self._operations.visibility(context)
        accessible_ids, include_own = visibility.list_scope(rbac_enabled=self._rbac_enabled)
        result = self._list_datasets(
            context,
            query,
            accessible_ids=accessible_ids,
            include_own=include_own,
            account_visibility=True,
        )
        for item in result["data"]:
            item["permission_keys"] = list(visibility.overrides.get(item["id"], visibility.default_permissions))
        return result

    def list_workspace_datasets(self, context: RequestContext, query: DatasetListFilter) -> DatasetPage:
        """List workspace datasets for a caller already admitted to the workspace scope.

        Dataset Service API callers skip account ACLs while retaining the tenant
        boundary; a resource-scoped grant further restricts the result to its
        dataset IDs.
        """
        return self._list_datasets(context, query, accessible_ids=None, include_own=False, account_visibility=False)

    def get_dataset(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
    ) -> DatasetDetailRecord:
        result = self._operations.get_dataset(context, self._dataset(context, dataset_id))
        self._embedding_available(result, self._operations.embedding_models(context.active_workspace_id), listing=False)
        if result["indexing_technique"] == "economy" and result.get("retrieval_model_dict"):
            result["retrieval_model_dict"] = {
                **result["retrieval_model_dict"],
                "search_method": "keyword_search",
            }
        return result

    def replace_member_access(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        access: DatasetMemberAccess,
    ) -> DatasetMemberAccess:
        """Make RBAC grant ``access`` on one dataset, with the writes the console's access page sends.

        Preconditions: RBAC is on and the caller passed the endpoint's access-config check.
        Postconditions: the returned value is the whitelist read back after the writes; the
        dataset's creator, maintainer and locked accounts stay listed.
        Accounts the change would add must be workspace members; this is checked before any write.
        The writes are separate RBAC calls with no shared transaction. A failure midway
        leaves part of the change applied; repeating the request converges.
        """
        self._require_rbac()
        owner_ids = _owner_ids(self._operations.get_dataset(context, self._dataset(context, dataset_id)))
        current = self._whitelists(context, [dataset_id])[dataset_id]
        change = plan_whitelist_change(current, access, owner_ids=owner_ids)
        outsiders = self._member_access.non_members(context, change.add_ids)
        if outsiders:
            raise DatasetMemberNotInWorkspaceError(f"Accounts {list(outsiders)} are not members of this workspace.")
        self._member_access.include_workspace_members(context, dataset_id, enabled=change.includes_workspace_members)
        for account_id in change.remove_ids:
            self._member_access.remove_member(context, dataset_id, account_id)
        for account_id in change.add_ids:
            self._member_access.add_member(context, dataset_id, account_id)
        return read_member_access(self._whitelists(context, [dataset_id])[dataset_id], owner_ids=owner_ids)

    def attach_member_access(self, context: RequestContext, records: Sequence[DatasetDetailRecord]) -> None:
        """Overwrite each record's ``permission`` and ``partial_member_list`` with what RBAC grants.

        The dataset row's ``permission`` is not enforced under RBAC, so it can disagree with
        the whitelist. With RBAC off the records already hold the enforced value and are
        left alone.
        """
        if not self._rbac_enabled:
            return
        if not records:
            return
        whitelists = self._whitelists(context, [record["id"] for record in records])
        for record in records:
            access = read_member_access(whitelists[record["id"]], owner_ids=_owner_ids(record))
            record["permission"] = access.permission.value
            record["partial_member_list"] = list(access.member_ids) or None

    def _require_rbac(self) -> None:
        if not self._rbac_enabled:
            raise DatasetMemberAccessRequiresRBACError()

    def _whitelists(self, context: RequestContext, dataset_ids: list[str]) -> Mapping[str, DatasetWhitelist]:
        found = self._member_access.whitelists(context, dataset_ids)
        missing = [dataset_id for dataset_id in dataset_ids if dataset_id not in found]
        if missing:
            raise DatasetMemberAccessUnavailableError(f"RBAC returned no whitelist for datasets {missing}")
        return found

    def create_dataset(
        self,
        context: RequestContext,
        *,
        values: Mapping[str, Any],
    ) -> DatasetDetailRecord:
        """Create a dataset using the workspace's RBAC visibility defaults."""
        permission = "all_team_members" if self._rbac_enabled else values.get("permission") or "only_me"
        return self._create_dataset(context, values=values, permission=permission)

    def create_dataset_with_requested_permission(
        self,
        context: RequestContext,
        *,
        values: Mapping[str, Any],
    ) -> DatasetDetailRecord:
        """Create a dataset with its requested permission, defaulting to actor-only access."""
        return self._create_dataset(
            context,
            values=values,
            permission=values.get("permission") or "only_me",
        )

    def _create_dataset(
        self,
        context: RequestContext,
        *,
        values: Mapping[str, Any],
        permission: str,
    ) -> DatasetDetailRecord:
        if context.resource_dataset_ids is not None:
            raise DatasetAccessDeniedError()
        settings = dict(values)
        settings["permission"] = permission
        indexing_technique = settings.get("indexing_technique")
        embedding: EmbeddingModelConfiguration | None = None
        if indexing_technique == "high_quality":
            provider = _non_empty_string(settings.get("embedding_model_provider"))
            model = _non_empty_string(settings.get("embedding_model"))
            embedding = (
                self._models.resolve_embedding_model(
                    tenant_id=context.active_workspace_id,
                    provider=provider,
                    model=model,
                )
                if provider and model
                else self._models.resolve_default_embedding_model(tenant_id=context.active_workspace_id)
            )
        retrieval_model = _mapping(settings.get("retrieval_model"))
        reranking = _reranking_configuration(retrieval_model)
        if reranking is not None:
            self._models.validate_reranking_model(
                tenant_id=context.active_workspace_id,
                provider=reranking[0],
                model=reranking[1],
            )
        provider = str(settings.get("provider") or "vendor")
        external_api_id = _non_empty_string(settings.get("external_knowledge_api_id"))
        external_knowledge_id = _non_empty_string(settings.get("external_knowledge_id"))
        if provider == "external":
            if not external_api_id:
                raise ValueError("external_knowledge_api_id is required")
            if not external_knowledge_id:
                raise ValueError("external_knowledge_id is required")
            if not self._mutations.external_api_exists(context.active_workspace_id, external_api_id):
                raise ValueError("External API template not found.")
        try:
            dataset_id = self._mutations.create_dataset(
                DatasetCreateMutation(
                    tenant_id=context.active_workspace_id,
                    actor_id=context.account_id,
                    name=str(settings["name"]),
                    description=settings.get("description"),
                    indexing_technique=str(indexing_technique) if indexing_technique else None,
                    permission=permission,
                    provider=provider,
                    external_knowledge_api_id=external_api_id,
                    external_knowledge_id=external_knowledge_id,
                    embedding_model_provider=embedding.provider if embedding else None,
                    embedding_model=embedding.model if embedding else None,
                    retrieval_model=retrieval_model,
                    summary_index_setting=_mapping(settings.get("summary_index_setting")),
                    is_multimodal=embedding.supports_vision if embedding else False,
                )
            )
        except DatasetNameConflictError as error:
            raise DatasetNameDuplicateError(str(error)) from error
        return self.finish_created_dataset(context, dataset_id)

    def finish_created_dataset(self, context: RequestContext, dataset_id: str) -> DatasetDetailRecord:
        """Initialize access for a newly committed creation, removing the dataset if setup fails."""
        ref = DatasetRef(context.active_workspace_id, dataset_id)
        try:
            self._operations.initialize_creator_access(context, dataset_id)
            result = self._operations.get_dataset(context, ref)
            return result
        except Exception:
            try:
                cleanup = self._mutations.delete_with_relations(ref)
                if cleanup is None:
                    raise DatasetNotFoundError()
                self._cleanup_dataset(cleanup)
            except Exception as recovery_error:
                raise DatasetCreationRecoveryError(dataset_id) from recovery_error
            raise

    def initialize_creator_access(self, context: RequestContext, *, dataset_id: str) -> None:
        """Initialize creator RBAC after an outer import transaction commits."""

        if context.resource_dataset_ids is not None:
            raise DatasetAccessDeniedError()
        self._operations.initialize_creator_access(context, dataset_id)

    def update_dataset(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        values: Mapping[str, Any],
    ) -> DatasetDetailRecord:
        ref = self._dataset(context, dataset_id)
        for _attempt in range(2):
            snapshot = self._mutations.get_update_snapshot(ref)
            if snapshot is None:
                raise DatasetNotFoundError()
            # Null patch values preserve existing settings; only description is
            # explicitly clearable. Model transitions add their own nulls below.
            data = {key: value for key, value in values.items() if value is not None or key == "description"}
            permission_snapshot = self._mutations.get_permission_change_snapshot(
                ref,
                actor_id=context.account_id,
            )
            if permission_snapshot is None:
                raise DatasetNotFoundError()
            if not self._rbac_enabled:
                requested_members = _partial_member_ids(data.get("partial_member_list"))
                validate_permission_change(
                    actor_role=permission_snapshot.actor_role,
                    current_permission=permission_snapshot.current_permission,
                    current_member_ids=permission_snapshot.current_member_ids,
                    requested_permission=data.get("permission"),
                    requested_member_ids=requested_members,
                )

            index_action: DatasetIndexAction | None = None
            if snapshot.provider == "external":
                if "external_knowledge_api_id" in data:
                    api_id = _non_empty_string(data["external_knowledge_api_id"])
                    if not api_id:
                        raise ValueError("External knowledge api id is required.")
                    if not self._mutations.external_api_exists(ref.tenant_id, api_id):
                        raise ValueError("External API template not found.")
                if "external_knowledge_id" in data and not _non_empty_string(data["external_knowledge_id"]):
                    raise ValueError("External knowledge id is required.")
                retrieval = _mapping(data.get("external_retrieval_model"))
                if retrieval is not None:
                    data["external_retrieval_model"] = retrieval
            else:
                for key in ("external_knowledge_api_id", "external_knowledge_id", "external_retrieval_model"):
                    data.pop(key, None)
                new_technique = str(data.get("indexing_technique") or snapshot.indexing_technique or "")
                provider = _non_empty_string(data.get("embedding_model_provider"))
                model = _non_empty_string(data.get("embedding_model"))
                if new_technique == "high_quality":
                    if snapshot.indexing_technique != "high_quality" and not (provider and model):
                        raise ValueError("Embedding model provider and model are required for high quality indexing")
                    if provider and model:
                        embedding = self._models.resolve_embedding_model(
                            tenant_id=ref.tenant_id,
                            provider=provider,
                            model=model,
                        )
                        changed = (
                            snapshot.indexing_technique != "high_quality"
                            or embedding.provider != snapshot.embedding_model_provider
                            or embedding.model != snapshot.embedding_model
                        )
                        data["embedding_model_provider"] = embedding.provider
                        data["embedding_model"] = embedding.model
                        data["is_multimodal"] = embedding.supports_vision
                        if changed:
                            index_action = (
                                DatasetIndexAction.ADD
                                if snapshot.indexing_technique != "high_quality"
                                else DatasetIndexAction.UPDATE
                            )
                    else:
                        data.pop("embedding_model_provider", None)
                        data.pop("embedding_model", None)
                elif new_technique == "economy":
                    data.pop("embedding_model_provider", None)
                    data.pop("embedding_model", None)
                    if snapshot.indexing_technique == "high_quality":
                        data.update(
                            embedding_model_provider=None,
                            embedding_model=None,
                            collection_binding_id=None,
                            is_multimodal=False,
                        )
                        index_action = DatasetIndexAction.REMOVE
                retrieval_model = _mapping(data.get("retrieval_model"))
                if retrieval_model is not None:
                    data["retrieval_model"] = retrieval_model
                    reranking = _reranking_configuration(retrieval_model)
                    if reranking is not None:
                        self._models.validate_reranking_model(
                            tenant_id=ref.tenant_id,
                            provider=reranking[0],
                            model=reranking[1],
                        )
            for key in ("retrieval_model", "summary_index_setting", "icon_info"):
                if key in data and data[key] is not None:
                    data[key] = _mapping(data[key])
            data.pop("partial_member_list", None)
            requested_permission = data.get("permission")
            partial_member_ids = _partial_member_ids(values.get("partial_member_list"))
            try:
                updated = self._mutations.update_dataset(
                    DatasetUpdateMutation(
                        ref_tenant_id=ref.tenant_id,
                        ref_dataset_id=ref.dataset_id,
                        actor_id=context.account_id,
                        expected=snapshot,
                        permission_expected=permission_snapshot,
                        values=data,
                        index_action=index_action,
                        partial_member_ids=(
                            partial_member_ids
                            if requested_permission == "partial_members" or snapshot.permission == "partial_members"
                            else None
                        ),
                        clear_partial_members=requested_permission in {"only_me", "all_team_members"},
                    )
                )
            except DatasetNameConflictError as error:
                raise DatasetNameDuplicateError(str(error)) from error
            if not updated:
                continue
            return self._operations.get_dataset(context, ref)
        raise DatasetConcurrentUpdateError("Dataset changed while model settings were being validated")

    def delete_dataset(self, context: RequestContext, *, dataset_id: str) -> None:
        cleanup = self._mutations.delete_with_relations(self._dataset(context, dataset_id))
        if cleanup is None:
            raise DatasetNotFoundError()
        self._cleanup_dataset(cleanup)

    def is_in_use(self, context: RequestContext, *, dataset_id: str) -> bool:
        return self._operations.is_in_use(self._dataset(context, dataset_id))

    def queries(self, context: RequestContext, *, dataset_id: str, page: int, limit: int) -> dict[str, Any]:
        return self._operations.queries(self._dataset(context, dataset_id), page=page, limit=limit)

    def related_apps(self, context: RequestContext, *, dataset_id: str) -> dict[str, Any]:
        return self._operations.related_apps(self._dataset(context, dataset_id))

    def indexing_status(self, context: RequestContext, *, dataset_id: str) -> dict[str, Any]:
        return self._operations.indexing_status(self._dataset(context, dataset_id))

    def error_documents(self, context: RequestContext, *, dataset_id: str) -> dict[str, Any]:
        return self._operations.error_documents(self._dataset(context, dataset_id))

    def partial_members(self, context: RequestContext, *, dataset_id: str) -> list[str]:
        return self._operations.partial_members(self._dataset(context, dataset_id))

    def auto_disable_logs(self, context: RequestContext, *, dataset_id: str) -> dict[str, Any]:
        return self._operations.auto_disable_logs(self._dataset(context, dataset_id))

    def set_api_enabled(self, context: RequestContext, *, dataset_id: str, status: str) -> None:
        if not self._mutations.set_api_enabled(
            self._dataset(context, dataset_id),
            actor_id=context.account_id,
            enabled=status == "enable",
        ):
            raise DatasetNotFoundError()

    def api_base_url(self, context: RequestContext, *, request_base_url: str) -> str:
        return normalize_api_base_url(self._service_api_url or request_base_url)

    def retrieval_settings(
        self, context: RequestContext, *, vector_type: str | None = None, is_mock: bool = False
    ) -> dict[str, list[str]]:
        return retrieval_methods(
            vector_type if is_mock else self._vector_store, is_mock=is_mock, tidb_fulltext=self._tidb_fulltext
        )
