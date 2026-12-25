"""Workspace Dataset API key authorization for KnowledgeFS Service API calls."""

from __future__ import annotations

from typing import Protocol

from enums.knowledge_fs import KnowledgeFSControlSpaceState
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile, ServiceAccess


class KnowledgeFSServiceApiAuthorizationError(RuntimeError):
    """A Dataset API key cannot access the requested KnowledgeFS control space."""


class KnowledgeFSServiceApiScopeError(KnowledgeFSServiceApiAuthorizationError):
    """A valid Dataset API key is bound to other knowledge bases than the requested space.

    Distinct from the base error so the Service API can answer 403 (the credential is
    real but out of scope) instead of 401 (unknown credential).
    """


class ServiceAuthorizationStore(Protocol):
    def service_access(self, tenant_id: str, control_space_id: str, api_token_id: str) -> ServiceAccess | None: ...


class KnowledgeFSServiceApiAuthorizationService:
    def __init__(self, store: ServiceAuthorizationStore) -> None:
        self._store = store

    def authorize(
        self,
        *,
        api_token_id: str,
        tenant_id: str,
        control_space_id: str,
    ) -> KnowledgeFSServiceApiProfile:
        access = self._store.service_access(tenant_id, control_space_id, api_token_id)
        if access is None or access.space.revision is None:
            raise KnowledgeFSServiceApiAuthorizationError("Invalid Dataset API key or KnowledgeFS space")
        if not access.scope.allows_knowledge_space(control_space_id):
            raise KnowledgeFSServiceApiScopeError("Dataset API key is not authorized for this KnowledgeFS space")
        control_space = access.space
        revision = access.space.revision
        if (
            control_space.state is not KnowledgeFSControlSpaceState.ACTIVE
            or control_space.knowledge_space_id is None
            or not control_space.channel_enabled
        ):
            raise KnowledgeFSServiceApiScopeError("KnowledgeFS Service API access is not enabled")
        return KnowledgeFSServiceApiProfile(
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            api_token_id=api_token_id,
            principal_id=api_token_id,
            knowledge_space_id=control_space.knowledge_space_id,
            knowledge_space_revision=control_space.knowledge_space_revision,
            membership_epoch=revision.membership_epoch,
            space_acl_epoch=revision.space_acl_epoch,
            external_access_epoch=revision.external_access_epoch,
            content_policy_revision=revision.content_policy_revision,
        )


__all__ = [
    "KnowledgeFSServiceApiAuthorizationError",
    "KnowledgeFSServiceApiAuthorizationService",
    "KnowledgeFSServiceApiProfile",
    "KnowledgeFSServiceApiScopeError",
]
