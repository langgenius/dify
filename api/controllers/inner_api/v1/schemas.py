"""Pydantic request payloads, query schemas, and response models for inner API v1 read endpoints."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from fields.base import ResponseModel
from libs.helper import to_timestamp
from services.account.inner_query_service import AccountSortField, InnerAccountRecord
from services.app.inner_end_user_service import InnerEndUserRecord
from services.app.inner_query_service import (
    AppSortField,
    InnerApiTokenRecord,
    InnerAppRecord,
    InnerSiteRecord,
)
from services.authorization_server.inner_token_service import InnerOAuthAccessTokenRecord
from services.inner_query_types import SortOrder
from services.knowledge.inner_query_service import (
    InnerDatasetRecord,
    InnerDocumentRecord,
    InnerPipelineRecord,
)
from services.workspace.inner_command_service import InnerMemberResourceTransferResult
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberRecord,
    InnerWorkspaceRecord,
    WorkspaceMemberSortField,
    WorkspaceSortField,
)


class InnerAccountStatus(StrEnum):
    PENDING = "pending"
    UNINITIALIZED = "uninitialized"
    ACTIVE = "active"
    BANNED = "banned"
    CLOSED = "closed"


class InnerWorkspaceStatus(StrEnum):
    NORMAL = "normal"
    ARCHIVE = "archive"


class InnerWorkspaceMemberRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    EDITOR = "editor"
    NORMAL = "normal"
    DATASET_OPERATOR = "dataset_operator"


class InnerEndUserType(StrEnum):
    SERVICE_API = "service_api"
    BROWSER = "browser"


def _opt_timestamp(value: datetime | None) -> int | None:
    """Convert an optional ``datetime`` to an optional Unix timestamp in seconds."""
    return None if value is None else to_timestamp(value)


class InnerBatchGetByIdsPayload(BaseModel):
    """Generic batch-get request payload accepting deduplicated UUIDs."""

    ids: list[UUID] = Field(default_factory=list, max_length=1000, description="Resource UUIDs to fetch (max 1000)")


class InnerAccountSearchPayload(BaseModel):
    """Request payload for searching accounts via ``POST /inner/api/v1/accounts:search``."""

    id_in: list[UUID] | None = Field(default=None, max_length=50000, description="Include only these account UUIDs")
    id_not_in: list[UUID] | None = Field(default=None, max_length=50000, description="Exclude these account UUIDs")
    email: str | None = Field(default=None, max_length=255, description="Exact email match")
    email_match: str | None = Field(
        default=None,
        max_length=255,
        description="Case-insensitive / normalized email match against email and normalized_email",
    )
    email_icontains: str | None = Field(default=None, max_length=255, description="Case-insensitive email substring")
    name_icontains: str | None = Field(default=None, max_length=255, description="Case-insensitive name substring")
    keyword: str | None = Field(default=None, max_length=255, description="Case-insensitive match on name or email")
    status: str | None = Field(default=None, max_length=32, description="Account status filter")
    workspace_id: UUID | None = Field(default=None, description="Restrict to members of this workspace")
    sort_by: AccountSortField = Field(default=AccountSortField.CREATED_AT)
    sort_order: SortOrder = Field(default=SortOrder.DESC)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=500)
    include_count: bool = Field(default=True)


class InnerAccountResponse(ResponseModel):
    """Generic read response for a Dify account (never includes password hash or salt)."""

    id: str
    name: str
    email: str
    normalized_email: str | None
    avatar: str | None
    interface_language: str | None
    interface_theme: str | None
    timezone: str | None
    status: str
    last_login_at: int | None
    last_login_ip: str | None
    last_active_at: int
    initialized_at: int | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerAccountRecord) -> InnerAccountResponse:
        return cls(
            id=record.id,
            name=record.name,
            email=record.email,
            normalized_email=record.normalized_email,
            avatar=record.avatar,
            interface_language=record.interface_language,
            interface_theme=record.interface_theme,
            timezone=record.timezone,
            status=record.status,
            last_login_at=_opt_timestamp(record.last_login_at),
            last_login_ip=record.last_login_ip,
            last_active_at=to_timestamp(record.last_active_at),
            initialized_at=_opt_timestamp(record.initialized_at),
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerAccountSearchResponse(ResponseModel):
    """Offset-paginated list of accounts."""

    items: list[InnerAccountResponse]
    total: int | None
    offset: int
    limit: int


class InnerAccountListResponse(ResponseModel):
    """Batch-get response for accounts."""

    items: list[InnerAccountResponse]


class InnerWorkspaceSearchPayload(BaseModel):
    """Request payload for searching workspaces via ``POST /inner/api/v1/workspaces:search``."""

    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    name: str | None = Field(default=None, max_length=255)
    name_ieq: str | None = Field(default=None, max_length=255, description="Case-insensitive exact name match")
    name_icontains: str | None = Field(default=None, max_length=255, description="Case-insensitive name substring")
    status: str | None = Field(default=None, max_length=32)
    created_at_gte: int | None = Field(default=None, ge=0, description="Unix timestamp lower bound (inclusive)")
    sort_by: WorkspaceSortField = Field(default=WorkspaceSortField.CREATED_AT)
    sort_order: SortOrder = Field(default=SortOrder.DESC)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=500)
    include_count: bool = Field(default=True)


class InnerWorkspaceResponse(ResponseModel):
    """Generic read response for a workspace (tenant)."""

    id: str
    name: str
    plan: str
    status: str
    custom_config: str | None
    encrypt_public_key: str | None = None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerWorkspaceRecord) -> InnerWorkspaceResponse:
        return cls(
            id=record.id,
            name=record.name,
            plan=record.plan,
            status=record.status,
            custom_config=record.custom_config,
            encrypt_public_key=record.encrypt_public_key,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerWorkspaceSearchResponse(ResponseModel):
    """Offset-paginated list of workspaces."""

    items: list[InnerWorkspaceResponse]
    total: int | None
    offset: int
    limit: int


class InnerWorkspaceListResponse(ResponseModel):
    """Batch-get response for workspaces."""

    items: list[InnerWorkspaceResponse]


class InnerWorkspaceMemberSearchPayload(BaseModel):
    """Request payload for searching workspace memberships."""

    workspace_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    account_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    role: str | None = Field(default=None, max_length=32)
    invited_by: UUID | None = Field(default=None)
    current: bool | None = Field(default=None)
    sort_by: WorkspaceMemberSortField = Field(default=WorkspaceMemberSortField.CREATED_AT)
    sort_order: SortOrder = Field(default=SortOrder.ASC)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)
    include_count: bool = Field(default=True)


class InnerWorkspaceMemberResponse(ResponseModel):
    """Generic read response for a tenant-account membership."""

    id: str
    tenant_id: str
    account_id: str
    role: str
    current: bool
    invited_by: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerWorkspaceMemberRecord) -> InnerWorkspaceMemberResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            account_id=record.account_id,
            role=record.role,
            current=record.current,
            invited_by=record.invited_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerWorkspaceMemberSearchResponse(ResponseModel):
    """Offset-paginated list of workspace memberships."""

    items: list[InnerWorkspaceMemberResponse]
    total: int | None
    offset: int
    limit: int


class InnerAppSearchPayload(BaseModel):
    """Request payload for searching apps via ``POST /inner/api/v1/apps:search``."""

    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    id_not_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=50000)
    status: str | None = Field(default=None, max_length=32)
    mode_in: list[str] | None = Field(default=None, max_length=32)
    name_icontains: str | None = Field(default=None, max_length=255)
    enable_site: bool | None = Field(default=None)
    has_workflow: bool | None = Field(default=None)
    has_app_model_config: bool | None = Field(default=None)
    app_model_config_id: UUID | None = Field(default=None)
    sort_by: AppSortField = Field(default=AppSortField.CREATED_AT)
    sort_order: SortOrder = Field(default=SortOrder.DESC)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=500)
    include_count: bool = Field(default=True)


class InnerAppResponse(ResponseModel):
    """Generic read response for a Dify app."""

    id: str
    tenant_id: str
    name: str
    description: str
    mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    enable_site: bool
    enable_api: bool
    app_model_config_id: str | None
    workflow_id: str | None
    status: str
    created_by: str | None
    updated_by: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerAppRecord) -> InnerAppResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            description=record.description,
            mode=record.mode,
            icon_type=record.icon_type,
            icon=record.icon,
            icon_background=record.icon_background,
            enable_site=record.enable_site,
            enable_api=record.enable_api,
            app_model_config_id=record.app_model_config_id,
            workflow_id=record.workflow_id,
            status=record.status,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerAppSearchResponse(ResponseModel):
    """Offset-paginated list of apps."""

    items: list[InnerAppResponse]
    total: int | None
    offset: int
    limit: int


class InnerAppListResponse(ResponseModel):
    """Batch-get response for apps."""

    items: list[InnerAppResponse]


class InnerSiteListQuery(BaseModel):
    """Query parameters for ``GET /inner/api/v1/sites``."""

    app_ids: list[UUID] = Field(default_factory=list, max_length=200, description="Filter by app IDs (repeatable)")
    code: str | None = Field(default=None, max_length=255)
    status: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=50, ge=1, le=500)


class InnerSiteResponse(ResponseModel):
    """Generic read response for a site."""

    id: str
    app_id: str
    title: str
    code: str | None
    status: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    description: str | None
    copyright: str | None
    privacy_policy: str | None
    custom_disclaimer: str
    default_language: str
    show_workflow_steps: bool
    use_icon_as_answer_icon: bool
    created_by: str | None
    updated_by: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerSiteRecord) -> InnerSiteResponse:
        return cls(
            id=record.id,
            app_id=record.app_id,
            title=record.title,
            code=record.code,
            status=record.status,
            icon_type=record.icon_type,
            icon=record.icon,
            icon_background=record.icon_background,
            description=record.description,
            copyright=record.copyright,
            privacy_policy=record.privacy_policy,
            custom_disclaimer=record.custom_disclaimer,
            default_language=record.default_language,
            show_workflow_steps=record.show_workflow_steps,
            use_icon_as_answer_icon=record.use_icon_as_answer_icon,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerSiteListResponse(ResponseModel):
    """List response for sites."""

    items: list[InnerSiteResponse]


class InnerApiTokenLookupPayload(BaseModel):
    """Request payload for resolving an API token without putting the secret in a URL."""

    token: str = Field(min_length=1, max_length=255, repr=False)


class InnerApiTokenResponse(ResponseModel):
    """Generic read response for an API token (never echoes the raw secret)."""

    id: str
    type: str
    app_id: str | None
    tenant_id: str | None
    last_used_at: int | None
    created_at: int

    @classmethod
    def from_record(cls, record: InnerApiTokenRecord) -> InnerApiTokenResponse:
        return cls(
            id=record.id,
            type=record.type,
            app_id=record.app_id,
            tenant_id=record.tenant_id,
            last_used_at=_opt_timestamp(record.last_used_at),
            created_at=to_timestamp(record.created_at),
        )


class InnerDatasetBatchGetPayload(BaseModel):
    """Request payload for batch-fetching datasets by IDs and/or pipeline IDs."""

    ids: list[UUID] = Field(default_factory=list, max_length=1000)
    pipeline_ids: list[UUID] = Field(default_factory=list, max_length=1000)


class InnerDatasetResponse(ResponseModel):
    """Generic read response for a knowledge dataset."""

    id: str
    tenant_id: str
    name: str
    description: str | None
    provider: str
    permission: str
    data_source_type: str | None
    indexing_technique: str | None
    runtime_mode: str | None
    pipeline_id: str | None
    enable_api: bool
    created_by: str
    updated_by: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerDatasetRecord) -> InnerDatasetResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            description=record.description,
            provider=record.provider,
            permission=record.permission,
            data_source_type=record.data_source_type,
            indexing_technique=record.indexing_technique,
            runtime_mode=record.runtime_mode,
            pipeline_id=record.pipeline_id,
            enable_api=record.enable_api,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerDatasetListResponse(ResponseModel):
    """Batch-get response for datasets."""

    items: list[InnerDatasetResponse]


class InnerPipelineResponse(ResponseModel):
    """Generic read response for a RAG pipeline."""

    id: str
    tenant_id: str
    name: str
    description: str
    workflow_id: str | None
    is_public: bool
    is_published: bool
    created_by: str | None
    updated_by: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerPipelineRecord) -> InnerPipelineResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            description=record.description,
            workflow_id=record.workflow_id,
            is_public=record.is_public,
            is_published=record.is_published,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerPipelineListResponse(ResponseModel):
    """Batch-get response for pipelines."""

    items: list[InnerPipelineResponse]


class InnerDocumentResponse(ResponseModel):
    """Generic read response for a dataset document."""

    id: str
    tenant_id: str
    dataset_id: str
    position: int
    data_source_type: str
    batch: str
    name: str
    created_from: str
    created_by: str
    indexing_status: str
    enabled: bool
    archived: bool
    is_paused: bool | None
    word_count: int | None
    tokens: int | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerDocumentRecord) -> InnerDocumentResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            dataset_id=record.dataset_id,
            position=record.position,
            data_source_type=record.data_source_type,
            batch=record.batch,
            name=record.name,
            created_from=record.created_from,
            created_by=record.created_by,
            indexing_status=record.indexing_status,
            enabled=record.enabled,
            archived=record.archived,
            is_paused=record.is_paused,
            word_count=record.word_count,
            tokens=record.tokens,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerAccountCreatePayload(BaseModel):
    """Request payload for creating an account via ``POST /inner/api/v1/accounts``."""

    name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=1, max_length=255)
    status: InnerAccountStatus = Field(default=InnerAccountStatus.ACTIVE)
    password: str | None = Field(default=None, max_length=255, repr=False)
    password_salt: str | None = Field(default=None, max_length=255, repr=False)
    interface_language: str = Field(default="en-US", max_length=255)
    interface_theme: str = Field(default="light", max_length=255)
    timezone: str = Field(default="UTC", max_length=255)

    @model_validator(mode="after")
    def _validate_password_pair(self) -> InnerAccountCreatePayload:
        if (self.password is None) != (self.password_salt is None):
            raise ValueError("password and password_salt must be provided together")
        return self


class InnerAccountUpdatePayload(BaseModel):
    """Request payload for partially updating an account via ``PATCH /inner/api/v1/accounts/{id}``."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    email: str | None = Field(default=None, min_length=1, max_length=255)
    status: InnerAccountStatus | None = Field(default=None)
    password: str | None = Field(default=None, max_length=255, repr=False)
    password_salt: str | None = Field(default=None, max_length=255, repr=False)
    interface_language: str | None = Field(default=None, max_length=255)
    timezone: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _validate_password_pair(self) -> InnerAccountUpdatePayload:
        if (self.password is None) != (self.password_salt is None):
            raise ValueError("password and password_salt must be provided together")
        return self


