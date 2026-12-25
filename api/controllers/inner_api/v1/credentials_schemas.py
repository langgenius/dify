"""Pydantic request payloads and response models for inner API v1 provider and credential endpoints."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from fields.base import ResponseModel
from libs.helper import to_timestamp
from services.credentials.inner_service import (
    InnerBuiltinToolProviderRecord,
    InnerProviderCredentialRecord,
    InnerProviderModelCredentialRecord,
    InnerProviderModelRecord,
    InnerProviderRecord,
)


class InnerProviderType(StrEnum):
    CUSTOM = "custom"
    SYSTEM = "system"


class InnerCredentialSourceType(StrEnum):
    PROVIDER = "provider"
    CUSTOM_MODEL = "custom_model"


class InnerToolCredentialType(StrEnum):
    API_KEY = "api-key"
    OAUTH2 = "oauth2"
    UNAUTHORIZED = "unauthorized"


class InnerBatchUpdateResponse(ResponseModel):
    updated: int


class InnerProviderSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=1000)
    tenant_id: UUID | None = None
    provider_name: str | None = Field(default=None, max_length=255)
    provider_type: InnerProviderType | None = None
    is_valid: bool | None = None
    credential_id: UUID | None = None
    credential_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerProviderCreatePayload(BaseModel):
    tenant_id: UUID
    provider_name: str = Field(min_length=1, max_length=255)
    provider_type: InnerProviderType = InnerProviderType.CUSTOM
    is_valid: bool = True
    credential_id: UUID | None = None


class InnerProviderUpdatePayload(BaseModel):
    provider_type: InnerProviderType | None = None
    is_valid: bool | None = None
    credential_id: UUID | None = None
    clear_credential_id: bool = False


class InnerProviderBatchDeletePayload(BaseModel):
    ids: list[UUID] = Field(default_factory=list, max_length=1000)
    tenant_id: UUID | None = None
    credential_ids: list[UUID] = Field(default_factory=list, max_length=1000)


class InnerProviderResponse(ResponseModel):
    id: str
    tenant_id: str
    provider_name: str
    provider_type: str
    is_valid: bool
    credential_id: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerProviderRecord) -> InnerProviderResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            provider_name=record.provider_name,
            provider_type=record.provider_type,
            is_valid=record.is_valid,
            credential_id=record.credential_id,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerProviderSearchResponse(ResponseModel):
    items: list[InnerProviderResponse]
    total: int | None
    offset: int
    limit: int


class InnerProviderModelSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=1000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    provider_name: str | None = Field(default=None, max_length=255)
    provider_name_icontains: str | None = Field(default=None, max_length=255)
    model_name: str | None = Field(default=None, max_length=255)
    model_name_icontains: str | None = Field(default=None, max_length=255)
    model_type_in: list[str] | None = Field(default=None, max_length=32)
    credential_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    is_valid: bool | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerProviderModelCreatePayload(BaseModel):
    tenant_id: UUID
    provider_name: str = Field(min_length=1, max_length=255)
    model_name: str = Field(min_length=1, max_length=255)
    model_type: str = Field(min_length=1, max_length=40)
    is_valid: bool = True
    credential_id: UUID | None = None


class InnerProviderModelUpdatePayload(BaseModel):
    provider_name: str | None = Field(default=None, min_length=1, max_length=255)
    model_name: str | None = Field(default=None, min_length=1, max_length=255)
    model_type: str | None = Field(default=None, min_length=1, max_length=40)
    is_valid: bool | None = None
    credential_id: UUID | None = None
    clear_credential_id: bool = False


class InnerProviderModelResponse(ResponseModel):
    id: str
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    is_valid: bool
    credential_id: str | None
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerProviderModelRecord) -> InnerProviderModelResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            provider_name=record.provider_name,
            model_name=record.model_name,
            model_type=record.model_type,
            is_valid=record.is_valid,
            credential_id=record.credential_id,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerProviderModelSearchResponse(ResponseModel):
    items: list[InnerProviderModelResponse]
    total: int | None
    offset: int
    limit: int


class InnerProviderCredentialSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    id_not_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    provider_name_in: list[str] | None = Field(default=None, max_length=500)
    provider_name_not_in: list[str] | None = Field(default=None, max_length=500)
    provider_name_icontains: str | None = Field(default=None, max_length=255)
    credential_name_in: list[str] | None = Field(default=None, max_length=500)
    credential_name_icontains: str | None = Field(default=None, max_length=255)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerProviderCredentialCreatePayload(BaseModel):
    id: UUID | None = None
    tenant_id: UUID
    provider_name: str = Field(min_length=1, max_length=255)
    credential_name: str = Field(min_length=1, max_length=255)
    encrypted_config: str = Field(repr=False)


class InnerProviderCredentialBatchCreatePayload(BaseModel):
    items: list[InnerProviderCredentialCreatePayload] = Field(default_factory=list, max_length=500)


class InnerProviderCredentialUpdatePayload(BaseModel):
    credential_name: str | None = Field(default=None, min_length=1, max_length=255)
    encrypted_config: str | None = Field(default=None, repr=False)
    expected_tenant_id: UUID | None = None


class InnerScopedBatchDeletePayload(BaseModel):
    ids: list[UUID] = Field(default_factory=list, max_length=1000)
    tenant_id: UUID | None = None


class InnerProviderCredentialResponse(ResponseModel):
    id: str
    tenant_id: str
    provider_name: str
    credential_name: str
    encrypted_config: str
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerProviderCredentialRecord) -> InnerProviderCredentialResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            provider_name=record.provider_name,
            credential_name=record.credential_name,
            encrypted_config=record.encrypted_config,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerProviderCredentialSearchResponse(ResponseModel):
    items: list[InnerProviderCredentialResponse]
    total: int | None
    offset: int
    limit: int


class InnerProviderCredentialListResponse(ResponseModel):
    items: list[InnerProviderCredentialResponse]


class InnerProviderModelCredentialSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    id_not_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    provider_name_in: list[str] | None = Field(default=None, max_length=500)
    provider_name_not_in: list[str] | None = Field(default=None, max_length=500)
    model_name_in: list[str] | None = Field(default=None, max_length=500)
    model_type_in: list[str] | None = Field(default=None, max_length=32)
    credential_name_icontains: str | None = Field(default=None, max_length=255)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerProviderModelCredentialCreatePayload(BaseModel):
    id: UUID | None = None
    tenant_id: UUID
    provider_name: str = Field(min_length=1, max_length=255)
    model_name: str = Field(min_length=1, max_length=255)
    model_type: str = Field(min_length=1, max_length=40)
    credential_name: str = Field(min_length=1, max_length=255)
    encrypted_config: str = Field(repr=False)


class InnerProviderModelCredentialBatchCreatePayload(BaseModel):
    items: list[InnerProviderModelCredentialCreatePayload] = Field(default_factory=list, max_length=500)


class InnerProviderModelCredentialUpdatePayload(BaseModel):
    provider_name: str | None = Field(default=None, min_length=1, max_length=255)
    model_name: str | None = Field(default=None, min_length=1, max_length=255)
    model_type: str | None = Field(default=None, min_length=1, max_length=40)
    credential_name: str | None = Field(default=None, min_length=1, max_length=255)
    encrypted_config: str | None = Field(default=None, repr=False)
    expected_tenant_id: UUID | None = None


class InnerProviderModelCredentialResponse(ResponseModel):
    id: str
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    credential_name: str
    encrypted_config: str
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerProviderModelCredentialRecord) -> InnerProviderModelCredentialResponse:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            provider_name=record.provider_name,
            model_name=record.model_name,
            model_type=record.model_type,
            credential_name=record.credential_name,
            encrypted_config=record.encrypted_config,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerProviderModelCredentialSearchResponse(ResponseModel):
    items: list[InnerProviderModelCredentialResponse]
    total: int | None
    offset: int
    limit: int


class InnerProviderModelCredentialListResponse(ResponseModel):
    items: list[InnerProviderModelCredentialResponse]


class InnerLoadBalancingUpdateByCredentialPayload(BaseModel):
    credential_id: UUID
    credential_source_type: InnerCredentialSourceType
    encrypted_config: str = Field(repr=False)
    name: str = Field(min_length=1, max_length=255)


class InnerLoadBalancingBatchDeletePayload(BaseModel):
    credential_ids: list[UUID] = Field(min_length=1, max_length=1000)
    credential_source_type: InnerCredentialSourceType


class InnerBuiltinToolProviderSearchPayload(BaseModel):
    id_in: list[UUID] | None = Field(default=None, max_length=50000)
    id_not_in: list[UUID] | None = Field(default=None, max_length=50000)
    tenant_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    user_id_in: list[UUID] | None = Field(default=None, max_length=1000)
    provider_in: list[str] | None = Field(default=None, max_length=500)
    provider_not_in: list[str] | None = Field(default=None, max_length=500)
    credential_type_in: list[InnerToolCredentialType] | None = None
    name_icontains: str | None = Field(default=None, max_length=255)
    is_default: bool | None = None
    expires_at_gt: int | None = None
    expires_at_lt: int | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)
    include_count: bool = True


class InnerBuiltinToolProviderCreatePayload(BaseModel):
    id: UUID | None = None
    name: str = Field(min_length=1, max_length=256)
    tenant_id: UUID
    user_id: UUID
    provider: str = Field(min_length=1, max_length=256)
    encrypted_credentials: str | None = Field(default=None, repr=False)
    is_default: bool = False
    credential_type: InnerToolCredentialType = InnerToolCredentialType.API_KEY
    expires_at: int = -1


class InnerBuiltinToolProviderBatchCreatePayload(BaseModel):
    items: list[InnerBuiltinToolProviderCreatePayload] = Field(default_factory=list, max_length=500)


class InnerBuiltinToolProviderUpdatePayload(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    encrypted_credentials: str | None = Field(default=None, repr=False)
    is_default: bool | None = None
    credential_type: InnerToolCredentialType | None = None
    expires_at: int | None = None


class InnerBuiltinToolProviderResponse(ResponseModel):
    id: str
    name: str
    tenant_id: str | None
    user_id: str
    provider: str
    encrypted_credentials: str | None
    is_default: bool
    credential_type: str
    expires_at: int
    created_at: int
    updated_at: int

    @classmethod
    def from_record(cls, record: InnerBuiltinToolProviderRecord) -> InnerBuiltinToolProviderResponse:
        return cls(
            id=record.id,
            name=record.name,
            tenant_id=record.tenant_id,
            user_id=record.user_id,
            provider=record.provider,
            encrypted_credentials=record.encrypted_credentials,
            is_default=record.is_default,
            credential_type=record.credential_type,
            expires_at=record.expires_at,
            created_at=to_timestamp(record.created_at),
            updated_at=to_timestamp(record.updated_at),
        )


class InnerBuiltinToolProviderSearchResponse(ResponseModel):
    items: list[InnerBuiltinToolProviderResponse]
    total: int | None
    offset: int
    limit: int


class InnerBuiltinToolProviderListResponse(ResponseModel):
    items: list[InnerBuiltinToolProviderResponse]
