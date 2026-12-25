"""Fail-closed Agent and Workflow admission for KnowledgeFS control-spaces."""

from __future__ import annotations

from typing import Protocol

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType, KnowledgeFSControlSpaceState
from services.knowledge_fs.authorization import AppAccess, KnowledgeFSAppPrincipalProfile
from services.knowledge_fs.errors import (
    KnowledgeFSAppAdmissionError,
    KnowledgeFSAppAuthorizationNotReadyError,
    KnowledgeFSAppBindingNotEnabledError,
    KnowledgeFSAppChannelDisabledError,
    KnowledgeFSAppSpaceUnavailableError,
)
from services.knowledge_fs.product_operations import product_operation_action


class AppAuthorizationStore(Protocol):
    def app_access(
        self, tenant_id: str, control_space_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
    ) -> AppAccess | None: ...


class KnowledgeFSAppAdmissionPort(Protocol):
    def admit(
        self,
        *,
        tenant_id: str,
        app_id: str,
        control_space_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
        operation_id: str,
    ) -> KnowledgeFSAppPrincipalProfile: ...


class KnowledgeFSAppAdmissionService:
    def __init__(self, store: AppAuthorizationStore) -> None:
        self._store = store

    def admit(
        self,
        *,
        tenant_id: str,
        app_id: str,
        control_space_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
        operation_id: str,
    ) -> KnowledgeFSAppPrincipalProfile:
        try:
            action = product_operation_action(operation_id)
        except KeyError as exc:
            raise KnowledgeFSAppAdmissionError("KnowledgeFS operation is not registered") from exc
        access = self._store.app_access(tenant_id, control_space_id, app_id, caller_kind)
        if access is None:
            raise KnowledgeFSAppBindingNotEnabledError("KnowledgeFS app binding is not enabled")
        control_space = access.space
        revision = control_space.revision
        if control_space.state is not KnowledgeFSControlSpaceState.ACTIVE or control_space.knowledge_space_id is None:
            raise KnowledgeFSAppSpaceUnavailableError("KnowledgeFS control-space is not active or provisioned")
        if control_space.channel_enabled is None or revision is None:
            raise KnowledgeFSAppAuthorizationNotReadyError("KnowledgeFS authorization state is not ready")
        if not control_space.channel_enabled:
            raise KnowledgeFSAppChannelDisabledError(f"KnowledgeFS {caller_kind.value} channel is disabled")
        return KnowledgeFSAppPrincipalProfile(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            app_id=app_id,
            join_id=access.join_id,
            caller_kind=caller_kind,
            action=action,
            knowledge_space_id=control_space.knowledge_space_id,
            knowledge_space_revision=control_space.knowledge_space_revision,
            membership_epoch=revision.membership_epoch,
            space_acl_epoch=revision.space_acl_epoch,
            external_access_epoch=revision.external_access_epoch,
            content_policy_revision=revision.content_policy_revision,
        )


__all__ = [
    "KnowledgeFSAppAdmissionError",
    "KnowledgeFSAppAdmissionService",
    "KnowledgeFSAppAuthorizationNotReadyError",
    "KnowledgeFSAppBindingNotEnabledError",
    "KnowledgeFSAppChannelDisabledError",
    "KnowledgeFSAppPrincipalProfile",
    "KnowledgeFSAppSpaceUnavailableError",
]