class InnerWorkspaceUpdatePayload(BaseModel):
    """Request payload for partially updating a workspace."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    status: InnerWorkspaceStatus | None = Field(default=None)


class InnerWorkspaceMemberAddPayload(BaseModel):
    """Request payload for idempotently adding a member to a workspace."""

    workspace_id: UUID
    account_id: UUID
    role: InnerWorkspaceMemberRole = Field(default=InnerWorkspaceMemberRole.NORMAL)
    current: bool = Field(default=False)
    invited_by: UUID | None = Field(default=None)


class InnerWorkspaceMemberUpdatePayload(BaseModel):
    """Request payload for updating a workspace membership with optional CAS role check."""

    role: InnerWorkspaceMemberRole | None = Field(default=None)
    current: bool | None = Field(default=None)
    expected_role: InnerWorkspaceMemberRole | None = Field(default=None)


class InnerWorkspaceMemberBatchDeletePayload(BaseModel):
    """Constrained batch-delete payload for workspace memberships."""

    workspace_id: UUID | None = Field(default=None)
    account_id: UUID | None = Field(default=None)
    join_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    role_neq: InnerWorkspaceMemberRole | None = Field(default=None)


class InnerBatchDeleteResponse(ResponseModel):
    """Generic batch-delete count response."""

    deleted: int


class InnerWorkspaceOwnershipTransferPayload(BaseModel):
    """Request payload for atomically transferring workspace ownership."""

    from_account_id: UUID
    to_account_id: UUID
    from_new_role: InnerWorkspaceMemberRole = Field(default=InnerWorkspaceMemberRole.ADMIN)


class InnerWorkspaceOwnershipTransferResponse(ResponseModel):
    """Response for an atomic workspace ownership transfer."""

    former_owner: InnerWorkspaceMemberResponse
    new_owner: InnerWorkspaceMemberResponse


class InnerMemberResourceTransferPayload(BaseModel):
    """Request payload for transferring a member's workspace resources."""

    target_account_id: UUID | None = Field(
        default=None,
        description="Target account UUID; defaults to the current workspace owner when omitted",
    )


