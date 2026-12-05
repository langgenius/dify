"""Actor-aware and trusted-source SQLAlchemy repository for datasource credentials."""

from collections.abc import Mapping
from typing import cast

from pydantic import TypeAdapter
from sqlalchemy import cast as sql_cast
from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from core.helper.name_generator import generate_incremental_name
from enums.credentials import CredentialType as ProviderCredentialType
from enums.credentials import PermissionEnum
from libs.datetime_utils import naive_utc_now
from models.account import Tenant
from models.dataset import Dataset, Document
from models.oauth import DatasourceOauthParamConfig, DatasourceOauthTenantParamConfig, DatasourceProvider
from repositories.credentials.query_repository import (
    datasource_preference_order,
    visible_datasource_credentials,
)
from services.data_source.entities.credential import (
    DatasourceCredentialRecord,
    DatasourceOAuthClientConfigRecord,
)
from services.data_source.entities.provider_auth import (
    DatasourceAuthCredentialMissingError,
    DatasourceAuthError,
    DatasourceOAuthGrant,
    DatasourceScope,
    NewDatasourceCredential,
)

_CREDENTIALS_ADAPTER = TypeAdapter(dict[str, object])


def _source_mapping(value: object) -> Mapping[str, object]:
    try:
        if isinstance(value, str):
            return _CREDENTIALS_ADAPTER.validate_json(value)
        return _CREDENTIALS_ADAPTER.validate_python(value)
    except (TypeError, ValueError):
        return {}


def _datasource_credential_record(provider: DatasourceProvider) -> DatasourceCredentialRecord:
    return DatasourceCredentialRecord(
        id=provider.id,
        workspace_id=provider.tenant_id,
        owner_id=provider.user_id,
        name=provider.name,
        provider=provider.provider,
        plugin_id=provider.plugin_id,
        auth_type=provider.auth_type,
        encrypted_credentials=_CREDENTIALS_ADAPTER.validate_python(provider.encrypted_credentials),
        expires_at=provider.expires_at,
        updated_at=provider.updated_at,
    )


class SQLAlchemyDatasourceCredentialRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_provider_credential(
        self, *, workspace_id: str, provider: str, plugin_id: str, credential_id: str | None
    ) -> DatasourceCredentialRecord | None:
        query = select(DatasourceProvider).where(*_provider_owner(DatasourceScope(workspace_id, plugin_id, provider)))
        if credential_id:
            query = query.where(DatasourceProvider.id == credential_id)
        else:
            query = query.where(DatasourceProvider.visibility == PermissionEnum.ALL_TEAM)
        with self._session_factory() as session:
            row = session.scalar(query.order_by(*datasource_preference_order()).limit(1))
            return _datasource_credential_record(row) if row is not None else None

    def authorized_provider_keys(self, workspace_id: str, actor_id: str) -> set[tuple[str, str]]:
        """Project plugin/provider pairs with a visible, nonempty grant in one query."""
        with self._session_factory() as session:
            query = (
                visible_datasource_credentials(workspace_id, actor_id)
                .with_only_columns(DatasourceProvider.plugin_id, DatasourceProvider.provider)
                .where(~_encrypted_credentials_match(session, {}))
                .distinct()
            )
            return {(plugin_id, provider) for plugin_id, provider in session.execute(query)}

    def get_visible(
        self,
        *,
        workspace_id: str,
        actor_id: str | None,
        credential_id: str,
        provider: str,
        plugin_id: str,
    ) -> DatasourceCredentialRecord | None:
        """Return the explicitly selected visible credential using the same actor visibility query."""
        query = _visible_credentials(DatasourceScope(workspace_id, plugin_id, provider), actor_id)
        with self._session_factory() as session:
            row = session.scalar(query.where(DatasourceProvider.id == credential_id))
            return _datasource_credential_record(row) if row is not None else None

    def get_visible_preferred(
        self,
        *,
        workspace_id: str,
        actor_id: str,
        provider: str,
        plugin_id: str,
        credential_id: str | None,
    ) -> DatasourceCredentialRecord | None:
        """Return the requested visible credential, or the actor's preferred one when none is requested.

        Without an explicit ID, prefer the workspace default, then a shared or personally visible credential.
        """
        query = _visible_credentials(DatasourceScope(workspace_id, plugin_id, provider), actor_id)
        if credential_id is not None:
            query = query.where(DatasourceProvider.id == credential_id)
        query = query.order_by(*datasource_preference_order()).limit(1)
        with self._session_factory() as session:
            row = session.scalar(query)
            return _datasource_credential_record(row) if row is not None else None

    def get_oauth_client_config(
        self,
        *,
        workspace_id: str,
        provider: str,
        plugin_id: str,
    ) -> DatasourceOAuthClientConfigRecord:
        """Load OAuth client rows in one bounded read transaction."""

        with self._session_factory() as session:
            return _read_oauth_client_config(session, workspace_id=workspace_id, provider=provider, plugin_id=plugin_id)

    def update_if_unchanged(
        self,
        *,
        record: DatasourceCredentialRecord,
        encrypted_credentials: Mapping[str, object],
        expires_at: int,
    ) -> bool:
        with self._session_factory.begin() as session:
            return _update_datasource_credentials_if_unchanged(
                session, record=record, encrypted_credentials=encrypted_credentials, expires_at=expires_at
            )

    def create(self, scope: DatasourceScope, credential: NewDatasourceCredential) -> None:
        """Allocate a unique name under the workspace lock and insert one encrypted credential."""
        with self._session_factory.begin() as session:
            _lock_workspace(session, scope)
            row = DatasourceProvider(
                tenant_id=scope.workspace_id,
                plugin_id=scope.plugin_id,
                provider=scope.provider,
                name=credential.name or "",
                encrypted_credentials=dict(credential.encrypted_credentials),
                auth_type=credential.auth_type.value,
                user_id=credential.owner_id,
                visibility=credential.visibility,
                expires_at=credential.expires_at,
                avatar_url=credential.avatar_url or "default",
            )
            if row.name:
                if _save_if_name_available(session, row, row.name):
                    return
                if credential.auth_type != ProviderCredentialType.OAUTH2:
                    raise DatasourceAuthError("Authorization name is already exists")
            names = session.scalars(select(DatasourceProvider.name).where(*_provider_owner(scope))).all()
            prefix = credential.name or credential.auth_type.get_name()
            name = generate_incremental_name(names, prefix)
            while not _save_if_name_available(session, row, name):
                number = int(name.rsplit(" ", 1)[1]) + 1
                name = f"{prefix} {number}"

    def reauthorize(
        self, scope: DatasourceScope, credential_id: str, grant: DatasourceOAuthGrant, *, actor_id: str
    ) -> None:
        """Replace tokens on a locked OAuth credential, preserving its name, owner and visibility."""
        with self._session_factory.begin() as session:
            row = _lock_provider_credential(session, scope, credential_id, actor_id)
            if row is None or ProviderCredentialType.of(row.auth_type) != ProviderCredentialType.OAUTH2:
                raise DatasourceAuthError("provider not found")
            row.expires_at = grant.expires_at
            row.encrypted_credentials = dict(grant.encrypted_credentials)
            if grant.avatar_url:
                row.avatar_url = grant.avatar_url

    def edit(
        self,
        scope: DatasourceScope,
        credential_id: str,
        *,
        actor_id: str,
        name: str | None,
        encrypted: Mapping[str, object] | None,
        expected: DatasourceCredentialRecord | None,
    ) -> None:
        """Commit name and secret edits together, rejecting stale snapshots and duplicate names."""
        with self._session_factory.begin() as session:
            _lock_workspace(session, scope)
            row = _lock_provider_credential(session, scope, credential_id, actor_id)
            if row is None:
                raise DatasourceAuthCredentialMissingError("Datasource provider not found")
            if expected is not None and _datasource_credential_record(row) != expected:
                raise DatasourceAuthError("Credential changed while it was being updated")
            if name is not None and name != row.name and not _save_if_name_available(session, row, name):
                raise DatasourceAuthError("Authorization name is already exists")
            if encrypted is not None:
                row.encrypted_credentials = dict(encrypted)

    def delete(self, scope: DatasourceScope, credential_id: str, *, actor_id: str) -> None:
        """Delete the visible target. Hidden and missing IDs have the same result."""
        with self._session_factory.begin() as session:
            row = _lock_provider_credential(session, scope, credential_id, actor_id)
            if row is None:
                raise DatasourceAuthCredentialMissingError("Datasource provider not found")
            session.delete(row)

    def set_default(self, scope: DatasourceScope, credential_id: str, *, actor_id: str) -> None:
        """Serialize selections in this workspace and verify the target before clearing any default."""
        with self._session_factory.begin() as session:
            _lock_workspace(session, scope)
            owner = _provider_owner(scope)
            selected = DatasourceProvider.id == credential_id
            row = _lock_provider_credential(session, scope, credential_id, actor_id)
            if row is None:
                raise DatasourceAuthError("provider not found")
            if row.visibility != PermissionEnum.ALL_TEAM:
                raise DatasourceAuthError("The workspace default credential must be shared with the entire team")
            session.execute(
                update(DatasourceProvider)
                .where(*owner, DatasourceProvider.is_default != selected)
                .values(is_default=selected)
            )

    def save_client(
        self,
        scope: DatasourceScope,
        *,
        encrypted: Mapping[str, object] | None,
        enabled: bool | None,
        expected: DatasourceOAuthClientConfigRecord,
    ) -> None:
        """Serialize upsert even for a missing row, checking the snapshot used for masked edits."""
        with self._session_factory.begin() as session:
            _lock_workspace(session, scope)
            row = session.scalar(
                select(DatasourceOauthTenantParamConfig).where(*_client_owner(scope)).with_for_update()
            )
            if (row.client_params if row else None) != expected.encrypted_tenant_params or bool(
                row and row.enabled
            ) != expected.tenant_enabled:
                raise DatasourceAuthError("OAuth client changed while it was being updated")
            if row is None:
                row = DatasourceOauthTenantParamConfig(
                    tenant_id=scope.workspace_id, provider=scope.provider, plugin_id=scope.plugin_id
                )
                session.add(row)
            if encrypted is not None:
                row.client_params = dict(encrypted)
            if enabled is not None:
                row.enabled = enabled

    def remove_client(self, scope: DatasourceScope) -> None:
        """Delete only this workspace's custom client in a bounded write transaction."""
        with self._session_factory.begin() as session:
            session.execute(delete(DatasourceOauthTenantParamConfig).where(*_client_owner(scope)))

    def get_for_stored_document(
        self,
        *,
        workspace_id: str,
        dataset_id: str,
        document_id: str,
        credential_id: str | None,
        provider: str,
        plugin_id: str,
    ) -> DatasourceCredentialRecord | None:
        with self._session_factory() as session:
            query = (
                select(DatasourceProvider, Document.data_source_info)
                .select_from(Document)
                .join(Dataset, Dataset.id == Document.dataset_id)
                .join(DatasourceProvider, DatasourceProvider.tenant_id == Document.tenant_id)
                .where(
                    Dataset.id == dataset_id,
                    Dataset.tenant_id == workspace_id,
                    Document.id == document_id,
                    Document.dataset_id == dataset_id,
                    Document.tenant_id == workspace_id,
                    Document.data_source_type == "notion_import",
                    DatasourceProvider.tenant_id == workspace_id,
                    DatasourceProvider.provider == provider,
                    DatasourceProvider.plugin_id == plugin_id,
                )
            )
            if credential_id is not None:
                query = query.where(DatasourceProvider.id == credential_id)
            else:
                query = query.where(DatasourceProvider.is_default.is_(True)).order_by(
                    DatasourceProvider.created_at.asc()
                )
            row = session.execute(query.limit(1)).one_or_none()
            if row is None:
                return None
            datasource_provider, raw_source_info = row
            source_info = _source_mapping(raw_source_info)
            if credential_id is not None and source_info.get("credential_id") != credential_id:
                return None
            return _datasource_credential_record(datasource_provider)


