"""Generic inner API read/write service and contracts for model providers and credentials.

Invariants:
    - All batch-delete operations require at least one constraining scope key so an
      omitted filter can never wipe a table.
    - ``set_default_tool_provider`` locks all rows for the same ``(tenant_id, provider)``
      in one transaction and only allows ``api-key`` credentials to become default.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from services.inner_query_types import PageResult


class InnerCredentialError(Exception):
    """Base application error for inner provider and credential operations."""


class InnerCredentialNotFoundError(InnerCredentialError):
    """Raised when a target provider or credential record does not exist."""


class InnerCredentialValidationError(InnerCredentialError):
    """Raised when a request violates safety or domain invariants."""


class InnerCredentialConflictError(InnerCredentialError):
    """Raised when a create or update violates a unique constraint."""


class InnerCredentialCacheInvalidator(Protocol):
    """Best-effort cache invalidation port invoked after provider/credential mutations commit."""

    def invalidate_provider_config(self, tenant_ids: Sequence[str]) -> None: ...

    def invalidate_provider_credentials(self, entries: Sequence[tuple[str, str]]) -> None: ...

    def invalidate_model_credentials(self, entries: Sequence[tuple[str, str]]) -> None: ...

    def invalidate_load_balancing_credentials(self, entries: Sequence[tuple[str, str]]) -> None: ...

    def invalidate_tool_credentials(self, entries: Sequence[tuple[str, str, str]]) -> None: ...


@dataclass(frozen=True, slots=True)
class InnerProviderRecord:
    id: str
    tenant_id: str
    provider_name: str
    provider_type: str
    is_valid: bool
    credential_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerProviderSearchParams:
    id_in: tuple[str, ...] | None = None
    tenant_id: str | None = None
    provider_name: str | None = None
    provider_type: str | None = None
    is_valid: bool | None = None
    credential_id: str | None = None
    credential_id_in: tuple[str, ...] | None = None
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerProviderCreateInput:
    tenant_id: str
    provider_name: str
    provider_type: str = "custom"
    is_valid: bool = True
    credential_id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerProviderUpdateInput:
    provider_type: str | None = None
    is_valid: bool | None = None
    credential_id: str | None = None
    clear_credential_id: bool = False


@dataclass(frozen=True, slots=True)
class InnerProviderModelRecord:
    id: str
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    is_valid: bool
    credential_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerProviderModelSearchParams:
    id_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    provider_name: str | None = None
    provider_name_icontains: str | None = None
    model_name: str | None = None
    model_name_icontains: str | None = None
    model_type_in: tuple[str, ...] | None = None
    credential_id_in: tuple[str, ...] | None = None
    is_valid: bool | None = None
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerProviderModelCreateInput:
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    is_valid: bool = True
    credential_id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerProviderModelUpdateInput:
    provider_name: str | None = None
    model_name: str | None = None
    model_type: str | None = None
    is_valid: bool | None = None
    credential_id: str | None = None
    clear_credential_id: bool = False


@dataclass(frozen=True, slots=True)
class InnerProviderCredentialRecord:
    id: str
    tenant_id: str
    provider_name: str
    credential_name: str
    encrypted_config: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerProviderCredentialSearchParams:
    id_in: tuple[str, ...] | None = None
    id_not_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    provider_name_in: tuple[str, ...] | None = None
    provider_name_not_in: tuple[str, ...] | None = None
    provider_name_icontains: str | None = None
    credential_name_in: tuple[str, ...] | None = None
    credential_name_icontains: str | None = None
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerProviderCredentialCreateInput:
    tenant_id: str
    provider_name: str
    credential_name: str
    encrypted_config: str
    id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerProviderCredentialUpdateInput:
    credential_name: str | None = None
    encrypted_config: str | None = None
    expected_tenant_id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerProviderModelCredentialRecord:
    id: str
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    credential_name: str
    encrypted_config: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerProviderModelCredentialSearchParams:
    id_in: tuple[str, ...] | None = None
    id_not_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    provider_name_in: tuple[str, ...] | None = None
    provider_name_not_in: tuple[str, ...] | None = None
    model_name_in: tuple[str, ...] | None = None
    model_type_in: tuple[str, ...] | None = None
    credential_name_icontains: str | None = None
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerProviderModelCredentialCreateInput:
    tenant_id: str
    provider_name: str
    model_name: str
    model_type: str
    credential_name: str
    encrypted_config: str
    id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerProviderModelCredentialUpdateInput:
    provider_name: str | None = None
    model_name: str | None = None
    model_type: str | None = None
    credential_name: str | None = None
    encrypted_config: str | None = None
    expected_tenant_id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerLoadBalancingUpdateByCredentialInput:
    credential_id: str
    credential_source_type: str
    encrypted_config: str
    name: str


@dataclass(frozen=True, slots=True)
class InnerBuiltinToolProviderRecord:
    id: str
    name: str
    tenant_id: str | None
    user_id: str
    provider: str
    encrypted_credentials: str | None
    is_default: bool
    credential_type: str
    expires_at: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerBuiltinToolProviderSearchParams:
    id_in: tuple[str, ...] | None = None
    id_not_in: tuple[str, ...] | None = None
    tenant_id_in: tuple[str, ...] | None = None
    user_id_in: tuple[str, ...] | None = None
    provider_in: tuple[str, ...] | None = None
    provider_not_in: tuple[str, ...] | None = None
    credential_type_in: tuple[str, ...] | None = None
    name_icontains: str | None = None
    is_default: bool | None = None
    expires_at_gt: int | None = None
    expires_at_lt: int | None = None
    offset: int = 0
    limit: int = 100
    include_count: bool = True


@dataclass(frozen=True, slots=True)
class InnerBuiltinToolProviderCreateInput:
    name: str
    tenant_id: str
    user_id: str
    provider: str
    encrypted_credentials: str | None = None
    is_default: bool = False
    credential_type: str = "api-key"
    expires_at: int = -1
    id: str | None = None


@dataclass(frozen=True, slots=True)
class InnerBuiltinToolProviderUpdateInput:
    name: str | None = None
    encrypted_credentials: str | None = None
    is_default: bool | None = None
    credential_type: str | None = None
    expires_at: int | None = None


class InnerCredentialRepository(Protocol):
    """Persistence port for generic inner provider and credential operations."""

    def search_providers(self, params: InnerProviderSearchParams) -> PageResult[InnerProviderRecord]: ...

    def create_provider(self, data: InnerProviderCreateInput) -> InnerProviderRecord: ...

    def update_provider(self, provider_id: str, data: InnerProviderUpdateInput) -> InnerProviderRecord: ...

    def delete_provider(self, provider_id: str) -> None: ...

    def batch_delete_providers(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int: ...

    def search_provider_models(
        self, params: InnerProviderModelSearchParams
    ) -> PageResult[InnerProviderModelRecord]: ...

    def create_provider_model(self, data: InnerProviderModelCreateInput) -> InnerProviderModelRecord: ...

    def update_provider_model(
        self, provider_model_id: str, data: InnerProviderModelUpdateInput
    ) -> InnerProviderModelRecord: ...

    def delete_provider_model(self, provider_model_id: str) -> None: ...

    def batch_delete_provider_models(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int: ...

    def search_provider_credentials(
        self, params: InnerProviderCredentialSearchParams
    ) -> PageResult[InnerProviderCredentialRecord]: ...

    def get_provider_credential(self, credential_id: str) -> InnerProviderCredentialRecord | None: ...

    def create_provider_credential(self, data: InnerProviderCredentialCreateInput) -> InnerProviderCredentialRecord: ...

    def batch_create_provider_credentials(
        self, items: Sequence[InnerProviderCredentialCreateInput]
    ) -> tuple[InnerProviderCredentialRecord, ...]: ...

    def update_provider_credential(
        self, credential_id: str, data: InnerProviderCredentialUpdateInput
    ) -> InnerProviderCredentialRecord: ...

    def delete_provider_credential(self, credential_id: str) -> None: ...

    def batch_delete_provider_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int: ...

    def search_provider_model_credentials(
        self, params: InnerProviderModelCredentialSearchParams
    ) -> PageResult[InnerProviderModelCredentialRecord]: ...

    def get_provider_model_credential(self, credential_id: str) -> InnerProviderModelCredentialRecord | None: ...

    def create_provider_model_credential(
        self, data: InnerProviderModelCredentialCreateInput
    ) -> InnerProviderModelCredentialRecord: ...

    def batch_create_provider_model_credentials(
        self, items: Sequence[InnerProviderModelCredentialCreateInput]
    ) -> tuple[InnerProviderModelCredentialRecord, ...]: ...

    def update_provider_model_credential(
        self, credential_id: str, data: InnerProviderModelCredentialUpdateInput
    ) -> InnerProviderModelCredentialRecord: ...

    def delete_provider_model_credential(self, credential_id: str) -> None: ...

    def batch_delete_provider_model_credentials(
        self, *, ids: Sequence[str] = (), tenant_id: str | None = None
    ) -> int: ...

    def update_load_balancing_by_credential(self, data: InnerLoadBalancingUpdateByCredentialInput) -> int: ...

    def batch_delete_load_balancing_by_credentials(
        self, *, credential_ids: Sequence[str], credential_source_type: str
    ) -> int: ...

    def search_tool_providers(
        self, params: InnerBuiltinToolProviderSearchParams
    ) -> PageResult[InnerBuiltinToolProviderRecord]: ...

    def get_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord | None: ...

    def create_tool_provider(self, data: InnerBuiltinToolProviderCreateInput) -> InnerBuiltinToolProviderRecord: ...

    def batch_create_tool_providers(
        self, items: Sequence[InnerBuiltinToolProviderCreateInput]
    ) -> tuple[InnerBuiltinToolProviderRecord, ...]: ...

    def update_tool_provider(
        self, provider_id: str, data: InnerBuiltinToolProviderUpdateInput
    ) -> InnerBuiltinToolProviderRecord: ...

    def delete_tool_provider(self, provider_id: str) -> None: ...

    def batch_delete_tool_providers(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int: ...

    def set_default_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord: ...


class InnerCredentialService:
    """Thin application service for generic inner provider and credential operations."""

    def __init__(self, *, repository: InnerCredentialRepository) -> None:
        self._repository = repository

    def search_providers(self, params: InnerProviderSearchParams) -> PageResult[InnerProviderRecord]:
        return self._repository.search_providers(params)

    def create_provider(self, data: InnerProviderCreateInput) -> InnerProviderRecord:
        return self._repository.create_provider(data)

    def update_provider(self, provider_id: str, data: InnerProviderUpdateInput) -> InnerProviderRecord:
        return self._repository.update_provider(provider_id, data)

    def delete_provider(self, provider_id: str) -> None:
        self._repository.delete_provider(provider_id)

    def batch_delete_providers(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        if not ids and tenant_id is None and not credential_ids:
            raise InnerCredentialValidationError("at least one of ids, tenant_id, or credential_ids is required")
        return self._repository.batch_delete_providers(ids=ids, tenant_id=tenant_id, credential_ids=credential_ids)

    def search_provider_models(self, params: InnerProviderModelSearchParams) -> PageResult[InnerProviderModelRecord]:
        return self._repository.search_provider_models(params)

    def create_provider_model(self, data: InnerProviderModelCreateInput) -> InnerProviderModelRecord:
        return self._repository.create_provider_model(data)

    def update_provider_model(
        self, provider_model_id: str, data: InnerProviderModelUpdateInput
    ) -> InnerProviderModelRecord:
        return self._repository.update_provider_model(provider_model_id, data)

    def delete_provider_model(self, provider_model_id: str) -> None:
        self._repository.delete_provider_model(provider_model_id)

    def batch_delete_provider_models(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        if not ids and tenant_id is None and not credential_ids:
            raise InnerCredentialValidationError("at least one of ids, tenant_id, or credential_ids is required")
        return self._repository.batch_delete_provider_models(
            ids=ids, tenant_id=tenant_id, credential_ids=credential_ids
        )

    def search_provider_credentials(
        self, params: InnerProviderCredentialSearchParams
    ) -> PageResult[InnerProviderCredentialRecord]:
        return self._repository.search_provider_credentials(params)

    def get_provider_credential(self, credential_id: str) -> InnerProviderCredentialRecord | None:
        return self._repository.get_provider_credential(credential_id)

    def create_provider_credential(self, data: InnerProviderCredentialCreateInput) -> InnerProviderCredentialRecord:
        return self._repository.create_provider_credential(data)

    def batch_create_provider_credentials(
        self, items: Sequence[InnerProviderCredentialCreateInput]
    ) -> tuple[InnerProviderCredentialRecord, ...]:
        if not items:
            return ()
        return self._repository.batch_create_provider_credentials(items)

    def update_provider_credential(
        self, credential_id: str, data: InnerProviderCredentialUpdateInput
    ) -> InnerProviderCredentialRecord:
        return self._repository.update_provider_credential(credential_id, data)

    def delete_provider_credential(self, credential_id: str) -> None:
        self._repository.delete_provider_credential(credential_id)

    def batch_delete_provider_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        return self._repository.batch_delete_provider_credentials(ids=ids, tenant_id=tenant_id)

    def search_provider_model_credentials(
        self, params: InnerProviderModelCredentialSearchParams
    ) -> PageResult[InnerProviderModelCredentialRecord]:
        return self._repository.search_provider_model_credentials(params)

    def get_provider_model_credential(self, credential_id: str) -> InnerProviderModelCredentialRecord | None:
        return self._repository.get_provider_model_credential(credential_id)

    def create_provider_model_credential(
        self, data: InnerProviderModelCredentialCreateInput
    ) -> InnerProviderModelCredentialRecord:
        return self._repository.create_provider_model_credential(data)

    def batch_create_provider_model_credentials(
        self, items: Sequence[InnerProviderModelCredentialCreateInput]
    ) -> tuple[InnerProviderModelCredentialRecord, ...]:
        if not items:
            return ()
        return self._repository.batch_create_provider_model_credentials(items)

    def update_provider_model_credential(
        self, credential_id: str, data: InnerProviderModelCredentialUpdateInput
    ) -> InnerProviderModelCredentialRecord:
        return self._repository.update_provider_model_credential(credential_id, data)

    def delete_provider_model_credential(self, credential_id: str) -> None:
        self._repository.delete_provider_model_credential(credential_id)

    def batch_delete_provider_model_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        return self._repository.batch_delete_provider_model_credentials(ids=ids, tenant_id=tenant_id)

    def update_load_balancing_by_credential(self, data: InnerLoadBalancingUpdateByCredentialInput) -> int:
        return self._repository.update_load_balancing_by_credential(data)

    def batch_delete_load_balancing_by_credentials(
        self, *, credential_ids: Sequence[str], credential_source_type: str
    ) -> int:
        if not credential_ids:
            return 0
        return self._repository.batch_delete_load_balancing_by_credentials(
            credential_ids=credential_ids,
            credential_source_type=credential_source_type,
        )

    def search_tool_providers(
        self, params: InnerBuiltinToolProviderSearchParams
    ) -> PageResult[InnerBuiltinToolProviderRecord]:
        return self._repository.search_tool_providers(params)

    def get_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord | None:
        return self._repository.get_tool_provider(provider_id)

    def create_tool_provider(self, data: InnerBuiltinToolProviderCreateInput) -> InnerBuiltinToolProviderRecord:
        return self._repository.create_tool_provider(data)

    def batch_create_tool_providers(
        self, items: Sequence[InnerBuiltinToolProviderCreateInput]
    ) -> tuple[InnerBuiltinToolProviderRecord, ...]:
        if not items:
            return ()
        return self._repository.batch_create_tool_providers(items)

    def update_tool_provider(
        self, provider_id: str, data: InnerBuiltinToolProviderUpdateInput
    ) -> InnerBuiltinToolProviderRecord:
        return self._repository.update_tool_provider(provider_id, data)

    def delete_tool_provider(self, provider_id: str) -> None:
        self._repository.delete_tool_provider(provider_id)

    def batch_delete_tool_providers(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        return self._repository.batch_delete_tool_providers(ids=ids, tenant_id=tenant_id)

    def set_default_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord:
        """Atomically promote an ``api-key`` tool credential to default within its tenant+provider."""
        return self._repository.set_default_tool_provider(provider_id)
