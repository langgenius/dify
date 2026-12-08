"""KnowledgeFS authoring authorization for Agent configuration.

Agent Soul references are not grants. Author validation combines local roles
with enterprise permissions; published app grants remain owned by KnowledgeFS's
binding manager.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from models.agent_config_entities import AgentSoulConfig
from models.knowledge_fs import KnowledgeFSControlSpacePermissionRole
from services.agent.errors import InvalidComposerConfigError
from services.agent.knowledge_store import AgentKnowledgeAuthoringStore
from services.knowledge_fs.product_authorization import KnowledgeFSProductRBACPort, effective_product_permissions
from services.knowledge_fs.product_operations import KnowledgeFSProductPermission


class AgentKnowledgeSpaceRoleReader(Protocol):
    def __call__(
        self, *, tenant_id: str, account_id: str, ids: list[str]
    ) -> dict[str, KnowledgeFSControlSpacePermissionRole | None]:
        """Read local roles for active spaces within the tenant."""
        ...


class AgentKnowledgeBindingAuthorizer(Protocol):
    def __call__(self, *, tenant_id: str, actor_account_id: str, control_space_ids: list[str]) -> None:
        """Authorize the requested KnowledgeFS publication bindings without writing grants."""
        ...


class AgentKnowledgeAuthorization:
    """Authorize the selected Agent knowledge references before configuration writes."""

    def __init__(
        self,
        *,
        store: AgentKnowledgeAuthoringStore,
        rbac: KnowledgeFSProductRBACPort,
        authorize_bindings: AgentKnowledgeBindingAuthorizer,
    ) -> None:
        """Accept detached tenant-scoped knowledge reads and enterprise authorization."""
        self._store = store
        self._rbac = rbac
        self._authorize_bindings = authorize_bindings

    def authorize(
        self, *, tenant_id: str, account_id: str, soul: AgentSoulConfig, check_datasets: bool = False
    ) -> None:
        """Require access to each selected space after the store closes its read session.

        Apply checks that Classic Knowledge datasets exist first. Draft saves
        allow incomplete dataset selections. No grants or configuration writes
        are made by this check.
        """
        ids = _selected_space_ids(soul)
        dataset_ids = soul.knowledge.dataset_ids() if check_datasets else []
        if not ids and not dataset_ids:
            return
        facts = self._store.read_authoring_facts(
            tenant_id=tenant_id, account_id=account_id, space_ids=ids, dataset_ids=dataset_ids
        )
        if facts.missing_dataset_ids:
            raise InvalidComposerConfigError(
                "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
                + ", ".join(facts.missing_dataset_ids)
            )
        if ids:
            _require_agent_knowledge_space_access(
                rbac=self._rbac, tenant_id=tenant_id, account_id=account_id, ids=ids, roles=facts.roles
            )

    def authorize_publication(self, *, tenant_id: str, account_id: str, soul: AgentSoulConfig) -> None:
        """Require authoring access and publication-binding authorization before writing."""
        self.authorize(tenant_id=tenant_id, account_id=account_id, soul=soul)
        if soul.knowledge.spaces:
            self._authorize_bindings(
                tenant_id=tenant_id,
                actor_account_id=account_id,
                control_space_ids=[binding.control_space_id for binding in soul.knowledge.spaces],
            )


def validate_agent_knowledge_spaces(
    *,
    read_roles: AgentKnowledgeSpaceRoleReader,
    rbac: KnowledgeFSProductRBACPort,
    tenant_id: str,
    account_id: str,
    agent_soul: AgentSoulConfig,
) -> None:
    """Apply the shared authoring policy to legacy callers' local role reads.

    Legacy configuration writers can supply reads within their own transaction.
    No grants are issued. Missing or unauthorized selected spaces are rejected.
    """
    ids = _selected_space_ids(agent_soul)
    if not ids:
        return
    roles = read_roles(tenant_id=tenant_id, account_id=account_id, ids=ids)
    _require_agent_knowledge_space_access(rbac=rbac, tenant_id=tenant_id, account_id=account_id, ids=ids, roles=roles)


def _selected_space_ids(soul: AgentSoulConfig) -> list[str]:
    """Return the ordered selected space IDs, excluding missing references."""
    return [binding.control_space_id for binding in soul.knowledge.spaces if not binding.is_missing]


def _require_agent_knowledge_space_access(
    *,
    rbac: KnowledgeFSProductRBACPort,
    tenant_id: str,
    account_id: str,
    ids: list[str],
    roles: Mapping[str, KnowledgeFSControlSpacePermissionRole | None],
) -> None:
    """Require local and enterprise read/query permission for every requested space."""
    permissions = rbac.permission_keys_by_control_space(
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_ids=ids,
    )
    allowed = {
        space_id
        for space_id, role in roles.items()
        if {KnowledgeFSProductPermission.READ, KnowledgeFSProductPermission.QUERY}.issubset(
            effective_product_permissions(role, permissions.get(space_id, frozenset()))
        )
    }
    if set(ids) - allowed:
        # Missing and forbidden targets deliberately share an error.
        raise InvalidComposerConfigError(
            "knowledge_fs_space_unavailable: one or more selected Agent Knowledge Bases are unavailable or unauthorized"
        )