def _lock_provider_credential(
    session: Session, scope: DatasourceScope, credential_id: str, actor_id: str
) -> DatasourceProvider | None:
    """Lock the credential only if the complete provider and workspace match."""
    return session.scalar(
        _visible_credentials(scope, actor_id).where(DatasourceProvider.id == credential_id).with_for_update()
    )


def _visible_credentials(scope: DatasourceScope, actor_id: str | None):
    return visible_datasource_credentials(scope.workspace_id, actor_id).where(
        DatasourceProvider.plugin_id == scope.plugin_id, DatasourceProvider.provider == scope.provider
    )


def _provider_owner(scope: DatasourceScope) -> tuple[ColumnElement[bool], ...]:
    return (
        DatasourceProvider.tenant_id == scope.workspace_id,
        DatasourceProvider.provider == scope.provider,
        DatasourceProvider.plugin_id == scope.plugin_id,
    )


def _save_if_name_available(session: Session, row: DatasourceProvider, name: str) -> bool:
    """Let the unique index decide equality, keeping the workspace lock across candidate retries."""
    try:
        with session.begin_nested():
            row.name = name
            session.add(row)
            session.flush()
        return True
    except IntegrityError as error:
        # PostgreSQL/MySQL report the named constraint. SQLite reports the indexed columns.
        message = str(error.orig)
        if "datasource_provider_unique_name" in message or message == (
            "UNIQUE constraint failed: datasource_providers.tenant_id, datasource_providers.plugin_id, "
            "datasource_providers.provider, datasource_providers.name"
        ):
            return False
        raise


