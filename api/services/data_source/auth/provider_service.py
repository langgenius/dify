"""Console datasource credential use cases. Only the admitted actor or a consumed OAuth state supplies identity."""

from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from enums.credentials import CredentialType, PermissionEnum
from machinery.context import RequestContext
from services.credentials.query import CredentialQuery, DatasourceCredentialListItem
from services.data_source.entities.credential import DatasourceCredentialRecord, DatasourceOAuthClientConfigRecord
from services.data_source.entities.provider_auth import (
    DatasourceAuthCredentialMissingError,
    DatasourceAuthError,
    DatasourceAuthorization,
    DatasourceOAuthClientMissingError,
    DatasourceOAuthContextError,
    DatasourceOAuthGrant,
    DatasourceOAuthPermissionError,
    DatasourceOAuthState,
    DatasourceScope,
    NewDatasourceCredential,
    api_key_visibility,
    oauth_visibility,
)
from services.plugin.dispatch_identity import PluginOAuthClientConfig

_DEFAULT_PLUGINS = frozenset(
    {
        "langgenius/firecrawl_datasource",
        "langgenius/notion_datasource",
        "langgenius/jina_datasource",
        "watercrawl/watercrawl_datasource",
    }
)


class ProviderAuthStore(Protocol):
    """Own short sessions scoped by workspace, plugin and provider.

    Create/rename serialize name allocation, and set_default serializes selection.
    Edits based on decrypted snapshots reject concurrent changes before committing.
    Reauthorization updates only an existing OAuth grant and preserves its ownership and visibility.
    """

    def get_visible(
        self, *, workspace_id: str, actor_id: str, provider: str, plugin_id: str, credential_id: str
    ) -> DatasourceCredentialRecord | None: ...
    def get_oauth_client_config(
        self, *, workspace_id: str, provider: str, plugin_id: str
    ) -> DatasourceOAuthClientConfigRecord: ...
    def create(self, scope: DatasourceScope, credential: NewDatasourceCredential) -> None: ...
    def reauthorize(
        self, scope: DatasourceScope, credential_id: str, grant: DatasourceOAuthGrant, *, actor_id: str
    ) -> None: ...
    def edit(
        self,
        scope: DatasourceScope,
        credential_id: str,
        *,
        actor_id: str,
        name: str | None,
        encrypted: Mapping[str, object] | None,
        expected: DatasourceCredentialRecord | None,
    ) -> None: ...
    def delete(self, scope: DatasourceScope, credential_id: str, *, actor_id: str) -> None: ...
    def set_default(self, scope: DatasourceScope, credential_id: str, *, actor_id: str) -> None: ...
    def save_client(
        self,
        scope: DatasourceScope,
        *,
        encrypted: Mapping[str, object] | None,
        enabled: bool | None,
        expected: DatasourceOAuthClientConfigRecord,
    ) -> None: ...
    def remove_client(self, scope: DatasourceScope) -> None: ...


class DatasourcePlugin(Protocol):
    """An installed datasource declaration and operations pinned to that package."""

    @property
    def scope(self) -> DatasourceScope: ...
    @property
    def supports_oauth(self) -> bool: ...
    def mask(self, credential: DatasourceCredentialListItem) -> dict[str, object]: ...
    def describe(self, config: DatasourceOAuthClientConfigRecord | None) -> dict[str, object]: ...
    def prepare_credentials(
        self, actor_id: str, values: Mapping[str, object], original: DatasourceCredentialRecord | None
    ) -> Mapping[str, object]: ...
    def prepare_client(
        self, values: Mapping[str, object], config: DatasourceOAuthClientConfigRecord
    ) -> Mapping[str, object]: ...
    def resolve_client(self, config: DatasourceOAuthClientConfigRecord) -> PluginOAuthClientConfig: ...
    def authorization_url(self, actor_id: str, client: PluginOAuthClientConfig, provider_id: str) -> str: ...
    def exchange(
        self, actor_id: str, client: PluginOAuthClientConfig, provider_id: str, callback: bytes
    ) -> DatasourceOAuthGrant: ...


class DatasourcePlugins(Protocol):
    def load(self, scope: DatasourceScope) -> DatasourcePlugin: ...
    def load_for_validation(self, scope: DatasourceScope) -> DatasourcePlugin: ...
    def installed(self, workspace_id: str) -> Sequence[DatasourcePlugin]: ...


