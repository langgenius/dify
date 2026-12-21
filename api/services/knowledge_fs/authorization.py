"""Detached authorization facts and admitted caller profiles."""

from datetime import datetime
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from enums.knowledge_fs import (
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
)
from services.knowledge.api_key_contracts import DatasetApiKeyScope
from services.knowledge_fs.operations import KnowledgeFSProductPermission


class AuthorizationRevision(NamedTuple):
    membership_epoch: int
    space_acl_epoch: int
    external_access_epoch: int
    content_policy_revision: int


class ProductSpace(BaseModel):
    """Local fields used after the read transaction closes."""

    model_config = ConfigDict(frozen=True, from_attributes=True)
    id: str
    tenant_id: str
    owner_account_id: str
    knowledge_space_id: str | None
    provisioning_key: str
    icon_background: str
    state: KnowledgeFSControlSpaceState
    visibility: KnowledgeFSControlSpaceVisibility
    resource_version: int
    created_at: datetime
    updated_at: datetime


class AuthorizedKnowledgeFSControlSpace(NamedTuple):
    control_space: ProductSpace
    permission: KnowledgeFSProductPermission
    permission_keys: tuple[KnowledgeFSProductPermission, ...]
    revision: AuthorizationRevision | None = None


class ExternalAccessFacts(NamedTuple):
    state: KnowledgeFSControlSpaceState
    knowledge_space_id: str | None
    knowledge_space_revision: int
    channel_enabled: bool | None
    revision: AuthorizationRevision | None


class AppAccess(NamedTuple):
    join_id: str
    space: ExternalAccessFacts


class ServiceAccess(NamedTuple):
    scope: DatasetApiKeyScope
    space: ExternalAccessFacts


class KnowledgeFSAppPrincipalProfile(NamedTuple):
    tenant_id: str
    control_space_id: str
    app_id: str
    join_id: str
    caller_kind: KnowledgeFSAppSpaceJoinType
    action: str
    knowledge_space_id: str
    knowledge_space_revision: int
    membership_epoch: int
    space_acl_epoch: int
    external_access_epoch: int
    content_policy_revision: int


class KnowledgeFSServiceApiProfile(NamedTuple):
    tenant_id: str
    control_space_id: str
    api_token_id: str
    principal_id: str
    knowledge_space_id: str
    knowledge_space_revision: int
    membership_epoch: int
    space_acl_epoch: int
    external_access_epoch: int
    content_policy_revision: int


class GrantTarget(NamedTuple):
    """Local state used for one capability reservation. No live rows escape the transaction."""

    knowledge_space_id: str
    knowledge_space_revision: int
    resource_version: int
    owner_account_id: str
    revision: AuthorizationRevision
