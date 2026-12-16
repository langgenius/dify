"""Plugin and one-use OAuth context adapters for datasource authorization."""

from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from flask import Request
from pydantic import TypeAdapter
from werkzeug.test import EnvironBuilder

from configs import dify_config
from constants import HIDDEN_VALUE, UNKNOWN_VALUE
from core.helper import encrypter
from core.helper.provider_encryption import ProviderConfigEncrypter
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError, PluginDatasourceProviderEntity
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.exc import PluginDaemonError, PluginInvokeError
from core.plugin.impl.oauth import OAuthHandler
from core.plugin.utils.http_parser import serialize_request
from core.rbac import RBACPermission
from enums.account import TenantAccountRole
from enums.credentials import CredentialType
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeRateLimitError
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from models.provider_ids import DatasourceProviderID
from services.credentials.query import DatasourceCredentialListItem
from services.data_source.credential_adapters import (
    datasource_client_encrypter,
    datasource_secret_fields,
    mask_datasource_credential,
    resolve_datasource_oauth_client,
    transform_secret_fields,
)
from services.data_source.credential_gateway import DatasourceCredentialError
from services.data_source.entities.credential import DatasourceCredentialRecord, DatasourceOAuthClientConfigRecord
from services.data_source.entities.provider_auth import (
    DatasourceAuthError,
    DatasourceCredentialRateLimitedError,
    DatasourceCredentialRejectedError,
    DatasourceCredentialValidationUnavailableError,
    DatasourceOAuthContextError,
    DatasourceOAuthGrant,
    DatasourceOAuthState,
    DatasourceScope,
    datasource_oauth_callback_url,
)
from services.enterprise.rbac_service import RBACService
from services.plugin.dispatch_identity import PluginOAuthClientConfig
from services.plugin.oauth_service import OAuthProxyService

_state = TypeAdapter(DatasourceOAuthState)


class DatasourceCredentialManagementAccess:
    def __init__(
        self,
        active_member_role: Callable[[str, str], TenantAccountRole | None],
    ) -> None:
        self._active_member_role = active_member_role

    def __call__(self, workspace_id: str, actor_id: str) -> bool:
        """Require active membership and the current RBAC or workspace-role permission to write a grant."""
        role = self._active_member_role(workspace_id, actor_id)
        if role is None:
            return False
        if dify_config.RBAC_ENABLED:
            return RBACService.CheckAccess.check(workspace_id, actor_id, scene=RBACPermission.CREDENTIAL_MANAGE)
        return TenantAccountRole.is_editing_role(role)


class DatasourceProxyContexts:
    max_age = OAuthProxyService.__MAX_AGE__

    def create(self, state: DatasourceOAuthState) -> str:
        """Persist the initiating identity and provider in the existing one-use proxy context."""
        return OAuthProxyService.create_proxy_context(
            user_id=state.user_id,
            tenant_id=state.tenant_id,
            plugin_id=state.plugin_id,
            provider=state.provider,
            credential_id=state.credential_id,
            extra_data={"visibility": state.visibility, "plugin_unique_identifier": state.plugin_unique_identifier},
        )

    def consume(self, context_id: str) -> DatasourceOAuthState:
        try:
            return _state.validate_python(OAuthProxyService.use_proxy_context(context_id))
        except ValueError as error:
            raise DatasourceOAuthContextError(str(error)) from error

    def validate(self, state: DatasourceOAuthState, scope: DatasourceScope, identifier: str) -> None:
        """Require the same provider and installed package that initiated this attempt."""
        try:
            OAuthProxyService.validate_plugin_context(
                asdict(state), plugin_id=scope.plugin_id, provider=scope.provider, plugin_unique_identifier=identifier
            )
        except ValueError as error:
            raise DatasourceOAuthContextError(str(error)) from error


def _serialize_oauth_request(callback_url: str, query_string: bytes) -> bytes:
    """Rebuild a GET from the configured endpoint and encoded provider parameters for plugin dispatch."""
    if any(char in query_string for char in (b"\r", b"\n", b" ")):
        raise ValueError("Invalid OAuth callback query")
    url = urlsplit(callback_url)
    origin = f"{url.scheme}://{url.netloc}" if url.netloc else None
    with closing(
        EnvironBuilder(path=url.path, base_url=origin, query_string=query_string.decode(), method="GET")
    ) as builder:
        return serialize_request(Request(builder.get_environ()))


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


