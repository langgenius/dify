import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from services.credentials.query import CredentialQuery
from services.credentials.refresh import (
    CredentialRefreshLock,
    credential_needs_refresh,
)
from services.plugin.dispatch_identity import PluginOAuthClientConfig

if TYPE_CHECKING:
    from models.account import Account

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants import HIDDEN_VALUE, UNKNOWN_VALUE
from core.helper import encrypter
from core.helper.name_generator import generate_incremental_name
from core.helper.provider_cache import NoOpProviderCredentialCache
from core.plugin.entities.plugin_daemon import CredentialType, PluginDaemonInnerError, PluginDatasourceProviderEntity
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.exc import PluginDaemonError, PluginInvokeError
from core.tools.utils.encryption import ProviderConfigCache, ProviderConfigEncrypter, create_provider_encrypter
from extensions.ext_database import db
from extensions.ext_redis import redis_client
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeRateLimitError
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from models.enums import PermissionEnum
from models.oauth import DatasourceOauthParamConfig, DatasourceOauthTenantParamConfig, DatasourceProvider
from models.provider_ids import DatasourceProviderID
from services.data_source.credential_adapters import (
    datasource_secret_variables,
    resolve_datasource_oauth_client,
    transform_secret_fields,
)
from services.data_source.credential_gateway import (
    DatasourceCredentialCodec,
    DatasourceCredentialError,
    DatasourceCredentialNotFoundError,
    DatasourceCredentialRefresher,
    DatasourceCredentialUnavailableError,
    DatasourceProviderCredentialStore,
    resolve_credential_snapshot,
    resolve_stored_notion_access_token,
)
from services.data_source.entities.credential import DatasourceCredentialRecord

logger = logging.getLogger(__name__)


class DatasourceCredentialValidationError(Exception):
    """Validation failed before any credential changes could be saved."""


class DatasourceCredentialRejectedError(DatasourceCredentialValidationError):
    def __init__(self, provider_message: str | None) -> None:
        """Keep an optional user-safe provider hint for a declared rejection."""
        super().__init__("Datasource credential validation failed")
        self.provider_message = provider_message


class DatasourceCredentialRateLimitedError(DatasourceCredentialValidationError):
    """The provider reported a rate limit during validation."""


class DatasourceCredentialValidationUnavailableError(DatasourceCredentialValidationError):
    """The provider did not confirm that the credentials are valid."""


def _mentions_credential(message: str, credentials: Mapping[str, object]) -> bool:
    """Check whether the provider message echoes a submitted credential string."""
    values = list(credentials.values())
    while values:
        value = values.pop()
        if isinstance(value, str) and value and value in message:
            return True
        if isinstance(value, Mapping):
            values.extend(value.values())
        elif isinstance(value, list):
            values.extend(value)
    return False


def _safe_credential_validation_message(message: object, credentials: Mapping[str, object]) -> str | None:
    """Return a short displayable hint, or None if it may expose internal data."""
    if not isinstance(message, str):
        return None
    message = message.strip()
    if (
        not message
        or not message.isprintable()
        or len(message) > 256
        or message.startswith(("{", "["))
        or "traceback" in message.lower()
        or _mentions_credential(message, credentials)
    ):
        return None
    return message


def get_current_user():
    from libs.login import current_user
    from models.account import Account
    from models.model import EndUser

    try:
        user_object = current_user._get_current_object()
    except AttributeError:
        # Handle case where current_user might not be a LocalProxy in test environments
        user_object = current_user

    if not isinstance(user_object, (Account, EndUser)):
        raise TypeError(f"current_user must be Account or EndUser, got {type(user_object).__name__}")
    return current_user


