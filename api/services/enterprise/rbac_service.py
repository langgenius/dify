from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, override

from configs import dify_config
from core.db.session_factory import session_factory
from core.rbac.entities import RBACPermission
from services.enterprise.base import EnterpriseRequest
from services.rbac.contracts import (
    AccessMatrixItem,
    AccessPolicy,
    AccessPolicyBindingState,
    AccessPolicyCreate,
    AccessPolicyMemberBinding,
    AccessPolicyUpdate,
    AgentAccessMatrix,
    AgentMigrationReport,
    AppAccessMatrix,
    AppendAgentWhitelistMembersBatchItem,
    AppendAppWhitelistMembersBatchItem,
    AppendDatasetWhitelistMembersBatchItem,
    ConfiguredAgentIDs,
    DatasetAccessMatrix,
    DeleteMemberBindings,
    ListOption,
    MemberBindingsResponse,
    MemberRolesResponse,
    MembersInRole,
    MyPermissionsResponse,
    Paginated,
    Pagination,
    PermissionCatalogResponse,
    RBACResourceType,
    RBACRole,
    RBACRoleAccount,
    ReplaceBindings,
    ReplaceMemberBindings,
    ReplaceUserAccessPolicies,
    ReplaceUserAccessPoliciesResponse,
    ResourceUserAccessPoliciesResponse,
    ResourceWhitelist,
    ResourceWhitelistConfig,
    ResourceWhitelistConfigResource,
    ResourceWhitelistConfigsResponse,
    ResourceWhitelistResources,
    RoleBindingsResponse,
    RoleMutation,
    WorkspaceAccessMatrix,
    _RBACModel,
    _ResourceAccessRoute,
    _ResourceWhitelistConfigSnapshot,
)

logger = logging.getLogger(__name__)


_INNER_PREFIX = "/rbac"


def _derived_pagination(options: ListOption, row_count: int) -> Pagination:
    """Guess the pagination of a page Enterprise returned without one.

    `total_count` is a lower bound: the pages before this one count as full. Exactly
    a full page of a sized request keeps the next page reachable. A shorter page, or
    more rows than requested (Enterprise did not page), is the last page. An empty
    page after the first leaves the earlier pages as the whole list.
    """
    current_page = options.page_number or 1
    requested = options.results_per_page
    if row_count == 0:
        earlier_pages = current_page - 1 if requested else 0
        return Pagination(
            total_count=earlier_pages * (requested or 0),
            per_page=requested or 0,
            current_page=current_page,
            total_pages=earlier_pages,
        )
    if requested is None or row_count > requested:
        return Pagination(
            total_count=row_count, per_page=row_count, current_page=current_page, total_pages=current_page
        )
    earlier_rows = (current_page - 1) * requested
    return Pagination(
        total_count=earlier_rows + row_count,
        per_page=requested,
        current_page=current_page,
        total_pages=current_page + 1 if row_count == requested else current_page,
    )


def _pagination_or_derived(data: Mapping[str, Any], options: ListOption, rows_key: str) -> Pagination:
    """Return the pagination Enterprise sent, or one derived from the rows under `rows_key`."""
    if pagination := data.get("pagination"):
        return Pagination.model_validate(pagination)
    rows = data.get(rows_key) or []
    if rows:
        logger.warning("Enterprise RBAC list response has %d rows but no pagination", len(rows))
    return _derived_pagination(options, len(rows))


def _inner_call(
    method: str,
    endpoint: str,
    *,
    tenant_id: str,
    account_id: str | None = None,
    json: Any | None = None,
    params: dict[str, Any] | None = None,
    language: str | None = None,
) -> Any:
    """Send an Enterprise request with localization supplied by the caller."""
    if language and (not params or "language" not in params):
        params = dict(params or {})
        params["language"] = language
    return EnterpriseRequest.send_inner_rbac_request(
        method,
        endpoint,
        tenant_id=tenant_id,
        account_id=account_id,
        json=json,
        params=params,
        timeout=dify_config.ENTERPRISE_RBAC_REQUEST_TIMEOUT,
    )


def _commit_knowledge_fs_rbac_invalidation(
    *,
    tenant_id: str,
    actor_account_id: str | None,
    member_account_id: str | None = None,
) -> None:
    """Commit one local invalidation after its remote RBAC mutation succeeded."""
    from services.knowledge_fs.membership_changes import (
        KnowledgeFSWorkspaceMembershipChange,
        apply_workspace_membership_change,
        apply_workspace_rbac_role_change,
    )

    with session_factory.create_session() as session:
        try:
            if member_account_id is None:
                apply_workspace_rbac_role_change(session=session, tenant_id=tenant_id)
            else:
                apply_workspace_membership_change(
                    session=session,
                    tenant_id=tenant_id,
                    actor_account_id=actor_account_id or "",
                    account_ids=(member_account_id,),
                    change=KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED,
                )
            session.commit()
        except Exception:
            session.rollback()
            logger.exception(
                "KnowledgeFS RBAC invalidation failed after remote mutation tenant_id=%s actor_account_id=%s",
                tenant_id,
                actor_account_id,
            )
            raise