def _restore_hidden(values: Mapping[str, object], original: Mapping[str, object]) -> dict[str, object]:
    """Restore only echoed placeholders and retain the existing missing-key fallback."""
    return {key: original.get(key, UNKNOWN_VALUE) if value == HIDDEN_VALUE else value for key, value in values.items()}


@dataclass(frozen=True, slots=True)
class InstalledDatasourcePlugin:
    """Use one declaration for secret schemas, validation, authorization and package-pinned dispatch."""

    scope: DatasourceScope
    declaration: PluginDatasourceProviderEntity
    manager: PluginDatasourceManager
    oauth: OAuthHandler
    console_api_url: str

    @property
    def supports_oauth(self) -> bool:
        return self.declaration.declaration.oauth_schema is not None

    def _secrets(self, auth_type: CredentialType) -> dict[str, bool]:
        try:
            return datasource_secret_fields(
                self.manager,
                self.scope.workspace_id,
                self.scope.provider_id,
                auth_type,
                provider_declaration=self.declaration,
            )
        except DatasourceCredentialError as error:
            raise DatasourceAuthError(str(error)) from error

    def mask(self, credential: DatasourceCredentialListItem) -> dict[str, object]:
        """Project a visible credential with declared secrets obfuscated."""
        return mask_datasource_credential(credential, self._secrets(CredentialType.of(credential.auth_type)))

    def _client_codec(self) -> ProviderConfigEncrypter:
        schema = self.declaration.declaration.oauth_schema
        if schema is None:
            raise DatasourceAuthError("Datasource provider oauth schema not found")
        return datasource_client_encrypter(self.scope.workspace_id, schema)

    def describe(self, config: DatasourceOAuthClientConfigRecord | None) -> dict[str, object]:
        """Project the installed declaration, including masked custom parameters even when disabled."""
        declaration = self.declaration.declaration
        identity = declaration.identity
        oauth_schema = None
        if declaration.oauth_schema is not None and config is not None:
            params = None
            if config.encrypted_tenant_params is not None:
                codec = self._client_codec()
                params = codec.mask_plugin_credentials(codec.decrypt(dict(config.encrypted_tenant_params)))
            oauth_schema = {
                "client_schema": [item.model_dump() for item in declaration.oauth_schema.client_schema],
                "credentials_schema": [item.model_dump() for item in declaration.oauth_schema.credentials_schema],
                "oauth_custom_client_params": params,
                "is_oauth_custom_client_enabled": config.tenant_enabled,
                "is_system_oauth_params_exists": config.system_credentials is not None,
                "redirect_uri": datasource_oauth_callback_url(self.console_api_url, self.scope.provider_id),
            }
        return {
            "provider": self.scope.provider,
            "plugin_id": self.scope.plugin_id,
            "plugin_unique_identifier": self.declaration.plugin_unique_identifier,
            "icon": identity.icon,
            "name": identity.name.split("/")[-1],
            "label": identity.label.model_dump(),
            "description": identity.description.model_dump(),
            "author": identity.author,
            "credential_schema": [item.model_dump() for item in declaration.credentials_schema],
            "oauth_schema": oauth_schema,
        }

    def _encrypt(self, values: Mapping[str, object], secrets: Mapping[str, bool]) -> dict[str, object]:
        """Reject malformed secret inputs before they can be stored unencrypted."""
        for name, required in secrets.items():
            if name in values and (values[name] is not None or required) and not isinstance(values[name], str):
                raise DatasourceAuthError("Datasource credential secret values must be strings")
        return transform_secret_fields(self.scope.workspace_id, values, secrets, encrypter.encrypt_token)

    def prepare_credentials(
        self, actor_id: str, values: Mapping[str, object], original: DatasourceCredentialRecord | None
    ) -> Mapping[str, object]:
        """Restore masked edits, validate plaintext with the same package, and encrypt declared secrets."""
        secrets = self._secrets(CredentialType.of(original.auth_type) if original else CredentialType.API_KEY)
        workspace = self.scope.workspace_id
        credentials = dict(values)
        if original is not None:
            credentials = _restore_hidden(
                values,
                transform_secret_fields(workspace, original.encrypted_credentials, secrets, encrypter.decrypt_token),
            )
        try:
            valid = self.manager.validate_provider_credentials(
                tenant_id=workspace,
                user_id=actor_id,
                provider=self.scope.provider,
                plugin_id=self.scope.plugin_id,
                credentials=credentials,
                plugin_unique_identifier=self.declaration.plugin_unique_identifier,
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
        if valid is not True:
            raise DatasourceCredentialValidationUnavailableError()
        return self._encrypt(credentials, secrets)

    def prepare_client(
        self, values: Mapping[str, object], config: DatasourceOAuthClientConfigRecord
    ) -> Mapping[str, object]:
        """Encrypt a full client replacement using the snapshot that supplied hidden values."""
        codec = self._client_codec()
        original = codec.decrypt(dict(config.encrypted_tenant_params or {}))
        return codec.encrypt(_restore_hidden(values, original))

    def resolve_client(self, config: DatasourceOAuthClientConfigRecord) -> PluginOAuthClientConfig:
        """Resolve the enabled tenant client or the trusted system client for this exact declaration."""
        try:
            return resolve_datasource_oauth_client(
                config,
                workspace_id=self.scope.workspace_id,
                provider_id=DatasourceProviderID(self.scope.provider_id),
                provider_manager=self.manager,
                provider_declaration=self.declaration,
            )
        except DatasourceCredentialError as error:
            raise DatasourceAuthError(
                f"Please configure oauth client params(system/tenant) for {self.scope.provider_id}"
            ) from error

    def authorization_url(self, actor_id: str, client: PluginOAuthClientConfig, provider_id: str) -> str:
        """Request authorization from the package that provided the resolved client configuration."""
        return self.oauth.get_authorization_url(
            tenant_id=self.scope.workspace_id,
            user_id=actor_id,
            plugin_id=self.scope.plugin_id,
            provider=self.scope.provider,
            redirect_uri=datasource_oauth_callback_url(self.console_api_url, provider_id),
            system_credentials=client.credentials,
            plugin_unique_identifier=client.plugin_unique_identifier,
        ).authorization_url

    def exchange(
        self, actor_id: str, client: PluginOAuthClientConfig, provider_id: str, callback: bytes
    ) -> DatasourceOAuthGrant:
        """Exchange detached callback bytes and encrypt tokens using the same package's OAuth schema."""
        redirect_uri = datasource_oauth_callback_url(self.console_api_url, provider_id)
        result = self.oauth.get_credentials_from_raw_request(
            tenant_id=self.scope.workspace_id,
            user_id=actor_id,
            plugin_id=self.scope.plugin_id,
            provider=self.scope.provider,
            redirect_uri=redirect_uri,
            system_credentials=client.credentials,
            raw_request=_serialize_oauth_request(redirect_uri, callback),
            plugin_unique_identifier=client.plugin_unique_identifier,
        )
        if not result.credentials:
            raise DatasourceAuthError("The datasource plugin returned empty OAuth credentials")
        encrypted = self._encrypt(result.credentials, self._secrets(CredentialType.OAUTH2))
        return DatasourceOAuthGrant(
            encrypted, result.expires_at, result.metadata.get("name") or None, result.metadata.get("avatar_url") or None
        )


class PluginDatasourceCatalog:
    def __init__(self, manager: PluginDatasourceManager, oauth: OAuthHandler, *, console_api_url: str) -> None:
        self._manager = manager
        self._oauth = oauth
        self._console_api_url = console_api_url

    def load(self, scope: DatasourceScope) -> InstalledDatasourcePlugin:
        """Fetch one declaration for this workspace and provider."""
        declaration = self._manager.fetch_datasource_provider(
            tenant_id=scope.workspace_id, provider_id=scope.provider_id
        )
        return InstalledDatasourcePlugin(scope, declaration, self._manager, self._oauth, self._console_api_url)

    def load_for_validation(self, scope: DatasourceScope) -> InstalledDatasourcePlugin:
        """Report an unavailable validation service when its declaration cannot be fetched."""
        try:
            return self.load(scope)
        except (PluginDaemonError, PluginDaemonInnerError, ValueError) as error:
            raise DatasourceCredentialValidationUnavailableError() from error

    def installed(self, workspace_id: str) -> list[InstalledDatasourcePlugin]:
        """Load the installed declarations once for a workspace listing."""
        return [
            InstalledDatasourcePlugin(
                DatasourceScope(workspace_id, ds.plugin_id, ds.provider),
                ds,
                self._manager,
                self._oauth,
                self._console_api_url,
            )
            for ds in self._manager.fetch_installed_datasource_providers(workspace_id)
        ]
