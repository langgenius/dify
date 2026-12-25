"""Authorized lifecycle management for Agent and Workflow KnowledgeFS bindings."""

from __future__ import annotations

import builtins
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType
from services.knowledge_fs.app_bindings.contracts import normalize_binding_ids
from services.knowledge_fs.errors import (
    KnowledgeFSAppBindingManagementError,
)
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_dto import (
    KnowledgeFSAppBindingListResponse,
    KnowledgeFSAppBindingPayload,
    KnowledgeFSAppBindingResponse,
)


class KnowledgeFSAppBindingAuthorizationPort(Protocol):
    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
    ) -> object: ...


class AppBindingStore(Protocol):
    def count_active(self, *, tenant_id: str, control_space_id: str) -> int: ...
    def list(self, *, tenant_id: str, control_space_id: str) -> KnowledgeFSAppBindingListResponse: ...
    def upsert(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSAppBindingPayload
    ) -> KnowledgeFSAppBindingResponse: ...
    def revoke(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None: ...


class KnowledgeFSAppBindingManagementService:
    def __init__(self, store: AppBindingStore, *, product: KnowledgeFSAppBindingAuthorizationPort) -> None:
        self._store = store
        self._product = product

    def count_active(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
    ) -> int:
        self._authorize(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.READ,
        )
        return self._store.count_active(tenant_id=tenant_id, control_space_id=control_space_id)

    def list(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
    ) -> KnowledgeFSAppBindingListResponse:
        self._authorize(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )
        return self._store.list(tenant_id=tenant_id, control_space_id=control_space_id)

    def upsert(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        payload: KnowledgeFSAppBindingPayload,
    ) -> KnowledgeFSAppBindingResponse:
        """Manage a space's grants from its access settings."""
        self._authorize(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )
        return self._store.upsert(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            payload=payload,
        )

    def upsert_for_app(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        payload: KnowledgeFSAppBindingPayload,
    ) -> KnowledgeFSAppBindingResponse:
        """Bind a readable, queryable space after the caller authorizes app editing/debugging.

        Sharing a space lets its readers use it in apps without granting them control
        of its access settings. Channel policy is still enforced at runtime admission.
        """
        self._authorize_app_binding(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )
        return self._store.upsert(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            payload=payload,
        )

    def authorize_bindings(
        self, *, tenant_id: str, actor_account_id: str, control_space_ids: builtins.list[str] | tuple[str, ...]
    ) -> builtins.list[str]:
        """Validate all targets before staging the exact set in the publication transaction."""
        targets = normalize_binding_ids(control_space_ids)
        for control_space_id in targets:
            self._authorize_app_binding(
                tenant_id=tenant_id, actor_account_id=actor_account_id, control_space_id=control_space_id
            )
        return targets

    def revoke(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None:
        self._authorize(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )
        self._store.revoke(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            app_id=app_id,
            caller_kind=caller_kind,
        )

    def _authorize_app_binding(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
    ) -> None:
        for permission in (KnowledgeFSProductPermission.READ, KnowledgeFSProductPermission.QUERY):
            self._authorize(
                tenant_id=tenant_id,
                actor_account_id=actor_account_id,
                control_space_id=control_space_id,
                permission=permission,
            )

    def _authorize(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission = KnowledgeFSProductPermission.ACCESS_CONFIG,
    ) -> None:
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=actor_account_id,
            control_space_id=control_space_id,
            permission=permission,
        )


__all__ = [
    "KnowledgeFSAppBindingManagementError",
    "KnowledgeFSAppBindingManagementService",
]
