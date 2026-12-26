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

    def delete_provider(self, provider_id: str) -> tuple[str, str]: ...

    def batch_delete_providers(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> tuple[int, tuple[tuple[str, str], ...]]: ...

    def search_provider_models(
        self, params: InnerProviderModelSearchParams
    ) -> PageResult[InnerProviderModelRecord]: ...

    def create_provider_model(self, data: InnerProviderModelCreateInput) -> InnerProviderModelRecord: ...

    def update_provider_model(
        self, provider_model_id: str, data: InnerProviderModelUpdateInput
    ) -> InnerProviderModelRecord: ...

    def delete_provider_model(self, provider_model_id: str) -> tuple[str, str]: ...

    def batch_delete_provider_models(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> tuple[int, tuple[tuple[str, str], ...]]: ...

    def search_provider_credentials(
        self, params: InnerProviderCredentialSearchParams
    ) -> PageResult[InnerProviderCredentialRecord]: ...

    def get_provider_credential(self, credential_id: str) -> InnerProviderCredentialRecord | None: ...

    def create_provider_credential(
        self, data: InnerProviderCredentialCreateInput
    ) -> tuple[InnerProviderCredentialRecord, tuple[tuple[str, str], ...]]: ...

    def batch_create_provider_credentials(
        self, items: Sequence[InnerProviderCredentialCreateInput]
    ) -> tuple[tuple[InnerProviderCredentialRecord, ...], tuple[tuple[str, str], ...]]: ...

    def update_provider_credential(
        self, credential_id: str, data: InnerProviderCredentialUpdateInput
    ) -> tuple[InnerProviderCredentialRecord, tuple[tuple[str, str], ...]]: ...

    def delete_provider_credential(self, credential_id: str) -> tuple[str, tuple[tuple[str, str], ...]]: ...

    def batch_delete_provider_credentials(
        self, *, ids: Sequence[str] = (), tenant_id: str | None = None
    ) -> tuple[int, tuple[str, ...], tuple[tuple[str, str], ...]]: ...

    def search_provider_model_credentials(
        self, params: InnerProviderModelCredentialSearchParams
    ) -> PageResult[InnerProviderModelCredentialRecord]: ...

    def get_provider_model_credential(self, credential_id: str) -> InnerProviderModelCredentialRecord | None: ...

    def create_provider_model_credential(
        self, data: InnerProviderModelCredentialCreateInput
    ) -> tuple[InnerProviderModelCredentialRecord, tuple[tuple[str, str], ...]]: ...

    def batch_create_provider_model_credentials(
        self, items: Sequence[InnerProviderModelCredentialCreateInput]
    ) -> tuple[tuple[InnerProviderModelCredentialRecord, ...], tuple[tuple[str, str], ...]]: ...

    def update_provider_model_credential(
        self, credential_id: str, data: InnerProviderModelCredentialUpdateInput
    ) -> tuple[InnerProviderModelCredentialRecord, tuple[tuple[str, str], ...]]: ...

    def delete_provider_model_credential(self, credential_id: str) -> tuple[str, tuple[tuple[str, str], ...]]: ...

    def batch_delete_provider_model_credentials(
        self, *, ids: Sequence[str] = (), tenant_id: str | None = None
    ) -> tuple[int, tuple[str, ...], tuple[tuple[str, str], ...]]: ...

    def update_load_balancing_by_credential(
        self, data: InnerLoadBalancingUpdateByCredentialInput
    ) -> tuple[int, tuple[tuple[str, str], ...]]: ...

    def batch_delete_load_balancing_by_credentials(
        self, *, credential_ids: Sequence[str], credential_source_type: str
    ) -> tuple[int, tuple[tuple[str, str], ...]]: ...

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

    def delete_tool_provider(self, provider_id: str) -> tuple[str, str, str] | None: ...

    def batch_delete_tool_providers(
        self, *, ids: Sequence[str] = (), tenant_id: str | None = None
    ) -> tuple[int, tuple[tuple[str, str, str], ...]]: ...

    def set_default_tool_provider(
        self, provider_id: str
    ) -> tuple[InnerBuiltinToolProviderRecord, tuple[tuple[str, str, str], ...]]: ...


class InnerCredentialService:
    """Thin application service for generic inner provider and credential operations."""

    def __init__(
        self,
        *,
        repository: InnerCredentialRepository,
        cache_invalidator: InnerCredentialCacheInvalidator | None = None,
    ) -> None:
        self._repository = repository
        self._cache = cache_invalidator

    def _invalidate_provider_config(self, tenant_ids: Sequence[str]) -> None:
        if self._cache is not None and tenant_ids:
            self._cache.invalidate_provider_config(tenant_ids)

    def _invalidate_provider_creds(self, entries: Sequence[tuple[str, str]]) -> None:
        if self._cache is not None and entries:
            self._cache.invalidate_provider_config([t for t, _ in entries])
            self._cache.invalidate_provider_credentials(entries)

    def _invalidate_model_creds(self, entries: Sequence[tuple[str, str]]) -> None:
        if self._cache is not None and entries:
            self._cache.invalidate_provider_config([t for t, _ in entries])
            self._cache.invalidate_model_credentials(entries)

    def _invalidate_lb_creds(self, entries: Sequence[tuple[str, str]]) -> None:
        if self._cache is not None and entries:
            self._cache.invalidate_provider_config([t for t, _ in entries])
            self._cache.invalidate_load_balancing_credentials(entries)

    def _invalidate_tool_creds(self, entries: Sequence[tuple[str, str, str]]) -> None:
        if self._cache is not None and entries:
            self._cache.invalidate_tool_credentials(entries)

    def search_providers(self, params: InnerProviderSearchParams) -> PageResult[InnerProviderRecord]:
        return self._repository.search_providers(params)

    def create_provider(self, data: InnerProviderCreateInput) -> InnerProviderRecord:
        record = self._repository.create_provider(data)
        self._invalidate_provider_creds(((record.tenant_id, record.id),))
        return record

    def update_provider(self, provider_id: str, data: InnerProviderUpdateInput) -> InnerProviderRecord:
        record = self._repository.update_provider(provider_id, data)
        self._invalidate_provider_creds(((record.tenant_id, record.id),))
        return record

    def delete_provider(self, provider_id: str) -> None:
        entry = self._repository.delete_provider(provider_id)
        self._invalidate_provider_creds((entry,))

    def batch_delete_providers(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        if not ids and tenant_id is None and not credential_ids:
            raise InnerCredentialValidationError("at least one of ids, tenant_id, or credential_ids is required")
        deleted, entries = self._repository.batch_delete_providers(
            ids=ids, tenant_id=tenant_id, credential_ids=credential_ids
        )
        if deleted > 0:
            self._invalidate_provider_creds(entries)
        return deleted

    def search_provider_models(self, params: InnerProviderModelSearchParams) -> PageResult[InnerProviderModelRecord]:
        return self._repository.search_provider_models(params)

    def create_provider_model(self, data: InnerProviderModelCreateInput) -> InnerProviderModelRecord:
        record = self._repository.create_provider_model(data)
        self._invalidate_model_creds(((record.tenant_id, record.id),))
        return record

    def update_provider_model(
        self, provider_model_id: str, data: InnerProviderModelUpdateInput
    ) -> InnerProviderModelRecord:
        record = self._repository.update_provider_model(provider_model_id, data)
        self._invalidate_model_creds(((record.tenant_id, record.id),))
        return record

    def delete_provider_model(self, provider_model_id: str) -> None:
        entry = self._repository.delete_provider_model(provider_model_id)
        self._invalidate_model_creds((entry,))

    def batch_delete_provider_models(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        if not ids and tenant_id is None and not credential_ids:
            raise InnerCredentialValidationError("at least one of ids, tenant_id, or credential_ids is required")
        deleted, entries = self._repository.batch_delete_provider_models(
            ids=ids, tenant_id=tenant_id, credential_ids=credential_ids
        )
        if deleted > 0:
            self._invalidate_model_creds(entries)
        return deleted

    def search_provider_credentials(
        self, params: InnerProviderCredentialSearchParams
    ) -> PageResult[InnerProviderCredentialRecord]:
        return self._repository.search_provider_credentials(params)

    def get_provider_credential(self, credential_id: str) -> InnerProviderCredentialRecord | None:
        return self._repository.get_provider_credential(credential_id)

    def create_provider_credential(self, data: InnerProviderCredentialCreateInput) -> InnerProviderCredentialRecord:
        record, provider_entries = self._repository.create_provider_credential(data)
        self._invalidate_provider_config((record.tenant_id,))
        self._invalidate_provider_creds(provider_entries)
        return record

    def batch_create_provider_credentials(
        self, items: Sequence[InnerProviderCredentialCreateInput]
    ) -> tuple[InnerProviderCredentialRecord, ...]:
        if not items:
            return ()
        records, provider_entries = self._repository.batch_create_provider_credentials(items)
        self._invalidate_provider_config([r.tenant_id for r in records])
        self._invalidate_provider_creds(provider_entries)
        return records

    def update_provider_credential(
        self, credential_id: str, data: InnerProviderCredentialUpdateInput
    ) -> InnerProviderCredentialRecord:
        record, provider_entries = self._repository.update_provider_credential(credential_id, data)
        self._invalidate_provider_config((record.tenant_id,))
        self._invalidate_provider_creds(provider_entries)
        return record

    def delete_provider_credential(self, credential_id: str) -> None:
        tenant_id, provider_entries = self._repository.delete_provider_credential(credential_id)
        self._invalidate_provider_config((tenant_id,))
        self._invalidate_provider_creds(provider_entries)

    def batch_delete_provider_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        deleted, tenant_ids, provider_entries = self._repository.batch_delete_provider_credentials(
            ids=ids, tenant_id=tenant_id
        )
        if deleted > 0:
            self._invalidate_provider_config(tenant_ids)
            self._invalidate_provider_creds(provider_entries)
        return deleted

    def search_provider_model_credentials(
        self, params: InnerProviderModelCredentialSearchParams
    ) -> PageResult[InnerProviderModelCredentialRecord]:
        return self._repository.search_provider_model_credentials(params)

    def get_provider_model_credential(self, credential_id: str) -> InnerProviderModelCredentialRecord | None:
        return self._repository.get_provider_model_credential(credential_id)

    def create_provider_model_credential(
        self, data: InnerProviderModelCredentialCreateInput
    ) -> InnerProviderModelCredentialRecord:
        record, model_entries = self._repository.create_provider_model_credential(data)
        self._invalidate_provider_config((record.tenant_id,))
        self._invalidate_model_creds(model_entries)
        return record

    def batch_create_provider_model_credentials(
        self, items: Sequence[InnerProviderModelCredentialCreateInput]
    ) -> tuple[InnerProviderModelCredentialRecord, ...]:
        if not items:
            return ()
        records, model_entries = self._repository.batch_create_provider_model_credentials(items)
        self._invalidate_provider_config([r.tenant_id for r in records])
        self._invalidate_model_creds(model_entries)
        return records

    def update_provider_model_credential(
        self, credential_id: str, data: InnerProviderModelCredentialUpdateInput
    ) -> InnerProviderModelCredentialRecord:
        record, model_entries = self._repository.update_provider_model_credential(credential_id, data)
        self._invalidate_provider_config((record.tenant_id,))
        self._invalidate_model_creds(model_entries)
        return record

    def delete_provider_model_credential(self, credential_id: str) -> None:
        tenant_id, model_entries = self._repository.delete_provider_model_credential(credential_id)
        self._invalidate_provider_config((tenant_id,))
        self._invalidate_model_creds(model_entries)

    def batch_delete_provider_model_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        deleted, tenant_ids, model_entries = self._repository.batch_delete_provider_model_credentials(
            ids=ids, tenant_id=tenant_id
        )
        if deleted > 0:
            self._invalidate_provider_config(tenant_ids)
            self._invalidate_model_creds(model_entries)
        return deleted

    def update_load_balancing_by_credential(self, data: InnerLoadBalancingUpdateByCredentialInput) -> int:
        updated, entries = self._repository.update_load_balancing_by_credential(data)
        if updated > 0:
            self._invalidate_lb_creds(entries)
        return updated

    def batch_delete_load_balancing_by_credentials(
        self, *, credential_ids: Sequence[str], credential_source_type: str
    ) -> int:
        if not credential_ids:
            return 0
        deleted, entries = self._repository.batch_delete_load_balancing_by_credentials(
            credential_ids=credential_ids,
            credential_source_type=credential_source_type,
        )
        if deleted > 0:
            self._invalidate_lb_creds(entries)
        return deleted

    def search_tool_providers(
        self, params: InnerBuiltinToolProviderSearchParams
    ) -> PageResult[InnerBuiltinToolProviderRecord]:
        return self._repository.search_tool_providers(params)

    def get_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord | None:
        return self._repository.get_tool_provider(provider_id)

    def create_tool_provider(self, data: InnerBuiltinToolProviderCreateInput) -> InnerBuiltinToolProviderRecord:
        record = self._repository.create_tool_provider(data)
        if record.tenant_id is not None:
            self._invalidate_tool_creds(((record.tenant_id, record.provider, record.id),))
        return record

    def batch_create_tool_providers(
        self, items: Sequence[InnerBuiltinToolProviderCreateInput]
    ) -> tuple[InnerBuiltinToolProviderRecord, ...]:
        if not items:
            return ()
        records = self._repository.batch_create_tool_providers(items)
        self._invalidate_tool_creds([(r.tenant_id, r.provider, r.id) for r in records if r.tenant_id is not None])
        return records

    def update_tool_provider(
        self, provider_id: str, data: InnerBuiltinToolProviderUpdateInput
    ) -> InnerBuiltinToolProviderRecord:
        record = self._repository.update_tool_provider(provider_id, data)
        if record.tenant_id is not None:
            self._invalidate_tool_creds(((record.tenant_id, record.provider, record.id),))
        return record

    def delete_tool_provider(self, provider_id: str) -> None:
        entry = self._repository.delete_tool_provider(provider_id)
        if entry is not None:
            self._invalidate_tool_creds((entry,))

    def batch_delete_tool_providers(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        if not ids and tenant_id is None:
            raise InnerCredentialValidationError("at least one of ids or tenant_id is required")
        deleted, entries = self._repository.batch_delete_tool_providers(ids=ids, tenant_id=tenant_id)
        if deleted > 0:
            self._invalidate_tool_creds(entries)
        return deleted

    def set_default_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord:
        """Atomically promote an ``api-key`` tool credential to default within its tenant+provider."""
        record, entries = self._repository.set_default_tool_provider(provider_id)
        self._invalidate_tool_creds(entries)
        return record
