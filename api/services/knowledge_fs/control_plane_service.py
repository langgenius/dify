"""Authorize KnowledgeFS control-plane operations outside the store's lock window."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSControlSpaceVisibility
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSExternalAccessResponse,
    KnowledgeFSMemberBindingPayload,
    KnowledgeFSPermissionListResponse,
)
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError, validate_member_account_ids


class SpaceAuthorizer(Protocol):
    def authorize_control_space(
        self, *, tenant_id: str, account_id: str, control_space_id: str, permission: KnowledgeFSProductPermission
    ) -> object: ...


class ControlSpaceAccessStore(Protocol):
    """Write member, visibility and channel changes under the Space and revision locks."""

    def list_permissions(self, tenant_id: str, control_space_id: str) -> KnowledgeFSPermissionListResponse: ...
    def replace_members(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        actor_account_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
        visibility: KnowledgeFSControlSpaceVisibility | None,
    ) -> KnowledgeFSPermissionListResponse: ...
    def update_visibility(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        actor_account_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None: ...
    def update_icon_background(self, *, tenant_id: str, control_space_id: str, icon_background: str) -> None: ...
    def advance_knowledge_space_revision(
        self, *, tenant_id: str, control_space_id: str, knowledge_space_id: str, revision: int
    ) -> None: ...
    def workflow_enabled_ids(self, tenant_id: str, control_space_ids: Sequence[str]) -> set[str]: ...
    def get_external_access(self, tenant_id: str, control_space_id: str) -> KnowledgeFSExternalAccessResponse: ...
    def update_external_access(
        self, *, tenant_id: str, control_space_id: str, actor_account_id: str, payload: KnowledgeFSExternalAccessPayload
    ) -> KnowledgeFSExternalAccessResponse: ...


class KnowledgeFSControlPlaneService:
    def __init__(self, store: ControlSpaceAccessStore, *, product: SpaceAuthorizer) -> None:
        self._store = store
        self._product = product

    def _authorize_write(self, tenant_id: str, control_space_id: str, actor_account_id: str) -> None:
        self.authorize_space(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            account_id=actor_account_id,
            permission=KnowledgeFSProductPermission.ACCESS_CONFIG,
        )

    def authorize_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
    ) -> None:
        """Check one product permission for features that keep their own per-Space settings.

        Raises ``KnowledgeFSProductNotFoundError`` when the Space is not visible to the account and
        ``PermissionError`` when it is visible but the permission is missing.
        """
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=permission,
        )

    def list_permissions(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
    ) -> KnowledgeFSPermissionListResponse:
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=actor_account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.ACCESS_CONFIG,
        )
        return self._store.list_permissions(tenant_id, control_space_id)

    def replace_members(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
    ) -> KnowledgeFSPermissionListResponse:
        self._authorize_write(tenant_id, control_space_id, actor_account_id)
        validate_member_account_ids(
            owner_account_id=actor_account_id, account_ids=tuple(member.account_id for member in members)
        )
        return self._store.replace_members(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            actor_account_id=actor_account_id,
            members=members,
            visibility=None,
        )

    def migrate_members(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None:
        """Apply the upgrade's selection and visibility together, including on retry."""
        self._authorize_write(tenant_id, control_space_id, actor_account_id)
        validate_member_account_ids(
            owner_account_id=actor_account_id, account_ids=tuple(member.account_id for member in members)
        )
        self._store.replace_members(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            actor_account_id=actor_account_id,
            members=members,
            visibility=visibility,
        )

    def update_visibility(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None:
        self._authorize_write(tenant_id, control_space_id, actor_account_id)
        self._store.update_visibility(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            actor_account_id=actor_account_id,
            visibility=visibility,
        )

    def update_icon_background(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        icon_background: str,
    ) -> None:
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=actor_account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.EDIT,
        )
        self._store.update_icon_background(
            tenant_id=tenant_id, control_space_id=control_space_id, icon_background=icon_background
        )

    def advance_knowledge_space_revision(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        knowledge_space_id: str,
        revision: int,
    ) -> None:
        """Persist an authoritative KFS revision without allowing it to move backwards."""

        if revision < 1:
            raise KnowledgeFSControlPlaneInvariantError("KnowledgeFS Space revision must be positive")
        self._store.advance_knowledge_space_revision(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            knowledge_space_id=knowledge_space_id,
            revision=revision,
        )

    def workflow_enabled_ids(self, tenant_id: str, control_space_ids: Sequence[str]) -> set[str]:
        """Filter a page of readable spaces for the workflow picker."""
        return self._store.workflow_enabled_ids(tenant_id, control_space_ids)

    def get_external_access(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
    ) -> KnowledgeFSExternalAccessResponse:
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=actor_account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.ACCESS_CONFIG,
        )
        return self._store.get_external_access(tenant_id, control_space_id)

    def update_external_access(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        payload: KnowledgeFSExternalAccessPayload,
    ) -> KnowledgeFSExternalAccessResponse:
        self._authorize_write(tenant_id, control_space_id, actor_account_id)
        return self._store.update_external_access(
            tenant_id=tenant_id, control_space_id=control_space_id, actor_account_id=actor_account_id, payload=payload
        )