class DatasourceProviderService:
    """
    Datasource provider credentials and authorization management.
    """

    def __init__(
        self,
        *,
        credentials: DatasourceProviderCredentialStore,
        codec: DatasourceCredentialCodec,
        refresher: DatasourceCredentialRefresher,
        refresh_lock: CredentialRefreshLock,
        provider_manager: PluginDatasourceManager,
    ) -> None:
        self._credentials = credentials
        self._codec = codec
        self._refresher = refresher
        self._refresh_lock = refresh_lock
        self.provider_manager = provider_manager

    def get_stored_notion_access_token(self, *, tenant_id: str, credential_id: str | None) -> str:
        """Resolve a saved Notion credential, or the integration token for legacy sources without an ID."""

        def load_token(saved_id: str) -> str:
            credentials = self.get_datasource_credentials(
                tenant_id=tenant_id,
                credential_id=saved_id,
                provider="notion_datasource",
                plugin_id="langgenius/notion_datasource",
            )
            token = credentials.get("integration_secret") if credentials else None
            if not isinstance(token, str) or not token:
                raise ValueError(f"No notion credential found for tenant {tenant_id} and credential {saved_id}")
            return token

        return resolve_stored_notion_access_token(
            credential_id=credential_id,
            load_token=load_token,
            integration_token=dify_config.NOTION_INTEGRATION_TOKEN,
        )

    def remove_oauth_custom_client_params(self, tenant_id: str, datasource_provider_id: DatasourceProviderID):
        """
        remove oauth custom client params
        """
        with sessionmaker(bind=db.engine).begin() as session:
            session.execute(
                delete(DatasourceOauthTenantParamConfig).where(
                    DatasourceOauthTenantParamConfig.tenant_id == tenant_id,
                    DatasourceOauthTenantParamConfig.provider == datasource_provider_id.provider_name,
                    DatasourceOauthTenantParamConfig.plugin_id == datasource_provider_id.plugin_id,
                )
            )

    def decrypt_datasource_provider_credentials(
        self,
        tenant_id: str,
        datasource_provider: DatasourceProvider | DatasourceCredentialRecord,
        plugin_id: str,
        provider: str,
        *,
        provider_declaration: PluginDatasourceProviderEntity | None = None,
    ) -> dict[str, Any]:
        encrypted_credentials = datasource_provider.encrypted_credentials
        credential_secret_variables = self.extract_secret_variables(
            tenant_id=tenant_id,
            provider_id=f"{plugin_id}/{provider}",
            credential_type=CredentialType.of(datasource_provider.auth_type),
            provider_declaration=provider_declaration,
        )
        return transform_secret_fields(
            tenant_id, encrypted_credentials, credential_secret_variables, encrypter.decrypt_token
        )

    def encrypt_datasource_provider_credentials(
        self,
        tenant_id: str,
        provider: str,
        plugin_id: str,
        raw_credentials: Mapping[str, Any],
        datasource_provider: DatasourceProvider | DatasourceCredentialRecord,
        *,
        provider_declaration: PluginDatasourceProviderEntity | None = None,
    ) -> dict[str, Any]:
        provider_credential_secret_variables = self.extract_secret_variables(
            tenant_id=tenant_id,
            provider_id=f"{plugin_id}/{provider}",
            credential_type=CredentialType.of(datasource_provider.auth_type),
            provider_declaration=provider_declaration,
        )
        return transform_secret_fields(
            tenant_id, raw_credentials, provider_credential_secret_variables, encrypter.encrypt_token
        )

    def get_datasource_credentials(
        self,
        tenant_id: str,
        provider: str,
        plugin_id: str,
        credential_id: str | None = None,
        current_user: Any | None = None,
    ) -> dict[str, Any]:
        """
        Return decrypted datasource credentials.

        If the stored credential is expired or about to expire, this method refreshes
        it through plugin-daemon and persists the refreshed credential before returning.
        """
        record = self._credentials.get_provider_credential(
            workspace_id=tenant_id, provider=provider, plugin_id=plugin_id, credential_id=credential_id
        )
        if record is None:
            return {}
        return self._resolve_provider_credentials(record, current_user=current_user)

    def _resolve_provider_credentials(
        self, record: DatasourceCredentialRecord, *, current_user: Any | None = None
    ) -> dict[str, Any]:
        """Resolve through the same refresh policy and lease as actor and stored-document callers."""

        def load_latest() -> DatasourceCredentialRecord:
            latest = self._credentials.get_provider_credential(
                workspace_id=record.workspace_id,
                provider=record.provider,
                plugin_id=record.plugin_id,
                credential_id=record.id,
            )
            if latest is None:
                raise DatasourceCredentialNotFoundError()
            return latest

        actor_id = current_user.id if current_user is not None else None
        if (
            actor_id is None
            and record.owner_id is None
            and credential_needs_refresh(record.expires_at, now=time.time())
        ):
            actor_id = get_current_user().id
        try:
            return resolve_credential_snapshot(
                record,
                actor_id=actor_id,
                codec=self._codec,
                refresher=self._refresher,
                update=self._credentials.update_if_unchanged,
                load_latest=load_latest,
                refresh_lock=self._refresh_lock,
                now=time.time,
            )
        except DatasourceCredentialError as error:
            raise DatasourceCredentialUnavailableError(
                f"Failed to refresh datasource credentials for provider {record.provider}"
                f" (credential: {record.name or record.id}): {error}"
            ) from error

    def get_all_datasource_credentials_by_provider(
        self,
        tenant_id: str,
        provider: str,
        plugin_id: str,
    ) -> list[dict[str, Any]]:
        """
        Return all decrypted datasource credentials for a provider.

        Expired credentials are refreshed independently. A failed credential refresh is
        logged and skipped so one broken authorization does not block other credentials.
        """
        datasource_providers = self._credentials.list_provider_credentials(
            workspace_id=tenant_id, provider=provider, plugin_id=plugin_id
        )
        credentials = []
        for datasource_provider in datasource_providers:
            try:
                credentials.append(self._resolve_provider_credentials(datasource_provider))
            except Exception:
                logger.exception(
                    "Skipping datasource credentials for provider %s after refresh or decrypt failure",
                    provider,
                    extra={"tenant_id": tenant_id, "plugin_id": plugin_id, "credential_id": datasource_provider.id},
                )
        return credentials

    def update_datasource_provider_name(
        self, tenant_id: str, datasource_provider_id: DatasourceProviderID, name: str, credential_id: str
    ):
        """
        update datasource provider name
        """
        with sessionmaker(bind=db.engine).begin() as session:
            target_provider = session.scalar(
                select(DatasourceProvider)
                .where(
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.id == credential_id,
                    DatasourceProvider.provider == datasource_provider_id.provider_name,
                    DatasourceProvider.plugin_id == datasource_provider_id.plugin_id,
                )
                .limit(1)
            )
            if target_provider is None:
                raise ValueError("provider not found")

            if target_provider.name == name:
                return

            # check name is exist
            if (
                session.scalar(
                    select(func.count(DatasourceProvider.id)).where(
                        DatasourceProvider.tenant_id == tenant_id,
                        DatasourceProvider.name == name,
                        DatasourceProvider.provider == datasource_provider_id.provider_name,
                        DatasourceProvider.plugin_id == datasource_provider_id.plugin_id,
                    )
                )
                or 0
            ) > 0:
                raise ValueError("Authorization name is already exists")

            target_provider.name = name
        return

    def set_default_datasource_provider(
        self, tenant_id: str, datasource_provider_id: DatasourceProviderID, credential_id: str
    ):
        """
        set default datasource provider
        """
        with sessionmaker(bind=db.engine).begin() as session:
            # get provider
            target_provider = session.scalar(
                select(DatasourceProvider)
                .where(
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.id == credential_id,
                    DatasourceProvider.provider == datasource_provider_id.provider_name,
                    DatasourceProvider.plugin_id == datasource_provider_id.plugin_id,
                )
                .limit(1)
            )
            if target_provider is None:
                raise ValueError("provider not found")

            # clear default provider
            session.execute(
                update(DatasourceProvider)
                .where(
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.provider == target_provider.provider,
                    DatasourceProvider.plugin_id == target_provider.plugin_id,
                    DatasourceProvider.is_default.is_(True),
                )
                .values(is_default=False)
                .execution_options(synchronize_session=False)
            )

            # set new default provider
            target_provider.is_default = True
        return {"result": "success"}

    def setup_oauth_custom_client_params(
        self,
        tenant_id: str,
        datasource_provider_id: DatasourceProviderID,
        client_params: dict[str, Any] | None,
        enabled: bool | None,
    ):
        """
        setup oauth custom client params
        """
        if client_params is None and enabled is None:
            return
        with sessionmaker(bind=db.engine).begin() as session:
            tenant_oauth_client_params = session.scalar(
                select(DatasourceOauthTenantParamConfig)
                .where(
                    DatasourceOauthTenantParamConfig.tenant_id == tenant_id,
                    DatasourceOauthTenantParamConfig.provider == datasource_provider_id.provider_name,
                    DatasourceOauthTenantParamConfig.plugin_id == datasource_provider_id.plugin_id,
                )
                .limit(1)
            )

            if not tenant_oauth_client_params:
                tenant_oauth_client_params = DatasourceOauthTenantParamConfig(
                    tenant_id=tenant_id,
                    provider=datasource_provider_id.provider_name,
                    plugin_id=datasource_provider_id.plugin_id,
                    client_params={},
                    enabled=False,
                )
                session.add(tenant_oauth_client_params)

            if client_params is not None:
                encrypter, _ = self.get_oauth_encrypter(tenant_id, datasource_provider_id)
                original_params = (
                    encrypter.decrypt(tenant_oauth_client_params.client_params) if tenant_oauth_client_params else {}
                )
                new_params: dict[str, Any] = {
                    key: value if value != HIDDEN_VALUE else original_params.get(key, UNKNOWN_VALUE)
                    for key, value in client_params.items()
                }
                tenant_oauth_client_params.client_params = dict(encrypter.encrypt(new_params))

            if enabled is not None:
                tenant_oauth_client_params.enabled = enabled

    def is_system_oauth_params_exist(self, datasource_provider_id: DatasourceProviderID) -> bool:
        """
        check if system oauth params exist
        """
        with Session(db.engine).no_autoflush as session:
            return (
                session.scalar(
                    select(DatasourceOauthParamConfig)
                    .where(
                        DatasourceOauthParamConfig.provider == datasource_provider_id.provider_name,
                        DatasourceOauthParamConfig.plugin_id == datasource_provider_id.plugin_id,
                    )
                    .limit(1)
                )
                is not None
            )

    def is_tenant_oauth_params_enabled(
        self, tenant_id: str, datasource_provider_id: DatasourceProviderID, *, session: Session
    ) -> bool:
        """
        check if tenant oauth params is enabled
        """
        return (
            session.scalar(
                select(func.count(DatasourceOauthTenantParamConfig.id)).where(
                    DatasourceOauthTenantParamConfig.tenant_id == tenant_id,
                    DatasourceOauthTenantParamConfig.provider == datasource_provider_id.provider_name,
                    DatasourceOauthTenantParamConfig.plugin_id == datasource_provider_id.plugin_id,
                    DatasourceOauthTenantParamConfig.enabled.is_(True),
                )
            )
            or 0
        ) > 0

    def get_tenant_oauth_client(
        self,
        tenant_id: str,
        datasource_provider_id: DatasourceProviderID,
        mask: bool = False,
        *,
        session: Session,
    ) -> Mapping[str, Any] | None:
        """
        get tenant oauth client
        """
        tenant_oauth_client_params = session.scalar(
            select(DatasourceOauthTenantParamConfig)
            .where(
                DatasourceOauthTenantParamConfig.tenant_id == tenant_id,
                DatasourceOauthTenantParamConfig.provider == datasource_provider_id.provider_name,
                DatasourceOauthTenantParamConfig.plugin_id == datasource_provider_id.plugin_id,
            )
            .limit(1)
        )
        if tenant_oauth_client_params:
            encrypter, _ = self.get_oauth_encrypter(tenant_id, datasource_provider_id)
            if mask:
                return encrypter.mask_plugin_credentials(encrypter.decrypt(tenant_oauth_client_params.client_params))
            else:
                return encrypter.decrypt(tenant_oauth_client_params.client_params)
        return None

    def get_oauth_encrypter(
        self, tenant_id: str, datasource_provider_id: DatasourceProviderID
    ) -> tuple[ProviderConfigEncrypter, ProviderConfigCache]:
        """
        get oauth encrypter
        """
        datasource_provider = self.provider_manager.fetch_datasource_provider(
            tenant_id=tenant_id, provider_id=str(datasource_provider_id)
        )
        if not datasource_provider.declaration.oauth_schema:
            raise ValueError("Datasource provider oauth schema not found")

        client_schema = datasource_provider.declaration.oauth_schema.client_schema
        return create_provider_encrypter(
            tenant_id=tenant_id,
            config=[x.to_basic_provider_config() for x in client_schema],
            cache=NoOpProviderCredentialCache(),
        )

    def get_oauth_client(
        self,
        tenant_id: str,
        datasource_provider_id: DatasourceProviderID,
        *,
        provider_declaration: PluginDatasourceProviderEntity | None = None,
    ) -> PluginOAuthClientConfig | None:
        """
        get oauth client
        """
        config = self._credentials.get_oauth_client_config(
            workspace_id=tenant_id,
            provider=datasource_provider_id.provider_name,
            plugin_id=datasource_provider_id.plugin_id,
        )
        try:
            return resolve_datasource_oauth_client(
                config,
                workspace_id=tenant_id,
                provider_id=datasource_provider_id,
                provider_manager=self.provider_manager,
                provider_declaration=provider_declaration,
            )
        except DatasourceCredentialError as error:
            raise ValueError(
                f"Please configure oauth client params(system/tenant) for {datasource_provider_id}"
            ) from error

    @staticmethod
    def generate_next_datasource_provider_name(
        tenant_id: str, provider_id: DatasourceProviderID, credential_type: CredentialType, *, session: Session
    ) -> str:
        db_providers = session.scalars(
            select(DatasourceProvider).where(
                DatasourceProvider.tenant_id == tenant_id,
                DatasourceProvider.provider == provider_id.provider_name,
                DatasourceProvider.plugin_id == provider_id.plugin_id,
            )
        ).all()
        return generate_incremental_name(
            [provider.name for provider in db_providers],
            f"{credential_type.get_name()}",
        )

    def reauthorize_datasource_oauth_provider(
        self,
        name: str | None,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        avatar_url: str | None,
        expire_at: int,
        credentials: dict[str, Any],
        credential_id: str,
    ) -> None:
        """
        update datasource oauth provider
        """
        with sessionmaker(bind=db.engine).begin() as session:
            lock = f"datasource_provider_create_lock:{tenant_id}_{provider_id}_{CredentialType.OAUTH2.value}"
            with redis_client.lock(lock, timeout=20):
                target_provider = session.scalar(
                    select(DatasourceProvider)
                    .where(DatasourceProvider.id == credential_id, DatasourceProvider.tenant_id == tenant_id)
                    .limit(1)
                )
                if target_provider is None:
                    raise ValueError("provider not found")

                db_provider_name = name
                if not db_provider_name:
                    db_provider_name = target_provider.name
                else:
                    name_conflict = (
                        session.scalar(
                            select(func.count(DatasourceProvider.id)).where(
                                DatasourceProvider.tenant_id == tenant_id,
                                DatasourceProvider.name == db_provider_name,
                                DatasourceProvider.provider == provider_id.provider_name,
                                DatasourceProvider.plugin_id == provider_id.plugin_id,
                                DatasourceProvider.auth_type == CredentialType.OAUTH2.value,
                            )
                        )
                        or 0
                    )
                    if name_conflict > 0:
                        db_provider_name = generate_incremental_name(
                            [
                                provider.name
                                for provider in session.scalars(
                                    select(DatasourceProvider).where(
                                        DatasourceProvider.tenant_id == tenant_id,
                                        DatasourceProvider.provider == provider_id.provider_name,
                                        DatasourceProvider.plugin_id == provider_id.plugin_id,
                                    )
                                ).all()
                            ],
                            db_provider_name,
                        )

                provider_credential_secret_variables = self.extract_secret_variables(
                    tenant_id=tenant_id, provider_id=f"{provider_id}", credential_type=CredentialType.OAUTH2
                )
                for key, value in credentials.items():
                    if key in provider_credential_secret_variables:
                        credentials[key] = encrypter.encrypt_token(tenant_id, value)

                target_provider.expires_at = expire_at
                target_provider.encrypted_credentials = credentials
                target_provider.avatar_url = avatar_url or target_provider.avatar_url

    def add_datasource_oauth_provider(
        self,
        name: str | None,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        avatar_url: str | None,
        expire_at: int,
        credentials: dict[str, Any],
        user_id: str | None = None,
        visibility: PermissionEnum | None = None,
    ) -> None:
        """
        add datasource oauth provider.

        ``user_id`` is the creator whose visibility choice this credential is
        scoped to. When ``visibility`` is only_me the row is visible only to
        this creator; ``all_team_members`` shares it workspace-wide.
        Callers that omit ``user_id``/``visibility`` fall back to the previous
        team-wide default (matches how the DB column defaults).
        """
        # partial_members isn't supported for plugin credentials (matches the
        # tool + api-key paths); collapse it to ALL_TEAM so we never persist
        # an unreachable value here.
        if visibility == PermissionEnum.PARTIAL_TEAM:
            visibility = PermissionEnum.ALL_TEAM
        credential_type = CredentialType.OAUTH2
        with sessionmaker(bind=db.engine).begin() as session:
            lock = f"datasource_provider_create_lock:{tenant_id}_{provider_id}_{credential_type.value}"
            with redis_client.lock(lock, timeout=60):
                db_provider_name = name
                if not db_provider_name:
                    db_provider_name = self.generate_next_datasource_provider_name(
                        session=session,
                        tenant_id=tenant_id,
                        provider_id=provider_id,
                        credential_type=credential_type,
                    )
                else:
                    if (
                        session.scalar(
                            select(func.count(DatasourceProvider.id)).where(
                                DatasourceProvider.tenant_id == tenant_id,
                                DatasourceProvider.name == db_provider_name,
                                DatasourceProvider.provider == provider_id.provider_name,
                                DatasourceProvider.plugin_id == provider_id.plugin_id,
                                DatasourceProvider.auth_type == credential_type.value,
                            )
                        )
                        or 0
                    ) > 0:
                        db_provider_name = generate_incremental_name(
                            [
                                provider.name
                                for provider in session.scalars(
                                    select(DatasourceProvider).where(
                                        DatasourceProvider.tenant_id == tenant_id,
                                        DatasourceProvider.provider == provider_id.provider_name,
                                        DatasourceProvider.plugin_id == provider_id.plugin_id,
                                    )
                                ).all()
                            ],
                            db_provider_name,
                        )

                provider_credential_secret_variables = self.extract_secret_variables(
                    tenant_id=tenant_id, provider_id=f"{provider_id}", credential_type=credential_type
                )
                for key, value in credentials.items():
                    if key in provider_credential_secret_variables:
                        credentials[key] = encrypter.encrypt_token(tenant_id, value)

                datasource_provider_kwargs: dict[str, Any] = {
                    "tenant_id": tenant_id,
                    "name": db_provider_name,
                    "provider": provider_id.provider_name,
                    "plugin_id": provider_id.plugin_id,
                    "auth_type": credential_type.value,
                    "encrypted_credentials": credentials,
                    "avatar_url": avatar_url or "default",
                    "expires_at": expire_at,
                }
                if user_id is not None:
                    datasource_provider_kwargs["user_id"] = user_id
                if visibility is not None:
                    datasource_provider_kwargs["visibility"] = visibility
                datasource_provider = DatasourceProvider(**datasource_provider_kwargs)
                session.add(datasource_provider)

    def _fetch_provider_for_credential_validation(
        self, tenant_id: str, provider_id: str
    ) -> PluginDatasourceProviderEntity:
        """Resolve the installed provider, or report validation unavailable on daemon failure."""
        try:
            return self.provider_manager.fetch_datasource_provider(tenant_id=tenant_id, provider_id=provider_id)
        except (PluginDaemonError, PluginDaemonInnerError, ValueError) as error:
            raise DatasourceCredentialValidationUnavailableError() from error

    def _validate_api_key_credentials(
        self,
        *,
        tenant_id: str,
        provider: str,
        plugin_id: str,
        credentials: dict[str, Any],
        provider_declaration: PluginDatasourceProviderEntity,
    ) -> None:
        """Require confirmation from the installed provider before the caller can persist credentials."""
        user_id = get_current_user().id
        try:
            verified = self.provider_manager.validate_provider_credentials(
                tenant_id=tenant_id,
                user_id=user_id,
                provider=provider,
                plugin_id=plugin_id,
                credentials=credentials,
                plugin_unique_identifier=provider_declaration.plugin_unique_identifier,
            )
        except InvokeRateLimitError as error:
            raise DatasourceCredentialRateLimitedError() from error
        except (CredentialsValidateFailedError, InvokeAuthorizationError) as error:
            raise DatasourceCredentialRejectedError(
                _safe_credential_validation_message(str(error), credentials)
            ) from error
        except PluginInvokeError as error:
            if error.get_error_type() in (
                "ToolProviderCredentialValidationError",
                "DatasourceCredentialValidationError",
            ):
                message = error.get_error_message()
                detail = None if message in ("unknown", error.description) else message
                raise DatasourceCredentialRejectedError(
                    _safe_credential_validation_message(detail, credentials)
                ) from error
            raise DatasourceCredentialValidationUnavailableError() from error
        except Exception as error:
            raise DatasourceCredentialValidationUnavailableError() from error
        if verified is not True:
            raise DatasourceCredentialValidationUnavailableError()

    def add_datasource_api_key_provider(
        self,
        name: str | None,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        credentials: dict[str, Any],
    ) -> None:
        """
        validate datasource provider credentials and save them as a new API key credential.

        :param name: credential name; if None or empty, a default name is generated
        :param tenant_id: workspace id
        :param provider_id: datasource provider id
        :param credentials: API key credentials; secret values are encrypted in place before they are saved
        """
        provider_name = provider_id.provider_name
        plugin_id = provider_id.plugin_id
        provider_declaration = self._fetch_provider_for_credential_validation(tenant_id, str(provider_id))

        with sessionmaker(bind=db.engine).begin() as session:
            lock = f"datasource_provider_create_lock:{tenant_id}_{provider_id}_{CredentialType.API_KEY}"
            with redis_client.lock(lock, timeout=20):
                db_provider_name = name or self.generate_next_datasource_provider_name(
                    session=session,
                    tenant_id=tenant_id,
                    provider_id=provider_id,
                    credential_type=CredentialType.API_KEY,
                )

                # check name is exist
                if (
                    session.scalar(
                        select(func.count(DatasourceProvider.id)).where(
                            DatasourceProvider.tenant_id == tenant_id,
                            DatasourceProvider.plugin_id == plugin_id,
                            DatasourceProvider.provider == provider_name,
                            DatasourceProvider.name == db_provider_name,
                        )
                    )
                    or 0
                ) > 0:
                    raise ValueError("Authorization name is already exists")

                self._validate_api_key_credentials(
                    tenant_id=tenant_id,
                    provider=provider_name,
                    plugin_id=plugin_id,
                    credentials=credentials,
                    provider_declaration=provider_declaration,
                )

                provider_credential_secret_variables = self.extract_secret_variables(
                    tenant_id=tenant_id,
                    provider_id=f"{provider_id}",
                    credential_type=CredentialType.API_KEY,
                    provider_declaration=provider_declaration,
                )
                for key, value in credentials.items():
                    if key in provider_credential_secret_variables:
                        # if send [__HIDDEN__] in secret input, it will be same as original value
                        credentials[key] = encrypter.encrypt_token(tenant_id, value)
                datasource_provider = DatasourceProvider(
                    tenant_id=tenant_id,
                    name=db_provider_name,
                    provider=provider_name,
                    plugin_id=plugin_id,
                    auth_type=CredentialType.API_KEY,
                    encrypted_credentials=credentials,
                )
                session.add(datasource_provider)

    def extract_secret_variables(
        self,
        tenant_id: str,
        provider_id: str,
        credential_type: CredentialType,
        *,
        provider_declaration: PluginDatasourceProviderEntity | None = None,
    ) -> list[str]:
        """
        Extract secret input form variables.

        :param tenant_id: workspace id
        :param provider_id: datasource provider id
        :param credential_type: credential type, API key or OAuth2
        :param provider_declaration: provider declaration; if None, it is fetched with provider_id
        :return: names of the secret input variables in the credential schema for credential_type
        """
        if credential_type not in (CredentialType.API_KEY, CredentialType.OAUTH2):
            raise ValueError(f"Invalid credential type: {credential_type}")
        try:
            return list(
                datasource_secret_variables(
                    self.provider_manager,
                    tenant_id,
                    provider_id,
                    credential_type,
                    provider_declaration=provider_declaration,
                )
            )
        except DatasourceCredentialError as error:
            raise ValueError(str(error)) from error

    def list_datasource_credentials(
        self,
        tenant_id: str,
        provider: str,
        plugin_id: str,
        user: "Account | None" = None,
        *,
        credential_query: CredentialQuery,
    ) -> list[dict]:
        """
        list datasource credentials with obfuscated sensitive fields,
        filtered by visibility.

        :param tenant_id: workspace id
        :param provider: provider name
        :param plugin_id: plugin id
        :param user: current viewer; administrator roles do not bypass credential visibility
        :return:
        """
        datasource_providers = credential_query.list_datasources(
            workspace_id=tenant_id, provider=provider, plugin_id=plugin_id, actor_id=user.id if user else None
        )
        copy_credentials_list = []
        for datasource_provider in datasource_providers:
            encrypted_credentials = datasource_provider.encrypted_credentials
            # Get provider credential secret variables
            credential_secret_variables = self.extract_secret_variables(
                tenant_id=tenant_id,
                provider_id=f"{plugin_id}/{provider}",
                credential_type=CredentialType.of(datasource_provider.auth_type),
            )

            # Obfuscate provider credentials
            copy_credentials = dict(encrypted_credentials)
            for key, value in copy_credentials.items():
                if key in credential_secret_variables:
                    copy_credentials[key] = encrypter.obfuscated_token(cast(str, value))
            copy_credentials_list.append(
                {
                    "credential": copy_credentials,
                    "type": datasource_provider.auth_type,
                    "name": datasource_provider.name,
                    "avatar_url": datasource_provider.avatar_url,
                    "id": datasource_provider.id,
                    "is_default": datasource_provider.is_default,
                }
            )

        return copy_credentials_list

    def get_all_datasource_credentials(
        self, tenant_id: str, *, session: Session, credential_query: CredentialQuery, user: "Account | None" = None
    ) -> list[dict]:
        """
        get datasource credentials.

        ``user`` is threaded through to ``list_datasource_credentials`` so the
        embedded ``credentials_list`` per datasource is filtered by
        per-credential visibility. Callers that omit it (background /
        maintenance jobs) get the pre-visibility behavior of returning every
        credential in the workspace.
        """
        # get all plugin providers
        manager = PluginDatasourceManager()
        datasources = manager.fetch_installed_datasource_providers(tenant_id)
        datasource_credentials = []
        for datasource in datasources:
            datasource_provider_id = DatasourceProviderID(f"{datasource.plugin_id}/{datasource.provider}")
            credentials = self.list_datasource_credentials(
                tenant_id=tenant_id,
                provider=datasource.provider,
                plugin_id=datasource.plugin_id,
                user=user,
                credential_query=credential_query,
            )
            redirect_uri = (
                f"{dify_config.CONSOLE_API_URL}/console/api/oauth/plugin/{datasource_provider_id}/datasource/callback"
            )
            datasource_credentials.append(
                {
                    "provider": datasource.provider,
                    "plugin_id": datasource.plugin_id,
                    "plugin_unique_identifier": datasource.plugin_unique_identifier,
                    "icon": datasource.declaration.identity.icon,
                    "name": datasource.declaration.identity.name.split("/")[-1],
                    "label": datasource.declaration.identity.label.model_dump(),
                    "description": datasource.declaration.identity.description.model_dump(),
                    "author": datasource.declaration.identity.author,
                    "credentials_list": credentials,
                    "credential_schema": [
                        credential.model_dump() for credential in datasource.declaration.credentials_schema
                    ],
                    "oauth_schema": {
                        "client_schema": [
                            client_schema.model_dump()
                            for client_schema in datasource.declaration.oauth_schema.client_schema
                        ],
                        "credentials_schema": [
                            credential_schema.model_dump()
                            for credential_schema in datasource.declaration.oauth_schema.credentials_schema
                        ],
                        "oauth_custom_client_params": self.get_tenant_oauth_client(
                            tenant_id, datasource_provider_id, mask=True, session=session
                        ),
                        "is_oauth_custom_client_enabled": self.is_tenant_oauth_params_enabled(
                            tenant_id, datasource_provider_id, session=session
                        ),
                        "is_system_oauth_params_exists": self.is_system_oauth_params_exist(datasource_provider_id),
                        "redirect_uri": redirect_uri,
                    }
                    if datasource.declaration.oauth_schema
                    else None,
                }
            )
        return datasource_credentials

    def get_hard_code_datasource_credentials(
        self, tenant_id: str, *, session: Session, credential_query: CredentialQuery, user: "Account | None" = None
    ) -> list[dict]:
        """
        get hard code datasource credentials.

        ``user`` is threaded through to ``list_datasource_credentials`` so
        credentials in the returned envelope are visibility-filtered.
        """
        # get all plugin providers
        manager = PluginDatasourceManager()
        datasources = manager.fetch_installed_datasource_providers(tenant_id)
        datasource_credentials = []
        for datasource in datasources:
            if datasource.plugin_id in [
                "langgenius/firecrawl_datasource",
                "langgenius/notion_datasource",
                "langgenius/jina_datasource",
                "watercrawl/watercrawl_datasource",
            ]:
                datasource_provider_id = DatasourceProviderID(f"{datasource.plugin_id}/{datasource.provider}")
                credentials = self.list_datasource_credentials(
                    tenant_id=tenant_id,
                    provider=datasource.provider,
                    plugin_id=datasource.plugin_id,
                    user=user,
                    credential_query=credential_query,
                )
                redirect_uri = (
                    f"{dify_config.CONSOLE_API_URL}/console/api/oauth/plugin/"
                    f"{datasource_provider_id}/datasource/callback"
                )
                datasource_credentials.append(
                    {
                        "provider": datasource.provider,
                        "plugin_id": datasource.plugin_id,
                        "plugin_unique_identifier": datasource.plugin_unique_identifier,
                        "icon": datasource.declaration.identity.icon,
                        "name": datasource.declaration.identity.name.split("/")[-1],
                        "label": datasource.declaration.identity.label.model_dump(),
                        "description": datasource.declaration.identity.description.model_dump(),
                        "author": datasource.declaration.identity.author,
                        "credentials_list": credentials,
                        "credential_schema": [
                            credential.model_dump() for credential in datasource.declaration.credentials_schema
                        ],
                        "oauth_schema": {
                            "client_schema": [
                                client_schema.model_dump()
                                for client_schema in datasource.declaration.oauth_schema.client_schema
                            ],
                            "credentials_schema": [
                                credential_schema.model_dump()
                                for credential_schema in datasource.declaration.oauth_schema.credentials_schema
                            ],
                            "oauth_custom_client_params": self.get_tenant_oauth_client(
                                tenant_id, datasource_provider_id, mask=True, session=session
                            ),
                            "is_oauth_custom_client_enabled": self.is_tenant_oauth_params_enabled(
                                tenant_id, datasource_provider_id, session=session
                            ),
                            "is_system_oauth_params_exists": self.is_system_oauth_params_exist(datasource_provider_id),
                            "redirect_uri": redirect_uri,
                        }
                        if datasource.declaration.oauth_schema
                        else None,
                    }
                )
        return datasource_credentials

    def get_real_datasource_credentials(
        self, tenant_id: str, provider: str, plugin_id: str, *, session: Session
    ) -> list[dict]:
        """
        get datasource credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param plugin_id: plugin id
        :param session: database session
        :return: credentials with decrypted secret values, and the credential type of each
        """
        # Get all provider configurations of the current workspace
        datasource_providers: list[DatasourceProvider] = list(
            session.scalars(
                select(DatasourceProvider).where(
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.provider == provider,
                    DatasourceProvider.plugin_id == plugin_id,
                )
            ).all()
        )
        if not datasource_providers:
            return []
        copy_credentials_list = []
        for datasource_provider in datasource_providers:
            encrypted_credentials = datasource_provider.encrypted_credentials
            # Get provider credential secret variables
            credential_secret_variables = self.extract_secret_variables(
                tenant_id=tenant_id,
                provider_id=f"{plugin_id}/{provider}",
                credential_type=CredentialType.of(datasource_provider.auth_type),
            )

            # Decrypt secret credential values
            copy_credentials = encrypted_credentials.copy()
            for key, value in copy_credentials.items():
                if key in credential_secret_variables:
                    copy_credentials[key] = encrypter.decrypt_token(tenant_id, value)
            copy_credentials_list.append(
                {
                    "credentials": copy_credentials,
                    "type": datasource_provider.auth_type,
                }
            )

        return copy_credentials_list

    def update_datasource_credentials(
        self,
        tenant_id: str,
        auth_id: str,
        provider: str,
        plugin_id: str,
        credentials: dict[str, Any] | None,
        name: str | None,
    ) -> None:
        """
        update datasource credentials.
        """

        provider_declaration = (
            self._fetch_provider_for_credential_validation(tenant_id, f"{plugin_id}/{provider}")
            if credentials
            else None
        )
        with sessionmaker(bind=db.engine).begin() as session:
            datasource_provider = session.scalar(
                select(DatasourceProvider)
                .where(
                    DatasourceProvider.tenant_id == tenant_id,
                    DatasourceProvider.id == auth_id,
                    DatasourceProvider.provider == provider,
                    DatasourceProvider.plugin_id == plugin_id,
                )
                .limit(1)
            )
            if not datasource_provider:
                raise ValueError("Datasource provider not found")
            # update name
            if name and name != datasource_provider.name:
                if (
                    session.scalar(
                        select(func.count(DatasourceProvider.id)).where(
                            DatasourceProvider.tenant_id == tenant_id,
                            DatasourceProvider.name == name,
                            DatasourceProvider.provider == provider,
                            DatasourceProvider.plugin_id == plugin_id,
                        )
                    )
                    or 0
                ) > 0:
                    raise ValueError("Authorization name is already exists")
                datasource_provider.name = name

            # update credentials
            if credentials:
                assert provider_declaration is not None
                secret_variables = self.extract_secret_variables(
                    tenant_id=tenant_id,
                    provider_id=f"{plugin_id}/{provider}",
                    credential_type=CredentialType.of(datasource_provider.auth_type),
                    provider_declaration=provider_declaration,
                )
                original_credentials = {
                    key: value if key not in secret_variables else encrypter.decrypt_token(tenant_id, value)
                    for key, value in datasource_provider.encrypted_credentials.items()
                }
                new_credentials = {
                    key: value if value != HIDDEN_VALUE else original_credentials.get(key, UNKNOWN_VALUE)
                    for key, value in credentials.items()
                }
                self._validate_api_key_credentials(
                    tenant_id=tenant_id,
                    provider=provider,
                    plugin_id=plugin_id,
                    credentials=new_credentials,
                    provider_declaration=provider_declaration,
                )

                encrypted_credentials = {}
                for key, value in new_credentials.items():
                    if key in secret_variables:
                        encrypted_credentials[key] = encrypter.encrypt_token(tenant_id, value)
                    else:
                        encrypted_credentials[key] = value

                datasource_provider.encrypted_credentials = encrypted_credentials

    def remove_datasource_credentials(
        self, tenant_id: str, auth_id: str, provider: str, plugin_id: str, *, session: Session
    ) -> None:
        """
        remove datasource credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param plugin_id: plugin id
        :return:
        """
        datasource_provider = session.scalar(
            select(DatasourceProvider)
            .where(
                DatasourceProvider.tenant_id == tenant_id,
                DatasourceProvider.id == auth_id,
                DatasourceProvider.provider == provider,
                DatasourceProvider.plugin_id == plugin_id,
            )
            .limit(1)
        )
        if datasource_provider:
            session.delete(datasource_provider)
            session.commit()
