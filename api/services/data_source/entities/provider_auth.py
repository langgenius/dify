"""Owner scope and detached values shared by datasource credential management adapters."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from domain.plugins.provider_id import normalize_provider_id
from enums.credentials import CredentialType, PermissionEnum


class DatasourceAuthError(ValueError):
    """A datasource credential command could not be applied."""


class DatasourceCredentialValidationError(DatasourceAuthError):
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


class DatasourceAuthCredentialMissingError(DatasourceAuthError):
    """No credential matches the full requested owner chain."""


class DatasourceOAuthContextError(DatasourceAuthError):
    """The provided OAuth proxy context is missing, expired or belongs to another provider."""


class DatasourceOAuthPermissionError(DatasourceAuthError):
    """The initiating member can no longer manage credentials in this workspace."""


class DatasourceOAuthClientMissingError(DatasourceAuthError):
    """The resolved callback client contains no credentials."""


@dataclass(frozen=True, slots=True)
class DatasourceScope:
    workspace_id: str
    plugin_id: str
    provider: str

    @classmethod
    def parse(cls, workspace_id: str, provider_id: str) -> DatasourceScope:
        """Expand a route alias and bind it to the authorized workspace."""
        plugin_id, provider = normalize_provider_id(provider_id).rsplit("/", 1)
        return cls(workspace_id, plugin_id, provider)

    @property
    def provider_id(self) -> str:
        return f"{self.plugin_id}/{self.provider}"


@dataclass(frozen=True, slots=True, kw_only=True)
class NewDatasourceCredential:
    auth_type: CredentialType
    encrypted_credentials: Mapping[str, object] = field(repr=False)
    # An absent or empty name requests a generated provider-local name.
    name: str | None
    # API keys are shared workspace credentials. OAuth credentials carry their creator.
    owner_id: str | None = None
    visibility: PermissionEnum = PermissionEnum.ALL_TEAM
    expires_at: int = -1
    avatar_url: str | None = None


@dataclass(frozen=True, slots=True)
class DatasourceAuthorization:
    authorization_url: str
    context_id: str
    max_age: int


def oauth_visibility(value: object) -> PermissionEnum:
    """Only an explicit team choice shares newly authorized OAuth credentials."""
    return PermissionEnum.ALL_TEAM if value == PermissionEnum.ALL_TEAM else PermissionEnum.ONLY_ME


def api_key_visibility(value: object) -> PermissionEnum:
    """Keep omitted API key visibility workspace-wide; explicit choices share only all_team_members."""
    if value is None:
        return PermissionEnum.ALL_TEAM
    return PermissionEnum.ALL_TEAM if value == PermissionEnum.ALL_TEAM else PermissionEnum.ONLY_ME


@dataclass(frozen=True, slots=True, kw_only=True)
class DatasourceOAuthState:
    """The initiating actor, provider and installed package bound to a single OAuth attempt."""

    tenant_id: str
    user_id: str
    plugin_id: str
    provider: str
    credential_id: str | None = None
    visibility: PermissionEnum = PermissionEnum.ONLY_ME
    plugin_unique_identifier: str | None = None


@dataclass(frozen=True, slots=True)
class DatasourceOAuthGrant:
    encrypted_credentials: Mapping[str, object] = field(repr=False)
    expires_at: int
    name: str | None
    avatar_url: str | None


def datasource_oauth_callback_url(console_api_url: str, provider_id: str) -> str:
    """Use the requested provider spelling consistently throughout a plugin OAuth flow."""
    return f"{console_api_url}/console/api/oauth/plugin/{provider_id}/datasource/callback"
