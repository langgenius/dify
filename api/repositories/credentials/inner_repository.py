"""SQLAlchemy inner repository for model providers and credentials (parallel to query_repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from graphon.model_runtime.entities.model_entities import ModelType
from models.enums import CredentialSourceType
from models.provider import (
    LoadBalancingModelConfig,
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderModelCredential,
    ProviderType,
)
from models.tools import BuiltinToolProvider, CredentialType
from repositories.inner_query_helpers import chunked_in, chunked_not_in, icontains
from services.credentials.inner_service import (
    InnerBuiltinToolProviderCreateInput,
    InnerBuiltinToolProviderRecord,
    InnerBuiltinToolProviderSearchParams,
    InnerBuiltinToolProviderUpdateInput,
    InnerCredentialCacheInvalidator,
    InnerCredentialConflictError,
    InnerCredentialNotFoundError,
    InnerCredentialValidationError,
    InnerLoadBalancingUpdateByCredentialInput,
    InnerProviderCreateInput,
    InnerProviderCredentialCreateInput,
    InnerProviderCredentialRecord,
    InnerProviderCredentialSearchParams,
    InnerProviderCredentialUpdateInput,
    InnerProviderModelCreateInput,
    InnerProviderModelCredentialCreateInput,
    InnerProviderModelCredentialRecord,
    InnerProviderModelCredentialSearchParams,
    InnerProviderModelCredentialUpdateInput,
    InnerProviderModelRecord,
    InnerProviderModelSearchParams,
    InnerProviderModelUpdateInput,
    InnerProviderRecord,
    InnerProviderSearchParams,
    InnerProviderUpdateInput,
)
from services.inner_query_types import PageResult


def _rowcount(result: Any) -> int:
    if isinstance(result, CursorResult):
        return max(int(result.rowcount or 0), 0)
    return 0


def _to_provider(row: Provider) -> InnerProviderRecord:
    return InnerProviderRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        provider_name=row.provider_name,
        provider_type=str(row.provider_type),
        is_valid=row.is_valid,
        credential_id=row.credential_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_provider_model(row: ProviderModel) -> InnerProviderModelRecord:
    return InnerProviderModelRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        provider_name=row.provider_name,
        model_name=row.model_name,
        model_type=str(row.model_type),
        is_valid=row.is_valid,
        credential_id=row.credential_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_provider_credential(row: ProviderCredential) -> InnerProviderCredentialRecord:
    return InnerProviderCredentialRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        provider_name=row.provider_name,
        credential_name=row.credential_name,
        encrypted_config=row.encrypted_config,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_provider_model_credential(row: ProviderModelCredential) -> InnerProviderModelCredentialRecord:
    return InnerProviderModelCredentialRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        provider_name=row.provider_name,
        model_name=row.model_name,
        model_type=str(row.model_type),
        credential_name=row.credential_name,
        encrypted_config=row.encrypted_config,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_tool_provider(row: BuiltinToolProvider) -> InnerBuiltinToolProviderRecord:
    return InnerBuiltinToolProviderRecord(
        id=row.id,
        name=row.name,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        provider=row.provider,
        encrypted_credentials=row.encrypted_credentials,
        is_default=row.is_default,
        credential_type=str(row.credential_type),
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SQLAlchemyInnerCredentialRepository:
    """SQLAlchemy implementation of ``InnerCredentialRepository``."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        cache_invalidator: InnerCredentialCacheInvalidator | None = None,
    ) -> None:
        self._session_factory = session_factory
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
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Provider.id, params.id_in))
        if params.tenant_id is not None:
            conditions.append(Provider.tenant_id == params.tenant_id)
        if params.provider_name is not None:
            conditions.append(Provider.provider_name == params.provider_name)
        if params.provider_type is not None:
            conditions.append(Provider.provider_type == ProviderType(params.provider_type))
        if params.is_valid is not None:
            conditions.append(Provider.is_valid.is_(params.is_valid))
        if params.credential_id is not None:
            conditions.append(Provider.credential_id == params.credential_id)
        if params.credential_id_in is not None:
            conditions.append(chunked_in(Provider.credential_id, params.credential_id_in))

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(Provider.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(Provider)
                .where(*conditions)
                .order_by(Provider.created_at.desc(), Provider.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            return PageResult(
                items=tuple(_to_provider(r) for r in rows), total=total, offset=params.offset, limit=params.limit
            )

    def create_provider(self, data: InnerProviderCreateInput) -> InnerProviderRecord:
        try:
            with self._session_factory.begin() as session:
                row = Provider(
                    tenant_id=data.tenant_id,
                    provider_name=data.provider_name,
                    provider_type=ProviderType(data.provider_type),
                    is_valid=data.is_valid,
                    credential_id=data.credential_id,
                )
                session.add(row)
                session.flush()
                session.refresh(row)
                record = _to_provider(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider already exists or violates constraint") from exc
        self._invalidate_provider_config((record.tenant_id,))
        return record

    def update_provider(self, provider_id: str, data: InnerProviderUpdateInput) -> InnerProviderRecord:
        try:
            with self._session_factory.begin() as session:
                row = session.get(Provider, provider_id)
                if row is None:
                    raise InnerCredentialNotFoundError("provider not found")
                if data.provider_type is not None:
                    row.provider_type = ProviderType(data.provider_type)
                if data.is_valid is not None:
                    row.is_valid = data.is_valid
                if data.clear_credential_id:
                    row.credential_id = None
                elif data.credential_id is not None:
                    row.credential_id = data.credential_id
                session.flush()
                session.refresh(row)
                record = _to_provider(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider update violates constraint") from exc
        self._invalidate_provider_config((record.tenant_id,))
        return record

    def delete_provider(self, provider_id: str) -> None:
        with self._session_factory.begin() as session:
            row = session.get(Provider, provider_id)
            if row is None:
                raise InnerCredentialNotFoundError("provider not found")
            tenant_id = row.tenant_id
            session.delete(row)
        self._invalidate_provider_config((tenant_id,))

    def batch_delete_providers(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(Provider.id, ids))
        if tenant_id is not None:
            conditions.append(Provider.tenant_id == tenant_id)
        if credential_ids:
            conditions.append(chunked_in(Provider.credential_id, credential_ids))
        with self._session_factory.begin() as session:
            tenant_ids = tuple(session.scalars(select(Provider.tenant_id).where(*conditions).distinct()).all())
            deleted = _rowcount(session.execute(delete(Provider).where(*conditions)))
        if deleted > 0:
            self._invalidate_provider_config(tenant_ids)
        return deleted

    def search_provider_models(self, params: InnerProviderModelSearchParams) -> PageResult[InnerProviderModelRecord]:
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(ProviderModel.id, params.id_in))
        if params.tenant_id_in is not None:
            conditions.append(chunked_in(ProviderModel.tenant_id, params.tenant_id_in))
        if params.provider_name is not None:
            conditions.append(ProviderModel.provider_name == params.provider_name)
        if params.provider_name_icontains is not None:
            conditions.append(icontains(ProviderModel.provider_name, params.provider_name_icontains))
        if params.model_name is not None:
            conditions.append(ProviderModel.model_name == params.model_name)
        if params.model_name_icontains is not None:
            conditions.append(icontains(ProviderModel.model_name, params.model_name_icontains))
        if params.model_type_in is not None:
            conditions.append(chunked_in(ProviderModel.model_type, params.model_type_in))
        if params.credential_id_in is not None:
            conditions.append(chunked_in(ProviderModel.credential_id, params.credential_id_in))
        if params.is_valid is not None:
            conditions.append(ProviderModel.is_valid.is_(params.is_valid))

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(ProviderModel.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(ProviderModel)
                .where(*conditions)
                .order_by(ProviderModel.created_at.desc(), ProviderModel.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            return PageResult(
                items=tuple(_to_provider_model(r) for r in rows), total=total, offset=params.offset, limit=params.limit
            )

    def create_provider_model(self, data: InnerProviderModelCreateInput) -> InnerProviderModelRecord:
        try:
            with self._session_factory.begin() as session:
                row = ProviderModel(
                    tenant_id=data.tenant_id,
                    provider_name=data.provider_name,
                    model_name=data.model_name,
                    model_type=ModelType(data.model_type),
                    is_valid=data.is_valid,
                    credential_id=data.credential_id,
                )
                session.add(row)
                session.flush()
                session.refresh(row)
                record = _to_provider_model(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider model already exists or violates constraint") from exc
        self._invalidate_provider_config((record.tenant_id,))
        return record

    def update_provider_model(
        self, provider_model_id: str, data: InnerProviderModelUpdateInput
    ) -> InnerProviderModelRecord:
        try:
            with self._session_factory.begin() as session:
                row = session.get(ProviderModel, provider_model_id)
                if row is None:
                    raise InnerCredentialNotFoundError("provider model not found")
                if data.provider_name is not None:
                    row.provider_name = data.provider_name
                if data.model_name is not None:
                    row.model_name = data.model_name
                if data.model_type is not None:
                    row.model_type = ModelType(data.model_type)
                if data.is_valid is not None:
                    row.is_valid = data.is_valid
                if data.clear_credential_id:
                    row.credential_id = None
                elif data.credential_id is not None:
                    row.credential_id = data.credential_id
                session.flush()
                session.refresh(row)
                record = _to_provider_model(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider model update violates constraint") from exc
        self._invalidate_provider_config((record.tenant_id,))
        return record

    def delete_provider_model(self, provider_model_id: str) -> None:
        with self._session_factory.begin() as session:
            row = session.get(ProviderModel, provider_model_id)
            if row is None:
                raise InnerCredentialNotFoundError("provider model not found")
            tenant_id = row.tenant_id
            session.delete(row)
        self._invalidate_provider_config((tenant_id,))

    def batch_delete_provider_models(
        self,
        *,
        ids: Sequence[str] = (),
        tenant_id: str | None = None,
        credential_ids: Sequence[str] = (),
    ) -> int:
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(ProviderModel.id, ids))
        if tenant_id is not None:
            conditions.append(ProviderModel.tenant_id == tenant_id)
        if credential_ids:
            conditions.append(chunked_in(ProviderModel.credential_id, credential_ids))
        with self._session_factory.begin() as session:
            tenant_ids = tuple(session.scalars(select(ProviderModel.tenant_id).where(*conditions).distinct()).all())
            deleted = _rowcount(session.execute(delete(ProviderModel).where(*conditions)))
        if deleted > 0:
            self._invalidate_provider_config(tenant_ids)
        return deleted

    def search_provider_credentials(
        self, params: InnerProviderCredentialSearchParams
    ) -> PageResult[InnerProviderCredentialRecord]:
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(ProviderCredential.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(ProviderCredential.id, params.id_not_in))
        if params.tenant_id_in is not None:
            conditions.append(chunked_in(ProviderCredential.tenant_id, params.tenant_id_in))
        if params.provider_name_in is not None:
            conditions.append(chunked_in(ProviderCredential.provider_name, params.provider_name_in))
        if params.provider_name_not_in is not None:
            conditions.append(chunked_not_in(ProviderCredential.provider_name, params.provider_name_not_in))
        if params.provider_name_icontains is not None:
            conditions.append(icontains(ProviderCredential.provider_name, params.provider_name_icontains))
        if params.credential_name_in is not None:
            conditions.append(chunked_in(ProviderCredential.credential_name, params.credential_name_in))
        if params.credential_name_icontains is not None:
            conditions.append(icontains(ProviderCredential.credential_name, params.credential_name_icontains))

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(ProviderCredential.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(ProviderCredential)
                .where(*conditions)
                .order_by(ProviderCredential.created_at.desc(), ProviderCredential.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            return PageResult(
                items=tuple(_to_provider_credential(r) for r in rows),
                total=total,
                offset=params.offset,
                limit=params.limit,
            )

    def get_provider_credential(self, credential_id: str) -> InnerProviderCredentialRecord | None:
        with self._session_factory() as session:
            row = session.get(ProviderCredential, credential_id)
            return None if row is None else _to_provider_credential(row)

    def create_provider_credential(self, data: InnerProviderCredentialCreateInput) -> InnerProviderCredentialRecord:
        try:
            with self._session_factory.begin() as session:
                row = ProviderCredential(
                    tenant_id=data.tenant_id,
                    provider_name=data.provider_name,
                    credential_name=data.credential_name,
                    encrypted_config=data.encrypted_config,
                )
                if data.id is not None:
                    row.id = data.id
                session.add(row)
                session.flush()
                session.refresh(row)
                record = _to_provider_credential(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider credential already exists or violates constraint") from exc
        self._invalidate_provider_creds(((record.tenant_id, record.id),))
        return record

    def batch_create_provider_credentials(
        self, items: Sequence[InnerProviderCredentialCreateInput]
    ) -> tuple[InnerProviderCredentialRecord, ...]:
        try:
            with self._session_factory.begin() as session:
                rows: list[ProviderCredential] = []
                for item in items:
                    row = ProviderCredential(
                        tenant_id=item.tenant_id,
                        provider_name=item.provider_name,
                        credential_name=item.credential_name,
                        encrypted_config=item.encrypted_config,
                    )
                    if item.id is not None:
                        row.id = item.id
                    rows.append(row)
                session.add_all(rows)
                session.flush()
                for row in rows:
                    session.refresh(row)
                records = tuple(_to_provider_credential(r) for r in rows)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider credential batch violates constraint") from exc
        self._invalidate_provider_creds([(r.tenant_id, r.id) for r in records])
        return records

    def update_provider_credential(
        self, credential_id: str, data: InnerProviderCredentialUpdateInput
    ) -> InnerProviderCredentialRecord:
        try:
            with self._session_factory.begin() as session:
                row = session.get(ProviderCredential, credential_id)
                if row is None or (data.expected_tenant_id is not None and row.tenant_id != data.expected_tenant_id):
                    raise InnerCredentialNotFoundError("provider credential not found")
                if data.credential_name is not None:
                    row.credential_name = data.credential_name
                if data.encrypted_config is not None:
                    row.encrypted_config = data.encrypted_config
                session.flush()
                session.refresh(row)
                record = _to_provider_credential(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider credential update violates constraint") from exc
        self._invalidate_provider_creds(((record.tenant_id, record.id),))
        return record

    def delete_provider_credential(self, credential_id: str) -> None:
        with self._session_factory.begin() as session:
            row = session.get(ProviderCredential, credential_id)
            if row is None:
                raise InnerCredentialNotFoundError("provider credential not found")
            entry = (row.tenant_id, row.id)
            session.delete(row)
        self._invalidate_provider_creds((entry,))

    def batch_delete_provider_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(ProviderCredential.id, ids))
        if tenant_id is not None:
            conditions.append(ProviderCredential.tenant_id == tenant_id)
        with self._session_factory.begin() as session:
            entries = [
                (r.tenant_id, r.id)
                for r in session.execute(
                    select(ProviderCredential.tenant_id, ProviderCredential.id).where(*conditions)
                ).all()
            ]
            deleted = _rowcount(session.execute(delete(ProviderCredential).where(*conditions)))
        if deleted > 0:
            self._invalidate_provider_creds(entries)
        return deleted

    def search_provider_model_credentials(
        self, params: InnerProviderModelCredentialSearchParams
    ) -> PageResult[InnerProviderModelCredentialRecord]:
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(ProviderModelCredential.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(ProviderModelCredential.id, params.id_not_in))
        if params.tenant_id_in is not None:
            conditions.append(chunked_in(ProviderModelCredential.tenant_id, params.tenant_id_in))
        if params.provider_name_in is not None:
            conditions.append(chunked_in(ProviderModelCredential.provider_name, params.provider_name_in))
        if params.provider_name_not_in is not None:
            conditions.append(chunked_not_in(ProviderModelCredential.provider_name, params.provider_name_not_in))
        if params.model_name_in is not None:
            conditions.append(chunked_in(ProviderModelCredential.model_name, params.model_name_in))
        if params.model_type_in is not None:
            conditions.append(chunked_in(ProviderModelCredential.model_type, params.model_type_in))
        if params.credential_name_icontains is not None:
            conditions.append(icontains(ProviderModelCredential.credential_name, params.credential_name_icontains))

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(ProviderModelCredential.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(ProviderModelCredential)
                .where(*conditions)
                .order_by(ProviderModelCredential.created_at.desc(), ProviderModelCredential.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            return PageResult(
                items=tuple(_to_provider_model_credential(r) for r in rows),
                total=total,
                offset=params.offset,
                limit=params.limit,
            )

    def get_provider_model_credential(self, credential_id: str) -> InnerProviderModelCredentialRecord | None:
        with self._session_factory() as session:
            row = session.get(ProviderModelCredential, credential_id)
            return None if row is None else _to_provider_model_credential(row)

    def create_provider_model_credential(
        self, data: InnerProviderModelCredentialCreateInput
    ) -> InnerProviderModelCredentialRecord:
        try:
            with self._session_factory.begin() as session:
                row = ProviderModelCredential(
                    tenant_id=data.tenant_id,
                    provider_name=data.provider_name,
                    model_name=data.model_name,
                    model_type=ModelType(data.model_type),
                    credential_name=data.credential_name,
                    encrypted_config=data.encrypted_config,
                )
                if data.id is not None:
                    row.id = data.id
                session.add(row)
                session.flush()
                session.refresh(row)
                record = _to_provider_model_credential(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError(
                "provider model credential already exists or violates constraint"
            ) from exc
        self._invalidate_model_creds(((record.tenant_id, record.id),))
        return record

    def batch_create_provider_model_credentials(
        self, items: Sequence[InnerProviderModelCredentialCreateInput]
    ) -> tuple[InnerProviderModelCredentialRecord, ...]:
        try:
            with self._session_factory.begin() as session:
                rows: list[ProviderModelCredential] = []
                for item in items:
                    row = ProviderModelCredential(
                        tenant_id=item.tenant_id,
                        provider_name=item.provider_name,
                        model_name=item.model_name,
                        model_type=ModelType(item.model_type),
                        credential_name=item.credential_name,
                        encrypted_config=item.encrypted_config,
                    )
                    if item.id is not None:
                        row.id = item.id
                    rows.append(row)
                session.add_all(rows)
                session.flush()
                for row in rows:
                    session.refresh(row)
                records = tuple(_to_provider_model_credential(r) for r in rows)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider model credential batch violates constraint") from exc
        self._invalidate_model_creds([(r.tenant_id, r.id) for r in records])
        return records

    def update_provider_model_credential(
        self, credential_id: str, data: InnerProviderModelCredentialUpdateInput
    ) -> InnerProviderModelCredentialRecord:
        try:
            with self._session_factory.begin() as session:
                row = session.get(ProviderModelCredential, credential_id)
                if row is None or (data.expected_tenant_id is not None and row.tenant_id != data.expected_tenant_id):
                    raise InnerCredentialNotFoundError("provider model credential not found")
                if data.provider_name is not None:
                    row.provider_name = data.provider_name
                if data.model_name is not None:
                    row.model_name = data.model_name
                if data.model_type is not None:
                    row.model_type = ModelType(data.model_type)
                if data.credential_name is not None:
                    row.credential_name = data.credential_name
                if data.encrypted_config is not None:
                    row.encrypted_config = data.encrypted_config
                session.flush()
                session.refresh(row)
                record = _to_provider_model_credential(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("provider model credential update violates constraint") from exc
        self._invalidate_model_creds(((record.tenant_id, record.id),))
        return record

    def delete_provider_model_credential(self, credential_id: str) -> None:
        with self._session_factory.begin() as session:
            row = session.get(ProviderModelCredential, credential_id)
            if row is None:
                raise InnerCredentialNotFoundError("provider model credential not found")
            entry = (row.tenant_id, row.id)
            session.delete(row)
        self._invalidate_model_creds((entry,))

    def batch_delete_provider_model_credentials(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(ProviderModelCredential.id, ids))
        if tenant_id is not None:
            conditions.append(ProviderModelCredential.tenant_id == tenant_id)
        with self._session_factory.begin() as session:
            entries = [
                (r.tenant_id, r.id)
                for r in session.execute(
                    select(ProviderModelCredential.tenant_id, ProviderModelCredential.id).where(*conditions)
                ).all()
            ]
            deleted = _rowcount(session.execute(delete(ProviderModelCredential).where(*conditions)))
        if deleted > 0:
            self._invalidate_model_creds(entries)
        return deleted

    def update_load_balancing_by_credential(self, data: InnerLoadBalancingUpdateByCredentialInput) -> int:
        source_type = CredentialSourceType(data.credential_source_type)
        predicates = (
            LoadBalancingModelConfig.credential_id == data.credential_id,
            LoadBalancingModelConfig.credential_source_type == source_type,
        )
        with self._session_factory.begin() as session:
            entries = [
                (r.tenant_id, r.id)
                for r in session.execute(
                    select(LoadBalancingModelConfig.tenant_id, LoadBalancingModelConfig.id).where(*predicates)
                ).all()
            ]
            updated = _rowcount(
                session.execute(
                    update(LoadBalancingModelConfig)
                    .where(*predicates)
                    .values(encrypted_config=data.encrypted_config, name=data.name)
                )
            )
        if updated > 0:
            self._invalidate_lb_creds(entries)
        return updated

    def batch_delete_load_balancing_by_credentials(
        self, *, credential_ids: Sequence[str], credential_source_type: str
    ) -> int:
        source_type = CredentialSourceType(credential_source_type)
        predicates = (
            chunked_in(LoadBalancingModelConfig.credential_id, credential_ids),
            LoadBalancingModelConfig.credential_source_type == source_type,
        )
        with self._session_factory.begin() as session:
            entries = [
                (r.tenant_id, r.id)
                for r in session.execute(
                    select(LoadBalancingModelConfig.tenant_id, LoadBalancingModelConfig.id).where(*predicates)
                ).all()
            ]
            deleted = _rowcount(session.execute(delete(LoadBalancingModelConfig).where(*predicates)))
        if deleted > 0:
            self._invalidate_lb_creds(entries)
        return deleted

    def search_tool_providers(
        self, params: InnerBuiltinToolProviderSearchParams
    ) -> PageResult[InnerBuiltinToolProviderRecord]:
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(BuiltinToolProvider.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(BuiltinToolProvider.id, params.id_not_in))
        if params.tenant_id_in is not None:
            conditions.append(chunked_in(BuiltinToolProvider.tenant_id, params.tenant_id_in))
        if params.user_id_in is not None:
            conditions.append(chunked_in(BuiltinToolProvider.user_id, params.user_id_in))
        if params.provider_in is not None:
            conditions.append(chunked_in(BuiltinToolProvider.provider, params.provider_in))
        if params.provider_not_in is not None:
            conditions.append(chunked_not_in(BuiltinToolProvider.provider, params.provider_not_in))
        if params.credential_type_in is not None:
            conditions.append(chunked_in(BuiltinToolProvider.credential_type, params.credential_type_in))
        if params.name_icontains is not None:
            conditions.append(icontains(BuiltinToolProvider.name, params.name_icontains))
        if params.is_default is not None:
            conditions.append(BuiltinToolProvider.is_default.is_(params.is_default))
        if params.expires_at_gt is not None:
            conditions.append(BuiltinToolProvider.expires_at > params.expires_at_gt)
        if params.expires_at_lt is not None:
            conditions.append(BuiltinToolProvider.expires_at < params.expires_at_lt)

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(BuiltinToolProvider.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(BuiltinToolProvider)
                .where(*conditions)
                .order_by(BuiltinToolProvider.created_at.desc(), BuiltinToolProvider.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            return PageResult(
                items=tuple(_to_tool_provider(r) for r in rows), total=total, offset=params.offset, limit=params.limit
            )

    def get_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord | None:
        with self._session_factory() as session:
            row = session.get(BuiltinToolProvider, provider_id)
            return None if row is None else _to_tool_provider(row)

    def create_tool_provider(self, data: InnerBuiltinToolProviderCreateInput) -> InnerBuiltinToolProviderRecord:
        try:
            with self._session_factory.begin() as session:
                row = BuiltinToolProvider(
                    name=data.name,
                    tenant_id=data.tenant_id,
                    user_id=data.user_id,
                    provider=data.provider,
                    encrypted_credentials=data.encrypted_credentials,
                    is_default=data.is_default,
                    credential_type=CredentialType(data.credential_type),
                    expires_at=data.expires_at,
                )
                if data.id is not None:
                    row.id = data.id
                session.add(row)
                session.flush()
                session.refresh(row)
                record = _to_tool_provider(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("tool provider already exists or violates constraint") from exc
        if record.tenant_id is not None:
            self._invalidate_tool_creds(((record.tenant_id, record.provider, record.id),))
        return record

    def batch_create_tool_providers(
        self, items: Sequence[InnerBuiltinToolProviderCreateInput]
    ) -> tuple[InnerBuiltinToolProviderRecord, ...]:
        try:
            with self._session_factory.begin() as session:
                rows: list[BuiltinToolProvider] = []
                for item in items:
                    row = BuiltinToolProvider(
                        name=item.name,
                        tenant_id=item.tenant_id,
                        user_id=item.user_id,
                        provider=item.provider,
                        encrypted_credentials=item.encrypted_credentials,
                        is_default=item.is_default,
                        credential_type=CredentialType(item.credential_type),
                        expires_at=item.expires_at,
                    )
                    if item.id is not None:
                        row.id = item.id
                    rows.append(row)
                session.add_all(rows)
                session.flush()
                for row in rows:
                    session.refresh(row)
                records = tuple(_to_tool_provider(r) for r in rows)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("tool provider batch violates constraint") from exc
        self._invalidate_tool_creds([(r.tenant_id, r.provider, r.id) for r in records if r.tenant_id is not None])
        return records

    def update_tool_provider(
        self, provider_id: str, data: InnerBuiltinToolProviderUpdateInput
    ) -> InnerBuiltinToolProviderRecord:
        try:
            with self._session_factory.begin() as session:
                row = session.get(BuiltinToolProvider, provider_id)
                if row is None:
                    raise InnerCredentialNotFoundError("tool provider not found")
                if data.name is not None:
                    row.name = data.name
                if data.encrypted_credentials is not None:
                    row.encrypted_credentials = data.encrypted_credentials
                if data.is_default is not None:
                    row.is_default = data.is_default
                if data.credential_type is not None:
                    row.credential_type = CredentialType(data.credential_type)
                if data.expires_at is not None:
                    row.expires_at = data.expires_at
                session.flush()
                session.refresh(row)
                record = _to_tool_provider(row)
        except IntegrityError as exc:
            raise InnerCredentialConflictError("tool provider update violates constraint") from exc
        if record.tenant_id is not None:
            self._invalidate_tool_creds(((record.tenant_id, record.provider, record.id),))
        return record

    def delete_tool_provider(self, provider_id: str) -> None:
        with self._session_factory.begin() as session:
            row = session.get(BuiltinToolProvider, provider_id)
            if row is None:
                raise InnerCredentialNotFoundError("tool provider not found")
            entry = (row.tenant_id, row.provider, row.id) if row.tenant_id is not None else None
            session.delete(row)
        if entry is not None:
            self._invalidate_tool_creds((entry,))

    def batch_delete_tool_providers(self, *, ids: Sequence[str] = (), tenant_id: str | None = None) -> int:
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(BuiltinToolProvider.id, ids))
        if tenant_id is not None:
            conditions.append(BuiltinToolProvider.tenant_id == tenant_id)
        with self._session_factory.begin() as session:
            entries = [
                (r.tenant_id, r.provider, r.id)
                for r in session.execute(
                    select(BuiltinToolProvider.tenant_id, BuiltinToolProvider.provider, BuiltinToolProvider.id).where(
                        *conditions
                    )
                ).all()
                if r.tenant_id is not None
            ]
            deleted = _rowcount(session.execute(delete(BuiltinToolProvider).where(*conditions)))
        if deleted > 0:
            self._invalidate_tool_creds(entries)
        return deleted

    def set_default_tool_provider(self, provider_id: str) -> InnerBuiltinToolProviderRecord:
        """Atomically promote an ``api-key`` tool credential to default under row locks."""
        with self._session_factory.begin() as session:
            target = session.get(BuiltinToolProvider, provider_id)
            if target is None:
                raise InnerCredentialNotFoundError("tool provider not found")

            siblings = list(
                session.scalars(
                    select(BuiltinToolProvider)
                    .where(
                        BuiltinToolProvider.tenant_id == target.tenant_id,
                        BuiltinToolProvider.provider == target.provider,
                    )
                    .order_by(BuiltinToolProvider.id.asc())
                    .with_for_update()
                ).all()
            )
            locked_matches = [row for row in siblings if row.id == provider_id]
            if not locked_matches:
                raise InnerCredentialNotFoundError("tool provider not found")
            locked_target = locked_matches[0]
            if locked_target.credential_type != CredentialType.API_KEY:
                raise InnerCredentialValidationError("only api-key tool credentials can be set as default")

            for sibling in siblings:
                if sibling.id != provider_id and sibling.is_default:
                    sibling.is_default = False
            locked_target.is_default = True
            session.flush()
            session.refresh(locked_target)
            entries = [(s.tenant_id, s.provider, s.id) for s in siblings if s.tenant_id is not None]
            record = _to_tool_provider(locked_target)
        self._invalidate_tool_creds(entries)
        return record