def _resource_id_params(resource_type: RBACResourceType | str, resource_id: str) -> dict[str, str]:
    resolved = resource_type if isinstance(resource_type, RBACResourceType) else RBACResourceType(resource_type)
    return {"resource_type": resolved.value, resolved.route.id_param: resource_id.strip()}


def sync_creator_access_policy_member_bindings(
    tenant_id: str,
    account_id: str,
    resource_type: RBACResourceType | str,
    resource_id: str,
) -> None:
    """Create the creator bindings required for immediate resource access.

    Callers that cannot return a usable resource without creator access should
    use this strict variant and compensate their resource write on failure.
    """
    if not dify_config.RBAC_ENABLED:
        return
    bindings = RBACService.AccessPolicies.sync_creator_access_policy_member_bindings(
        tenant_id,
        account_id,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    if resource_type in (RBACResourceType.APP, RBACResourceType.DATASET, RBACResourceType.AGENT):
        policy_ids = sorted(
            {
                binding.access_policy_id
                for binding in bindings
                if binding.tenant_id == tenant_id
                and binding.resource_type == resource_type
                and binding.resource_id == resource_id
                and binding.account_id == account_id
                and binding.access_policy_id
            }
        )
        if not policy_ids:
            raise ValueError("Creator sync returned no matching resource policy binding")
        # Policy bindings alone do not satisfy the resource whitelist gate.
        # Append the returned creator policies without replacing other members or policies.
        if resource_type == RBACResourceType.APP:
            RBACService.AppAccess.append_whitelist_members_batch(
                tenant_id,
                account_id,
                [
                    AppendAppWhitelistMembersBatchItem(
                        app_id=resource_id, account_ids=[account_id], policy_id=policy_id
                    )
                    for policy_id in policy_ids
                ],
            )
        elif resource_type == RBACResourceType.DATASET:
            RBACService.DatasetAccess.append_whitelist_members_batch(
                tenant_id,
                account_id,
                [
                    AppendDatasetWhitelistMembersBatchItem(
                        dataset_id=resource_id, account_ids=[account_id], policy_id=policy_id
                    )
                    for policy_id in policy_ids
                ],
            )
        else:
            RBACService.AgentAccess.append_whitelist_members_batch(
                tenant_id,
                account_id,
                [
                    AppendAgentWhitelistMembersBatchItem(
                        agent_id=resource_id, account_ids=[account_id], policy_id=policy_id
                    )
                    for policy_id in policy_ids
                ],
            )


def try_sync_creator_access_policy_member_bindings(
    tenant_id: str,
    account_id: str,
    resource_type: RBACResourceType | str,
    resource_id: str,
) -> None:
    """Best-effort creator bindings for legacy callers that cannot compensate."""
    try:
        sync_creator_access_policy_member_bindings(tenant_id, account_id, resource_type, resource_id)
    except Exception:
        logger.warning(
            "Failed to sync creator access policy member binding for "
            "tenant_id=%s resource_type=%s resource_id=%s account_id=%s",
            tenant_id,
            resource_type.value if isinstance(resource_type, RBACResourceType) else resource_type,
            resource_id,
            account_id,
            exc_info=True,
        )


class _ResourceAccessClient[MatrixT: _RBACModel]:
    def __init__(
        self,
        route: _ResourceAccessRoute,
        matrix_model: type[MatrixT],
        *,
        replace_user_policies_exclude_unset: bool = False,
    ) -> None:
        self._route = route
        self._matrix_model = matrix_model
        self._replace_user_policies_exclude_unset = replace_user_policies_exclude_unset

    def _path(self, suffix: str) -> str:
        return f"{_INNER_PREFIX}/{self._route.segment}/{suffix}"

    def _params(self, resource_id: str, policy_id: str | None = None) -> dict[str, object]:
        params: dict[str, object] = {self._route.id_param: resource_id}
        if policy_id is not None:
            params["policy_id"] = policy_id
        return params

    def whitelist_resources(
        self, tenant_id: str, account_id: str | None, *, language: str | None = None
    ) -> ResourceWhitelistResources:
        data = _inner_call(
            "GET", self._path("whitelist/resources"), tenant_id=tenant_id, account_id=account_id, language=language
        )
        return ResourceWhitelistResources.model_validate(data or {})

    def user_access_policies(
        self,
        tenant_id: str,
        account_id: str | None,
        resource_id: str,
        *,
        options: ListOption | None = None,
        language: str | None = None,
    ) -> ResourceUserAccessPoliciesResponse:
        options = options or ListOption()
        params = options.to_params({self._route.id_param: resource_id})
        data = _inner_call(
            "GET",
            self._path("user-access-policies"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=params,
            language=language,
        )
        data = data or {}
        return ResourceUserAccessPoliciesResponse.model_validate(
            {**data, "pagination": _pagination_or_derived(data, options, "data")}
        )

    def replace_user_access_policies(
        self,
        tenant_id: str,
        account_id: str | None,
        resource_id: str,
        target_account_id: str | None,
        payload: ReplaceUserAccessPolicies,
        *,
        language: str | None = None,
    ) -> ReplaceUserAccessPoliciesResponse:
        params = self._params(resource_id)
        params["account_id"] = target_account_id
        data = _inner_call(
            "PUT",
            self._path("user-access-policies"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=params,
            json=payload.model_dump(mode="json", exclude_unset=self._replace_user_policies_exclude_unset),
            language=language,
        )
        return ReplaceUserAccessPoliciesResponse.model_validate(data or {})

    def whitelist(
        self, tenant_id: str, account_id: str | None, resource_id: str, *, language: str | None = None
    ) -> ResourceWhitelist:
        data = _inner_call(
            "GET",
            self._path("whitelist"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id),
            language=language,
        )
        return ResourceWhitelist.model_validate(data or {})

    def whitelist_config(
        self, tenant_id: str, account_id: str | None, resource_id: str, *, language: str | None = None
    ) -> ResourceWhitelistConfig:
        data = _inner_call(
            "GET",
            self._path("whitelist"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id),
            language=language,
        )
        return ResourceWhitelistConfig.model_validate(data or {})

    def legacy_whitelist_config(
        self, tenant_id: str, account_id: str | None, resource_id: str, *, language: str | None = None
    ) -> _ResourceWhitelistConfigSnapshot:
        data = _inner_call(
            "GET",
            self._path("whitelist"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id),
            language=language,
        )
        return _ResourceWhitelistConfigSnapshot.model_validate(data or {})

    def replace_whitelist(
        self,
        tenant_id: str,
        account_id: str | None,
        resource_id: str,
        payload: ReplaceMemberBindings,
        *,
        language: str | None = None,
    ) -> ResourceWhitelist:
        data = _inner_call(
            "PUT",
            self._path("whitelist"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id),
            json=payload.model_dump(mode="json"),
            language=language,
        )
        return ResourceWhitelist.model_validate(data or {})

    def append_whitelist_members_batch(
        self, tenant_id: str, account_id: str | None, data: Sequence[_RBACModel], *, language: str | None = None
    ) -> None:
        _inner_call(
            "POST",
            self._path("whitelist/members/batch"),
            tenant_id=tenant_id,
            account_id=account_id,
            json={"data": [item.model_dump(mode="json") for item in data]},
            language=language,
        )

    def matrix(
        self, tenant_id: str, account_id: str | None, resource_id: str, *, language: str | None = None
    ) -> MatrixT:
        data = _inner_call(
            "GET",
            self._path("access-policy"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id),
            language=language,
        )
        return self._matrix_model.model_validate(data or {})

    def list_role_bindings(
        self, tenant_id: str, account_id: str | None, resource_id: str, policy_id: str, *, language: str | None = None
    ) -> RoleBindingsResponse:
        data = _inner_call(
            "GET",
            self._path("access-policy/role-bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id, policy_id),
            language=language,
        )
        return RoleBindingsResponse.model_validate(data or {})

    def list_member_bindings(
        self, tenant_id: str, account_id: str | None, resource_id: str, policy_id: str, *, language: str | None = None
    ) -> MemberBindingsResponse:
        data = _inner_call(
            "GET",
            self._path("access-policy/member-bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id, policy_id),
            language=language,
        )
        return MemberBindingsResponse.model_validate(data or {})

    def delete_member_bindings(
        self,
        tenant_id: str,
        account_id: str | None,
        resource_id: str,
        policy_id: str,
        payload: DeleteMemberBindings,
        *,
        language: str | None = None,
    ) -> None:
        _inner_call(
            "DELETE",
            self._path("access-policy/member-bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=self._params(resource_id, policy_id),
            json=payload.model_dump(mode="json"),
            language=language,
        )


class _WorkspaceAccessClient:
    def __init__(self, route: _ResourceAccessRoute) -> None:
        self._route = route

    def _path(self, suffix: str) -> str:
        return f"{_INNER_PREFIX}/workspace/{self._route.segment}/{suffix}"

    def matrix(
        self,
        tenant_id: str,
        account_id: str | None = None,
        *,
        options: ListOption | None = None,
        language: str | None = None,
    ) -> WorkspaceAccessMatrix:
        options = options or ListOption()
        data = _inner_call(
            "GET",
            self._path("access-policy"),
            tenant_id=tenant_id,
            account_id=account_id,
            params=options.to_params() or None,
            language=language,
        )
        data = data or {}
        return WorkspaceAccessMatrix.model_validate(
            {**data, "pagination": _pagination_or_derived(data, options, "items")}
        )

    def list_role_bindings(
        self, tenant_id: str, account_id: str | None, policy_id: str, *, language: str | None = None
    ) -> RoleBindingsResponse:
        data = _inner_call(
            "GET",
            self._path("access-policy/role-bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params={"policy_id": policy_id},
            language=language,
        )
        return RoleBindingsResponse.model_validate(data or {})

    def list_member_bindings(
        self, tenant_id: str, account_id: str | None, policy_id: str, *, language: str | None = None
    ) -> MemberBindingsResponse:
        data = _inner_call(
            "GET",
            self._path("access-policy/member-bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params={"policy_id": policy_id},
            language=language,
        )
        return MemberBindingsResponse.model_validate(data or {})

    def replace_bindings(
        self,
        tenant_id: str,
        account_id: str | None,
        policy_id: str,
        payload: ReplaceBindings,
        *,
        language: str | None = None,
    ) -> AccessMatrixItem:
        data = _inner_call(
            "PUT",
            self._path("access-policy/bindings"),
            tenant_id=tenant_id,
            account_id=account_id,
            params={"policy_id": policy_id},
            json=payload.model_dump(mode="json"),
            language=language,
        )
        return AccessMatrixItem.model_validate(data or {})


_APP_ACCESS = _ResourceAccessClient(RBACResourceType.APP.route, AppAccessMatrix)
_DATASET_ACCESS = _ResourceAccessClient(
    RBACResourceType.DATASET.route, DatasetAccessMatrix, replace_user_policies_exclude_unset=True
)
_AGENT_ACCESS = _ResourceAccessClient(RBACResourceType.AGENT.route, AgentAccessMatrix)
_WORKSPACE_APP_ACCESS = _WorkspaceAccessClient(RBACResourceType.APP.route)
_WORKSPACE_DATASET_ACCESS = _WorkspaceAccessClient(RBACResourceType.DATASET.route)
_WORKSPACE_AGENT_ACCESS = _WorkspaceAccessClient(RBACResourceType.AGENT.route)


def _resource_permission_catalog(
    resource_type: RBACResourceType, tenant_id: str, account_id: str | None, *, language: str | None = None
) -> PermissionCatalogResponse:
    data = _inner_call(
        "GET",
        f"{_INNER_PREFIX}/role-permissions/catalog/{resource_type.value}",
        tenant_id=tenant_id,
        account_id=account_id,
        language=language,
    )
    return PermissionCatalogResponse.model_validate(data or {})


class RBACService:
    """Single entry point grouping every inner RBAC call by feature area.

    Each nested class keeps the classmethods tightly scoped to one URL family
    so call sites read naturally (e.g. ``RBACService.Roles.create(tenant_id,
    account_id, payload)``).
    """

    # ------------------------------------------------------------------
    # Permission catalog (screenshot 3: permission list in the create/edit role dialog).
    # ------------------------------------------------------------------
    class Catalog:
        @staticmethod
        def workspace(
            tenant_id: str, account_id: str | None = None, *, language: str | None = None
        ) -> PermissionCatalogResponse:
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/role-permissions/catalog",
                tenant_id=tenant_id,
                account_id=account_id,
                language=language,
            )
            return PermissionCatalogResponse.model_validate(data or {})

        @staticmethod
        def app(
            tenant_id: str, account_id: str | None = None, *, language: str | None = None
        ) -> PermissionCatalogResponse:
            return _resource_permission_catalog(RBACResourceType.APP, tenant_id, account_id, language=language)

        @staticmethod
        def dataset(
            tenant_id: str, account_id: str | None = None, *, language: str | None = None
        ) -> PermissionCatalogResponse:
            return _resource_permission_catalog(RBACResourceType.DATASET, tenant_id, account_id, language=language)

        @staticmethod
        def agent(
            tenant_id: str, account_id: str | None = None, *, language: str | None = None
        ) -> PermissionCatalogResponse:
            return _resource_permission_catalog(RBACResourceType.AGENT, tenant_id, account_id, language=language)

    # ------------------------------------------------------------------
    # Role CRUD (Settings > Permissions).
    # ------------------------------------------------------------------
    class Roles:
        @staticmethod
        def list(
            tenant_id: str,
            account_id: str | None = None,
            include_owner: int | None = None,
            biiling_enabled: bool | None = None,
            *,
            options: ListOption | None = None,
            language: str | None = None,
        ) -> Paginated[RBACRole]:
            options = options or ListOption()
            params = options.to_params({"include_owner": include_owner, "biiling_enabled": biiling_enabled})
            params["dataset_operator_enabled"] = dify_config.DATASET_OPERATOR_ENABLED
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/roles",
                tenant_id=tenant_id,
                account_id=account_id,
                params=params or None,
                language=language,
            )
            data = data or {}
            return Paginated[RBACRole](
                data=[RBACRole.model_validate(item) for item in data.get("data") or []],
                pagination=_pagination_or_derived(data, options, "data"),
            )

        @staticmethod
        def list_members_by_role(
            tenant_id: str,
            role_id: str | None = None,
            *,
            options: ListOption | None = None,
            language: str | None = None,
        ) -> Paginated[MembersInRole]:
            options = options or ListOption()
            params = options.to_params({"role_id": role_id})
            data = _inner_call(
                "GET", f"{_INNER_PREFIX}/roles/members", tenant_id=tenant_id, params=params or None, language=language
            )
            data = data or {}
            return Paginated[MembersInRole](
                data=[MembersInRole.model_validate(item) for item in data.get("data") or []],
                pagination=_pagination_or_derived(data, options, "data"),
            )

        @staticmethod
        def get(
            tenant_id: str,
            account_id: str | None,
            role_id: str,
            billing_enabled: bool = True,
            *,
            language: str | None = None,
        ) -> RBACRole:
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/roles/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": role_id, "billing_enabled": billing_enabled},
                language=language,
            )
            return RBACRole.model_validate(data or {})

        @staticmethod
        def create(
            tenant_id: str, account_id: str | None, payload: RoleMutation, *, language: str | None = None
        ) -> RBACRole:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/roles",
                tenant_id=tenant_id,
                account_id=account_id,
                json=payload.model_dump(mode="json"),
                language=language,
            )
            return RBACRole.model_validate(data or {})

        @staticmethod
        def update(
            tenant_id: str, account_id: str | None, role_id: str, payload: RoleMutation, *, language: str | None = None
        ) -> RBACRole:
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/roles/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": role_id},
                json=payload.model_dump(mode="json"),
                language=language,
            )
            return RBACRole.model_validate(data or {})

        @staticmethod
        def delete(tenant_id: str, account_id: str | None, role_id: str, *, language: str | None = None) -> None:
            _inner_call(
                "DELETE",
                f"{_INNER_PREFIX}/roles/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": role_id},
                language=language,
            )

        @staticmethod
        def copy(
            tenant_id: str,
            account_id: str | None,
            role_id: str,
            copy_member: bool = True,
            *,
            language: str | None = None,
        ) -> RBACRole:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/roles/copy",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"copy_member": copy_member},
                params={"id": role_id},
                language=language,
            )

            return RBACRole.model_validate(data or {})

        @staticmethod
        def members(
            tenant_id: str,
            account_id: str | None,
            role_id: str,
            *,
            options: ListOption | None = None,
            language: str | None = None,
        ) -> Paginated[RBACRoleAccount]:
            options = options or ListOption()
            params = options.to_params({"role_id": role_id})
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/roles/members",
                tenant_id=tenant_id,
                account_id=account_id,
                params=params,
                language=language,
            )
            data = data or {}
            return Paginated[RBACRoleAccount](
                data=[RBACRoleAccount.model_validate(item) for item in data.get("data") or []],
                pagination=_pagination_or_derived(data, options, "data"),
            )

    class KnowledgeFSRoles(Roles):
        """Couple successful remote role writes to durable KnowledgeFS invalidation.

        Enterprise RBAC is remote, so the remote mutation must succeed before
        the local epoch and revoke outbox transaction commits. A local failure
        is rolled back and propagated so callers cannot mistake a partially
        invalidated authorization change for success.
        """

        @staticmethod
        @override
        def update(
            tenant_id: str, account_id: str | None, role_id: str, payload: RoleMutation, *, language: str | None = None
        ) -> RBACRole:
            result = RBACService.Roles.update(tenant_id, account_id, role_id, payload, language=language)
            _commit_knowledge_fs_rbac_invalidation(tenant_id=tenant_id, actor_account_id=account_id)
            return result

        @staticmethod
        @override
        def delete(tenant_id: str, account_id: str | None, role_id: str, *, language: str | None = None) -> None:
            RBACService.Roles.delete(tenant_id, account_id, role_id, language=language)
            _commit_knowledge_fs_rbac_invalidation(tenant_id=tenant_id, actor_account_id=account_id)

    # ------------------------------------------------------------------
    # Access policies (Settings > Access Rules: create/edit permission sets).
    # ------------------------------------------------------------------
    class AccessPolicies:
        @staticmethod
        def list(
            tenant_id: str,
            account_id: str | None = None,
            *,
            resource_type: RBACResourceType | str | None = None,
            options: ListOption | None = None,
            language: str | None = None,
        ) -> Paginated[AccessPolicy]:
            extra: dict[str, Any] = {}
            if resource_type is not None:
                extra["resource_type"] = (
                    resource_type.value if isinstance(resource_type, RBACResourceType) else resource_type
                )
            options = options or ListOption()
            params = options.to_params(extra)
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/access-policies",
                tenant_id=tenant_id,
                account_id=account_id,
                params=params or None,
                language=language,
            )
            data = data or {}
            return Paginated[AccessPolicy](
                data=[AccessPolicy.model_validate(item) for item in data.get("data") or []],
                pagination=_pagination_or_derived(data, options, "data"),
            )

        @staticmethod
        def get(tenant_id: str, account_id: str | None, policy_id: str, *, language: str | None = None) -> AccessPolicy:
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/access-policies/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": policy_id},
                language=language,
            )
            return AccessPolicy.model_validate(data or {})

        @staticmethod
        def create(
            tenant_id: str, account_id: str | None, payload: AccessPolicyCreate, *, language: str | None = None
        ) -> AccessPolicy:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/access-policies",
                tenant_id=tenant_id,
                account_id=account_id,
                json=payload.model_dump(mode="json"),
                language=language,
            )
            return AccessPolicy.model_validate(data or {})

        @staticmethod
        def update(
            tenant_id: str,
            account_id: str | None,
            policy_id: str,
            payload: AccessPolicyUpdate,
            *,
            language: str | None = None,
        ) -> AccessPolicy:
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/access-policies/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": policy_id},
                json=payload.model_dump(mode="json"),
                language=language,
            )
            return AccessPolicy.model_validate(data or {})

        @staticmethod
        def copy(
            tenant_id: str, account_id: str | None, policy_id: str, *, language: str | None = None
        ) -> AccessPolicy:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/access-policies/copy",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": policy_id},
                language=language,
            )
            return AccessPolicy.model_validate(data or {})

        @staticmethod
        def delete(tenant_id: str, account_id: str | None, policy_id: str, *, language: str | None = None) -> None:
            _inner_call(
                "DELETE",
                f"{_INNER_PREFIX}/access-policies/item",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"id": policy_id},
                language=language,
            )

        @staticmethod
        def sync_creator_access_policy_member_bindings(
            tenant_id: str,
            account_id: str | None,
            *,
            resource_type: RBACResourceType | str,
            resource_id: str,
            language: str | None = None,
        ) -> Sequence[AccessPolicyMemberBinding]:
            params = _resource_id_params(resource_type, resource_id)
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/access-policies/creator-member-bindings",
                tenant_id=tenant_id,
                account_id=account_id,
                params=params,
                language=language,
            )
            items: list[Any] = []
            if isinstance(data, dict):
                items = data.get("data") or []
            return [AccessPolicyMemberBinding.model_validate(item) for item in items]

    # ------------------------------------------------------------------
    # Access-policy bindings (lock / unlock a single binding).
    # ------------------------------------------------------------------
    class AccessPolicyBindings:
        @staticmethod
        def lock(
            tenant_id: str, account_id: str | None, binding_id: str, *, language: str | None = None
        ) -> AccessPolicyBindingState:
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/access-policy-bindings/lock",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"binding_id": binding_id},
                language=language,
            )
            return AccessPolicyBindingState.model_validate(data or {})

        @staticmethod
        def unlock(
            tenant_id: str, account_id: str | None, binding_id: str, *, language: str | None = None
        ) -> AccessPolicyBindingState:
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/access-policy-bindings/unlock",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"binding_id": binding_id},
                language=language,
            )
            return AccessPolicyBindingState.model_validate(data or {})

    # ------------------------------------------------------------------
    # Mixed-resource whitelist config helpers.
    # ------------------------------------------------------------------
    class ResourceWhitelistConfigs:
        @staticmethod
        def batch_get(
            tenant_id: str,
            account_id: str | None,
            resources: Sequence[ResourceWhitelistConfigResource],
            *,
            language: str | None = None,
        ) -> ResourceWhitelistConfigsResponse:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/whitelist/configs",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"resources": [resource.model_dump(mode="json") for resource in resources]},
                language=language,
            )
            return ResourceWhitelistConfigsResponse.model_validate(data or {})

    # ------------------------------------------------------------------
    # Per-app access (screenshot 1: App Access Config).
    # ------------------------------------------------------------------
    class AppAccess:
        @staticmethod
        def whitelist_resources(
            tenant_id: str, account_id: str | None, *, language: str | None = None
        ) -> ResourceWhitelistResources:
            return _APP_ACCESS.whitelist_resources(tenant_id, account_id, language=language)

        @staticmethod
        def replace_user_access_policies(
            tenant_id: str,
            account_id: str | None,
            app_id: str,
            target_account_id: str | None,
            payload: ReplaceUserAccessPolicies,
            *,
            language: str | None = None,
        ) -> ReplaceUserAccessPoliciesResponse:
            return _APP_ACCESS.replace_user_access_policies(
                tenant_id, account_id, app_id, target_account_id, payload, language=language
            )

        @staticmethod
        def legacy_whitelist_config(
            tenant_id: str, account_id: str | None, app_id: str, *, language: str | None = None
        ) -> _ResourceWhitelistConfigSnapshot:
            return _APP_ACCESS.legacy_whitelist_config(tenant_id, account_id, app_id, language=language)

        @staticmethod
        def replace_whitelist(
            tenant_id: str,
            account_id: str | None,
            app_id: str,
            payload: ReplaceMemberBindings,
            *,
            language: str | None = None,
        ) -> ResourceWhitelist:
            return _APP_ACCESS.replace_whitelist(tenant_id, account_id, app_id, payload, language=language)

        @staticmethod
        def append_whitelist_members_batch(
            tenant_id: str,
            account_id: str | None,
            data: Sequence[AppendAppWhitelistMembersBatchItem],
            *,
            language: str | None = None,
        ) -> None:
            _APP_ACCESS.append_whitelist_members_batch(tenant_id, account_id, data, language=language)

    # ------------------------------------------------------------------
    # Per-dataset access (screenshot 1: Knowledge Base Access Config).
    # ------------------------------------------------------------------
    class DatasetAccess:
        @staticmethod
        def whitelist_resources(
            tenant_id: str, account_id: str | None, *, language: str | None = None
        ) -> ResourceWhitelistResources:
            return _DATASET_ACCESS.whitelist_resources(tenant_id, account_id, language=language)

        @staticmethod
        def replace_user_access_policies(
            tenant_id: str,
            account_id: str | None,
            dataset_id: str,
            target_account_id: str | None,
            payload: ReplaceUserAccessPolicies,
            *,
            language: str | None = None,
        ) -> ReplaceUserAccessPoliciesResponse:
            return _DATASET_ACCESS.replace_user_access_policies(
                tenant_id, account_id, dataset_id, target_account_id, payload, language=language
            )

        @staticmethod
        def legacy_whitelist_config(
            tenant_id: str, account_id: str | None, dataset_id: str, *, language: str | None = None
        ) -> _ResourceWhitelistConfigSnapshot:
            return _DATASET_ACCESS.legacy_whitelist_config(tenant_id, account_id, dataset_id, language=language)

        @staticmethod
        def replace_whitelist(
            tenant_id: str,
            account_id: str | None,
            dataset_id: str,
            payload: ReplaceMemberBindings,
            *,
            language: str | None = None,
        ) -> ResourceWhitelist:
            return _DATASET_ACCESS.replace_whitelist(tenant_id, account_id, dataset_id, payload, language=language)

        @staticmethod
        def append_whitelist_members_batch(
            tenant_id: str,
            account_id: str | None,
            data: Sequence[AppendDatasetWhitelistMembersBatchItem],
            *,
            language: str | None = None,
        ) -> None:
            _DATASET_ACCESS.append_whitelist_members_batch(tenant_id, account_id, data, language=language)

    class AgentAccess:
        @staticmethod
        def whitelist_resources(
            tenant_id: str, account_id: str | None, *, language: str | None = None
        ) -> ResourceWhitelistResources:
            return _AGENT_ACCESS.whitelist_resources(tenant_id, account_id, language=language)

        @staticmethod
        def replace_user_access_policies(
            tenant_id: str,
            account_id: str | None,
            agent_id: str,
            target_account_id: str | None,
            payload: ReplaceUserAccessPolicies,
            *,
            language: str | None = None,
        ) -> ReplaceUserAccessPoliciesResponse:
            return _AGENT_ACCESS.replace_user_access_policies(
                tenant_id, account_id, agent_id, target_account_id, payload, language=language
            )

        @staticmethod
        def legacy_whitelist_config(
            tenant_id: str, account_id: str | None, agent_id: str, *, language: str | None = None
        ) -> _ResourceWhitelistConfigSnapshot:
            return _AGENT_ACCESS.legacy_whitelist_config(tenant_id, account_id, agent_id, language=language)

        @staticmethod
        def replace_whitelist(
            tenant_id: str,
            account_id: str | None,
            agent_id: str,
            payload: ReplaceMemberBindings,
            *,
            language: str | None = None,
        ) -> ResourceWhitelist:
            return _AGENT_ACCESS.replace_whitelist(tenant_id, account_id, agent_id, payload, language=language)

        @staticmethod
        def append_whitelist_members_batch(
            tenant_id: str,
            account_id: str | None,
            data: Sequence[AppendAgentWhitelistMembersBatchItem],
            *,
            language: str | None = None,
        ) -> None:
            _AGENT_ACCESS.append_whitelist_members_batch(tenant_id, account_id, data, language=language)

    class MemberRoles:
        """Remote member-role bindings. Local membership belongs to WorkspaceRepository."""

        @staticmethod
        def get(
            tenant_id: str,
            account_id: str | None,
            member_account_id: str,
            *,
            language: str | None = None,
        ) -> MemberRolesResponse:
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/members/rbac-roles",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"account_id": member_account_id},
                language=language,
            )
            return MemberRolesResponse.model_validate(data or {})

        @staticmethod
        def batch_get(
            tenant_id: str, account_id: str | None, member_account_ids: list[str], *, language: str | None = None
        ) -> list[MemberRolesResponse]:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/members/rbac-roles/batch",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"member_ids": member_account_ids},
                language=language,
            )
            items = []
            if isinstance(data, dict):
                items = [{"account_id": account_id, "roles": roles} for account_id, roles in data.items()]
            rst = []
            for item in items:
                tmp = MemberRolesResponse.model_validate(item)
                rst.append(tmp)
            return rst

        @staticmethod
        def replace(
            tenant_id: str,
            account_id: str | None,
            member_account_id: str,
            role_ids: list[str],
            *,
            language: str | None = None,
        ) -> MemberRolesResponse:
            data = _inner_call(
                "PUT",
                f"{_INNER_PREFIX}/members/rbac-roles",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"account_id": member_account_id},
                json={"role_ids": role_ids},
                language=language,
            )
            return MemberRolesResponse.model_validate(data or {})

        @staticmethod
        def delete_rbac_bindings(tenant_id: str, account_id: str, *, language: str | None = None):
            data = _inner_call(
                "DELETE",
                f"{_INNER_PREFIX}/members/rbac-bindings",
                tenant_id=tenant_id,
                account_id=account_id,
                params={"account_id": account_id},
                language=language,
            )
            return data

    class KnowledgeFSMemberRoles(MemberRoles):
        """Remote member-role writes followed by durable KnowledgeFS invalidation."""

        @staticmethod
        @override
        def replace(
            tenant_id: str,
            account_id: str | None,
            member_account_id: str,
            role_ids: list[str],
            *,
            language: str | None = None,
        ) -> MemberRolesResponse:
            result = RBACService.MemberRoles.replace(
                tenant_id, account_id, member_account_id, role_ids, language=language
            )
            _commit_knowledge_fs_rbac_invalidation(
                tenant_id=tenant_id, actor_account_id=account_id, member_account_id=member_account_id
            )
            return result

    class Migrations:
        @staticmethod
        def migrate_agent_manage_roles(
            tenant_id: str, *, apply: bool, language: str | None = None
        ) -> AgentMigrationReport:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/migrations/agent-manage-roles",
                tenant_id=tenant_id,
                json={"apply": apply},
                language=language,
            )
            return AgentMigrationReport.model_validate(data or {})

        @staticmethod
        def list_configured_agent_ids(
            tenant_id: str, agent_ids: list[str], *, language: str | None = None
        ) -> list[str]:
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/migrations/agent-access-state",
                tenant_id=tenant_id,
                json={"agent_ids": agent_ids},
                language=language,
            )
            return ConfiguredAgentIDs.model_validate(data or {}).configured_agent_ids

    class CheckAccess:
        """Call the ``/inner/api/rbac/check-access`` endpoint."""

        @staticmethod
        def check(
            tenant_id: str,
            account_id: str | None,
            *,
            scene: str,
            resource_type: str | None = None,
            resource_id: str | None = None,
            language: str | None = None,
        ) -> bool:
            """Return ``True`` if the account is allowed, ``False`` otherwise."""
            if not dify_config.RBAC_ENABLED:
                return True

            payload: dict[str, Any] = {
                "account_id": account_id or "",
                "tenant_id": tenant_id,
                "scene": scene,
            }
            if resource_type:
                payload["resource_type"] = resource_type
            if resource_id:
                payload["resource_id"] = resource_id

            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/check-access",
                tenant_id=tenant_id,
                account_id=account_id,
                json=payload,
                language=language,
            )
            return bool(data.get("allowed", False))

    class AppPermissions:
        @staticmethod
        def batch_get(
            tenant_id: str, account_id: str | None, app_ids: list[str], *, language: str | None = None
        ) -> dict[str, list[str]]:
            if not app_ids:
                return {}
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/apps/permission-keys/batch",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"app_ids": app_ids},
                language=language,
            )
            return _parse_resource_permission_keys_batch(data, resource_id_key="app_id")

    class DatasetPermissions:
        @staticmethod
        def batch_get(
            tenant_id: str,
            account_id: str | None,
            dataset_ids: list[str],
            *,
            language: str | None = None,
        ) -> dict[str, list[str]]:
            if not dataset_ids:
                return {}
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/datasets/permission-keys/batch",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"dataset_ids": dataset_ids},
                language=language,
            )
            return _parse_resource_permission_keys_batch(data, resource_id_key="dataset_id")

    class KnowledgeFSPermissions:
        """Batch permission lookup for independent KnowledgeFS control-space IDs."""

        @staticmethod
        def batch_get(
            tenant_id: str,
            account_id: str | None,
            control_space_ids: list[str],
        ) -> dict[str, list[str]]:
            """Return RBAC keys for the supplied IDs, using Enterprise only when RBAC is enabled."""
            if not control_space_ids:
                return {}
            if not dify_config.RBAC_ENABLED:
                # KnowledgeFS reuses the legacy knowledge base permission points; without
                # RBAC every caller holds all of them.
                permissions = [
                    RBACPermission.DATASET_READONLY.value,
                    RBACPermission.DATASET_CREATE_AND_MANAGEMENT.value,
                    RBACPermission.DATASET_EDIT.value,
                    RBACPermission.DATASET_DELETE.value,
                    RBACPermission.DATASET_ACCESS_CONFIG.value,
                    RBACPermission.DATASET_RETRIEVAL_RECALL.value,
                ]
                return dict.fromkeys(control_space_ids, permissions)
            data = _inner_call(
                "POST",
                f"{_INNER_PREFIX}/knowledge-fs/permission-keys/batch",
                tenant_id=tenant_id,
                account_id=account_id,
                json={"control_space_ids": control_space_ids},
            )
            return _parse_resource_permission_keys_batch(data, resource_id_key="control_space_id")

    class MyPermissions:
        @staticmethod
        def get(
            tenant_id: str,
            account_id: str | None,
            *,
            app_id: str | None = None,
            dataset_id: str | None = None,
            agent_id: str | None = None,
            language: str | None = None,
        ) -> MyPermissionsResponse:
            data = _inner_call(
                "GET",
                f"{_INNER_PREFIX}/my-permissions",
                tenant_id=tenant_id,
                account_id=account_id,
                params={
                    k: v
                    for k, v in {
                        "app_id": app_id,
                        "dataset_id": dataset_id,
                        "agent_id": agent_id,
                    }.items()
                    if v is not None
                }
                or None,
                language=language,
            )
            return MyPermissionsResponse.model_validate(data or {})


def _parse_resource_permission_keys_batch(data: Any, *, resource_id_key: str) -> dict[str, list[str]]:
    if not data:
        return {}

    if isinstance(data, dict):
        permissions = data.get("permissions")
        if isinstance(permissions, dict):
            return {str(key): [str(item) for item in (value or [])] for key, value in permissions.items()}

        items = data.get("data")
        if items is None:
            items = data.get("items")
        if items is None:
            items = data.get("apps") if resource_id_key == "app_id" else data.get("datasets")
        if isinstance(items, dict):
            items = [{"resource_id": key, "permission_keys": value} for key, value in items.items()]
    elif isinstance(data, list):
        items = data
    else:
        items = []

    result: dict[str, list[str]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        resource_id = item.get("resource_id") or item.get(resource_id_key)
        if not resource_id:
            continue
        permission_keys = item.get("permission_keys") or []
        result[str(resource_id)] = [str(permission_key) for permission_key in permission_keys]
    return result
