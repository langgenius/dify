import time
from collections.abc import Callable
from typing import Any, Protocol

from configs import dify_config
from core.plugin.entities.plugin_daemon import CredentialType, PluginDatasourceProviderEntity
from core.plugin.impl.datasource import PluginDatasourceManager
from services.credentials.query import CredentialQuery
from services.credentials.refresh import (
    CredentialRefreshLock,
    credential_needs_refresh,
)
from services.data_source.credential_adapters import (
    datasource_secret_fields,
    mask_datasource_credential,
)
from services.data_source.credential_gateway import (
    ActorDatasourceCredentialResolver,
    DatasourceCredentialCodec,
    DatasourceCredentialError,
    DatasourceCredentialNotFoundError,
    DatasourceCredentialRefresher,
    DatasourceProviderCredentialStore,
    resolve_credential_snapshot,
    resolve_stored_notion_access_token,
)
from services.data_source.entities.credential import DatasourceCredentialRecord


class _CredentialActor(Protocol):
    @property
    def id(self) -> str: ...


class DatasourceProviderService:
    """
    Resolve stored datasource credentials for existing runtime consumers.
    """

    def __init__(
        self,
        *,
        credentials: DatasourceProviderCredentialStore,
        actor_credentials: ActorDatasourceCredentialResolver,
        codec: DatasourceCredentialCodec,
        refresher: DatasourceCredentialRefresher,
        refresh_lock: CredentialRefreshLock,
        provider_manager: PluginDatasourceManager,
        request_actor_id: Callable[[], str],
    ) -> None:
        self._credentials = credentials
        self._actor_credentials = actor_credentials
        self._codec = codec
        self._refresher = refresher
        self._refresh_lock = refresh_lock
        self.provider_manager = provider_manager
        self._request_actor_id = request_actor_id

    def get_stored_notion_access_token(self, *, tenant_id: str, credential_id: str | None) -> str:
        """Resolve a saved Notion credential, or the integration token for legacy sources without an ID."""

        def load_token(saved_id: str) -> str:
            if not saved_id:
                raise ValueError("Stored Notion credential ID is empty")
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

    def get_datasource_credentials(
        self,
        tenant_id: str,
        provider: str,
        plugin_id: str,
        credential_id: str | None = None,
        current_user: _CredentialActor | None = None,
        *,
        shared_only: bool = False,
    ) -> dict[str, Any]:
        """
        Resolve explicitly selected credentials within the requesting actor's visibility.
        A missing selection uses the shared workspace default.

        If the stored credential is expired or about to expire, this method refreshes
        it through plugin-daemon and persists the refreshed credential before returning.
        """
        if credential_id and (current_user is not None or shared_only):
            return self._actor_credentials.resolve(
                workspace_id=tenant_id,
                actor_id=current_user.id if current_user is not None else self._request_actor_id(),
                shared_only=shared_only,
                provider=provider,
                plugin_id=plugin_id,
                credential_id=credential_id,
            )
        record = self._credentials.get_provider_credential(
            workspace_id=tenant_id, provider=provider, plugin_id=plugin_id, credential_id=credential_id
        )
        if record is None:
            return {}
        return self._resolve_provider_credentials(record, current_user=current_user)

    def _resolve_provider_credentials(
        self, record: DatasourceCredentialRecord, *, current_user: _CredentialActor | None = None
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
            actor_id = self._request_actor_id()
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
            raise ValueError(
                f"Failed to refresh datasource credentials for provider {record.provider}"
                f" (credential: {record.name or record.id}): {error}"
            ) from error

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
                datasource_secret_fields(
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
        user: _CredentialActor | None = None,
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
        return [
            mask_datasource_credential(
                credential,
                self.extract_secret_variables(
                    tenant_id=tenant_id,
                    provider_id=f"{plugin_id}/{provider}",
                    credential_type=CredentialType.of(credential.auth_type),
                ),
            )
            for credential in datasource_providers
        ]