class InnerMemberResourceTransferResponse(ResponseModel):
    """Summary response for transferring a member's workspace resources."""

    workspace_id: str
    member_account_id: str
    target_account_id: str
    updated_rows: int
    deleted_permissions: int

    @classmethod
    def from_result(cls, result: InnerMemberResourceTransferResult) -> InnerMemberResourceTransferResponse:
        return cls(
            workspace_id=result.workspace_id,
            member_account_id=result.member_account_id,
            target_account_id=result.target_account_id,
            updated_rows=result.updated_rows,
            deleted_permissions=result.deleted_permissions,
        )


class InnerEndUserGetOrCreatePayload(BaseModel):
    """Request payload for idempotently resolving or creating an app-scoped end user."""

    tenant_id: UUID
    app_id: UUID
    type: InnerEndUserType = Field(default=InnerEndUserType.BROWSER)
    session_id: str = Field(min_length=1, max_length=255)
    name: str = Field(default="", max_length=255)
    external_user_id: str | None = Field(default=None, max_length=255)
    is_anonymous: bool = Field(default=True)


class InnerEndUserResponse(ResponseModel):
    """Generic response for an end user."""

    id: str
    tenant_id: str
    app_id: str | None
    type: str
    external_user_id: str | None
    name: str | None
    is_anonymous: bool
    session_id: str
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerEndUserRecord) -> InnerEndUserResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            app_id=record.app_id,
            type=record.type,
            external_user_id=record.external_user_id,
            name=record.name,
            is_anonymous=record.is_anonymous,
            session_id=record.session_id,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerEndUserListResponse(ResponseModel):
    """Batch-get response for end users."""

    items: list[InnerEndUserResponse]


