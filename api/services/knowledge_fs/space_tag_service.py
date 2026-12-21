"""Dify-owned tag bindings for KnowledgeFS control-spaces."""

from __future__ import annotations

from typing import Protocol

from services.knowledge_fs.authorization import AuthorizedKnowledgeFSControlSpace
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_dto import KnowledgeFSSpaceTagResponse


class KnowledgeFSSpaceTagAuthorizationPort(Protocol):
    def authorize_control_space(
        self, *, tenant_id: str, account_id: str, control_space_id: str, permission: KnowledgeFSProductPermission
    ) -> AuthorizedKnowledgeFSControlSpace: ...


class SpaceTags(Protocol):
    def list_tags(self, tenant_id: str, control_space_id: str) -> list[KnowledgeFSSpaceTagResponse]: ...
    def replace_tags(
        self, authorized: AuthorizedKnowledgeFSControlSpace, account_id: str, requested_tag_ids: tuple[str, ...]
    ) -> list[KnowledgeFSSpaceTagResponse]: ...


class KnowledgeFSSpaceTagService:
    def __init__(
        self,
        store: SpaceTags,
        *,
        product: KnowledgeFSSpaceTagAuthorizationPort,
    ) -> None:
        self._store = store
        self._product = product

    def list_tags(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
    ) -> list[KnowledgeFSSpaceTagResponse]:
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.READ,
        )
        return self._store.list_tags(tenant_id, control_space_id)

    def replace_tags(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        tag_ids: list[str],
    ) -> list[KnowledgeFSSpaceTagResponse]:
        requested_tag_ids = tuple(dict.fromkeys(tag_ids))
        authorized = self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.EDIT,
        )
        return self._store.replace_tags(authorized, account_id, requested_tag_ids)