class DatasourceOAuthContexts(Protocol):
    max_age: int

    def create(self, state: DatasourceOAuthState) -> str: ...
    def consume(self, context_id: str) -> DatasourceOAuthState: ...
    def validate(self, state: DatasourceOAuthState, scope: DatasourceScope, identifier: str) -> None: ...


class DatasourceAuthService:
    def __init__(
        self,
        *,
        store: ProviderAuthStore,
        queries: CredentialQuery,
        plugins: DatasourcePlugins,
        contexts: DatasourceOAuthContexts,
        can_authorize_credentials: Callable[[str, str], bool],
    ) -> None:
        self._store = store
        self._queries = queries
        self._plugins = plugins
        self._contexts = contexts
        self._can_authorize_credentials = can_authorize_credentials

    def _config(self, scope: DatasourceScope) -> DatasourceOAuthClientConfigRecord:
        return self._store.get_oauth_client_config(
            workspace_id=scope.workspace_id, plugin_id=scope.plugin_id, provider=scope.provider
        )

    def authorize(
        self, context: RequestContext, provider_id: str, *, credential_id: str | None, visibility: str | None
    ) -> DatasourceAuthorization:
        """Bind an authorization to the admitted actor and exact installed package before redirecting."""
        scope = DatasourceScope.parse(context.active_workspace_id, provider_id)
        if credential_id is not None:
            selected = self._store.get_visible(
                workspace_id=scope.workspace_id,
                actor_id=context.account_id,
                plugin_id=scope.plugin_id,
                provider=scope.provider,
                credential_id=credential_id,
            )
            if selected is None or CredentialType.of(selected.auth_type) != CredentialType.OAUTH2:
                raise DatasourceAuthCredentialMissingError("provider not found")
        plugin = self._plugins.load(scope)
        client = plugin.resolve_client(self._config(scope))
        if not client.credentials:
            raise DatasourceAuthError(f"No OAuth Client Config for {provider_id}")
        state = DatasourceOAuthState(
            tenant_id=scope.workspace_id,
            user_id=context.account_id,
            plugin_id=scope.plugin_id,
            provider=scope.provider,
            credential_id=credential_id,
            visibility=oauth_visibility(visibility),
            plugin_unique_identifier=client.plugin_unique_identifier,
        )
        url = plugin.authorization_url(context.account_id, client, provider_id)
        return DatasourceAuthorization(url, self._contexts.create(state), self._contexts.max_age)

    def callback(self, provider_id: str, context_id: str | None, query_string: bytes) -> None:
        """Persist the exchanged grant only while its initiating member may still authorize it."""
        if not context_id:
            raise DatasourceOAuthContextError("context_id not found")
        state = self._contexts.consume(context_id)
        scope = DatasourceScope.parse(state.tenant_id, provider_id)
        plugin = self._plugins.load(scope)
        client = plugin.resolve_client(self._config(scope))
        if not client.credentials:
            raise DatasourceOAuthClientMissingError()
        self._contexts.validate(state, scope, client.plugin_unique_identifier)
        grant = plugin.exchange(state.user_id, client, provider_id, query_string)
        if not self._can_authorize_credentials(state.tenant_id, state.user_id):
            raise DatasourceOAuthPermissionError("Permission to authorize this datasource credential was revoked")
        if state.credential_id:
            self._store.reauthorize(scope, state.credential_id, grant, actor_id=state.user_id)
        else:
            self._store.create(
                scope,
                NewDatasourceCredential(
                    auth_type=CredentialType.OAUTH2,
                    encrypted_credentials=grant.encrypted_credentials,
                    name=grant.name,
                    owner_id=state.user_id,
                    visibility=state.visibility,
                    expires_at=grant.expires_at,
                    avatar_url=grant.avatar_url,
                ),
            )

    def create_api_key(
        self,
        context: RequestContext,
        provider_id: str,
        credentials: Mapping[str, object],
        name: str | None,
        *,
        visibility: str | None = None,
    ) -> None:
        """Validate under the admitted actor and persist only encrypted credentials."""
        scope = DatasourceScope.parse(context.active_workspace_id, provider_id)
        encrypted = self._plugins.load_for_validation(scope).prepare_credentials(context.account_id, credentials, None)
        permission = api_key_visibility(visibility)
        self._store.create(
            scope,
            NewDatasourceCredential(
                auth_type=CredentialType.API_KEY,
                encrypted_credentials=encrypted,
                name=name,
                owner_id=context.account_id if permission == PermissionEnum.ONLY_ME else None,
                visibility=permission,
            ),
        )

    def update(
        self,
        context: RequestContext,
        provider_id: str,
        credential_id: str,
        *,
        name: str | None,
        credentials: Mapping[str, object] | None,
    ) -> None:
        """Validate API key changes against a visible snapshot. OAuth edits may only change the name."""
        scope = DatasourceScope.parse(context.active_workspace_id, provider_id)
        original = None
        encrypted = None
        if credentials:
            original = self._store.get_visible(
                workspace_id=scope.workspace_id,
                actor_id=context.account_id,
                plugin_id=scope.plugin_id,
                provider=scope.provider,
                credential_id=credential_id,
            )
            if original is None:
                raise DatasourceAuthError("Datasource provider not found")
            if not CredentialType.of(original.auth_type).is_editable():
                raise DatasourceAuthError("Use reauthorization to update OAuth credentials")
            encrypted = self._plugins.load_for_validation(scope).prepare_credentials(
                context.account_id, credentials, original
            )
        self._store.edit(
            scope, credential_id, actor_id=context.account_id, name=name or None, encrypted=encrypted, expected=original
        )

    def rename(self, context: RequestContext, provider_id: str, credential_id: str, name: str) -> None:
        """Rename the scoped credential, including an explicitly empty name on the rename route."""
        try:
            self._store.edit(
                DatasourceScope.parse(context.active_workspace_id, provider_id),
                credential_id,
                actor_id=context.account_id,
                name=name,
                encrypted=None,
                expected=None,
            )
        except DatasourceAuthCredentialMissingError as error:
            raise DatasourceAuthCredentialMissingError("provider not found") from error

    def delete(self, context: RequestContext, provider_id: str, credential_id: str) -> None:
        """Remove the credential if it is visible to the admitted actor, or raise a scoped lookup error."""
        self._store.delete(
            DatasourceScope.parse(context.active_workspace_id, provider_id), credential_id, actor_id=context.account_id
        )

    def set_default(self, context: RequestContext, provider_id: str, credential_id: str) -> None:
        """Select the credential as its provider's default in the admitted workspace."""
        self._store.set_default(
            DatasourceScope.parse(context.active_workspace_id, provider_id), credential_id, actor_id=context.account_id
        )

    def _visible(self, actor_id: str, scope: DatasourceScope) -> Sequence[DatasourceCredentialListItem]:
        return self._queries.list_datasources(
            workspace_id=scope.workspace_id, plugin_id=scope.plugin_id, provider=scope.provider, actor_id=actor_id
        )

    def list_credentials(self, context: RequestContext, provider_id: str) -> list[dict[str, object]]:
        """Return only visible, masked credentials. An empty list requires no installed declaration."""
        scope = DatasourceScope.parse(context.active_workspace_id, provider_id)
        rows = self._visible(context.account_id, scope)
        if not rows:
            return []
        plugin = self._plugins.load(scope)
        return [plugin.mask(row) for row in rows]

    def list_providers(self, context: RequestContext, *, defaults_only: bool) -> list[dict[str, object]]:
        """Enrich installed provider declarations with workspace settings and actor-visible credentials."""
        providers = []
        for plugin in self._plugins.installed(context.active_workspace_id):
            scope = plugin.scope
            if not defaults_only or scope.plugin_id in _DEFAULT_PLUGINS:
                config = self._config(scope) if plugin.supports_oauth else None
                description = plugin.describe(config)
                providers.append(
                    {
                        **description,
                        "credentials_list": [plugin.mask(row) for row in self._visible(context.account_id, scope)],
                    }
                )
        return providers

    def save_client(
        self, context: RequestContext, provider_id: str, params: Mapping[str, object] | None, enabled: bool | None
    ) -> None:
        """Update only supplied fields, restoring echoed placeholders and preserving omitted client settings."""
        scope = DatasourceScope.parse(context.active_workspace_id, provider_id)
        if params is not None or enabled is not None:
            original = self._config(scope)
            encrypted = self._plugins.load(scope).prepare_client(params, original) if params is not None else None
            self._store.save_client(scope, encrypted=encrypted, enabled=enabled, expected=original)

    def remove_client(self, context: RequestContext, provider_id: str) -> None:
        """Remove only the admitted workspace's custom client."""
        self._store.remove_client(DatasourceScope.parse(context.active_workspace_id, provider_id))