class InnerEndUserGetOrCreateResponse(ResponseModel):
    """Response for ``POST /inner/api/v1/end-users:getOrCreate``."""

    end_user: InnerEndUserResponse
    created: bool


class InnerOAuthTokenLookupPayload(BaseModel):
    """Request payload for looking up an active OAuth access token by its hash."""

    token_hash: str = Field(min_length=1, max_length=128, repr=False)


class InnerOAuthAccessTokenResponse(ResponseModel):
    """Read response for an active OAuth access token (never echoes ``token_hash``)."""

    id: str
    subject_email: str
    subject_issuer: str | None
    account_id: str | None
    client_id: str
    device_label: str
    prefix: str
    expires_at: int
    last_used_at: int | None
    created_at: int

    @classmethod
    def from_record(cls, record: InnerOAuthAccessTokenRecord) -> InnerOAuthAccessTokenResponse:
        return cls(
            id=record.id,
            subject_email=record.subject_email,
            subject_issuer=record.subject_issuer,
            account_id=record.account_id,
            client_id=record.client_id,
            device_label=record.device_label,
            prefix=record.prefix,
            expires_at=to_timestamp(record.expires_at),
            last_used_at=_opt_timestamp(record.last_used_at),
            created_at=to_timestamp(record.created_at),
        )


class InnerOAuthTokenRevokeResponse(ResponseModel):
    """Response for CAS OAuth access token revocation."""

    revoked: bool