def _client_owner(scope: DatasourceScope) -> tuple[ColumnElement[bool], ...]:
    return (
        DatasourceOauthTenantParamConfig.tenant_id == scope.workspace_id,
        DatasourceOauthTenantParamConfig.provider == scope.provider,
        DatasourceOauthTenantParamConfig.plugin_id == scope.plugin_id,
    )


def _lock_workspace(session: Session, scope: DatasourceScope) -> None:
    """Lock a stable parent even when a provider has no credential or custom-client rows yet."""
    if session.scalar(select(Tenant.id).where(Tenant.id == scope.workspace_id).with_for_update()) is None:
        raise DatasourceAuthError("Workspace not found")


def _read_oauth_client_config(
    session: Session, *, workspace_id: str, provider: str, plugin_id: str
) -> DatasourceOAuthClientConfigRecord:
    tenant_config = session.scalar(
        select(DatasourceOauthTenantParamConfig)
        .where(*_client_owner(DatasourceScope(workspace_id, plugin_id, provider)))
        .limit(1)
    )
    system_config = session.scalar(
        select(DatasourceOauthParamConfig)
        .where(
            DatasourceOauthParamConfig.provider == provider,
            DatasourceOauthParamConfig.plugin_id == plugin_id,
        )
        .limit(1)
    )
    return DatasourceOAuthClientConfigRecord(
        encrypted_tenant_params=(dict(tenant_config.client_params) if tenant_config is not None else None),
        system_credentials=(dict(system_config.system_credentials) if system_config is not None else None),
        tenant_enabled=bool(tenant_config and tenant_config.enabled),
    )


def _encrypted_credentials_match(session: Session, expected: dict[str, object]) -> ColumnElement[bool]:
    """Compare JSON objects by value, including on MySQL where a bound string is otherwise a JSON scalar."""
    column = DatasourceProvider.encrypted_credentials
    if session.get_bind().dialect.name == "mysql":
        return column == sql_cast(expected, column.type)
    return column == expected


def _update_datasource_credentials_if_unchanged(
    session: Session,
    *,
    record: DatasourceCredentialRecord,
    encrypted_credentials: Mapping[str, object],
    expires_at: int,
) -> bool:
    credentials = _CREDENTIALS_ADAPTER.validate_python(encrypted_credentials)
    expected_credentials = _CREDENTIALS_ADAPTER.validate_python(record.encrypted_credentials)
    credentials_match = _encrypted_credentials_match(session, expected_credentials)
    result = session.execute(
        update(DatasourceProvider)
        .where(
            DatasourceProvider.id == record.id,
            DatasourceProvider.tenant_id == record.workspace_id,
            DatasourceProvider.provider == record.provider,
            DatasourceProvider.plugin_id == record.plugin_id,
            DatasourceProvider.user_id == record.owner_id,
            DatasourceProvider.auth_type == record.auth_type,
            credentials_match,
            DatasourceProvider.expires_at == record.expires_at,
        )
        .values(
            encrypted_credentials=credentials,
            expires_at=expires_at,
            updated_at=naive_utc_now(),
        )
    )
    return cast(CursorResult[object], result).rowcount == 1
