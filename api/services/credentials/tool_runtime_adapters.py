"""Provider policy, encryption and OAuth adapters for runtime tool credentials."""

import json
import logging
from collections.abc import Mapping
from hashlib import sha256

from core.entities import PluginCredentialType
from core.helper.credential_utils import runtime_check_credential_policy_compliance
from core.helper.provider_encryption import ProviderConfigEncrypter, create_provider_encrypter
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.impl.oauth import OAuthHandler
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.errors import ToolProviderCredentialValidationError
from core.tools.plugin_tool.provider import PluginToolProviderController
from models.provider_ids import ToolProviderID
from services.credentials.query import ToolRuntimeCredential
from services.credentials.tool_cache import ToolProviderCredentialsCache
from services.credentials.tool_runtime import (
    RefreshedToolCredential,
    ToolCredentialNotFoundError,
    ToolCredentialRefreshError,
    ToolCredentialService,
)
from services.tools.builtin_tools_manage_service import BuiltinToolManageService

logger = logging.getLogger(__name__)


def _tool_encrypter(
    controller: BuiltinToolProviderController, record: ToolRuntimeCredential, cache: ToolProviderCredentialsCache
) -> ProviderConfigEncrypter:
    """Bind the stored credential type's schema to the caller's cache without reading any secret values."""
    encrypter, _ = create_provider_encrypter(
        tenant_id=record.workspace_id,
        config=[
            item.to_basic_provider_config()
            for item in controller.get_credentials_schema_by_type(CredentialType(record.credential_type))
        ],
        cache=cache,
    )
    return encrypter


def tool_snapshot_cache(provider: str, record: ToolRuntimeCredential) -> ToolProviderCredentialsCache:
    """Bind OAuth cache hits to the persisted snapshot, retaining the existing API key cache key."""
    return ToolProviderCredentialsCache(
        tenant_id=record.workspace_id,
        provider=provider,
        credential_id=record.id,
        fingerprint=(
            sha256((record.encrypted_credentials or "{}").encode()).hexdigest()
            if record.credential_type == "oauth2"
            else None
        ),
    )


def decrypt_tool_snapshot(
    controller: BuiltinToolProviderController, record: ToolRuntimeCredential, cache: ToolProviderCredentialsCache
) -> dict[str, object]:
    """Decode a detached snapshot with the selected cache, propagating malformed stored JSON."""
    encrypter = _tool_encrypter(controller, record, cache)
    return dict(encrypter.decrypt(json.loads(record.encrypted_credentials or "{}")))


class ProviderToolCredentialRuntime:
    def __init__(self, *, controller: BuiltinToolProviderController, provider_id: str, console_api_url: str) -> None:
        self._controller = controller
        self._provider_id = provider_id
        self._console_api_url = console_api_url

    def resolve(
        self, *, service: ToolCredentialService, workspace_id: str, credential_id: str | None
    ) -> tuple[Mapping[str, object], CredentialType, str]:
        """Map credential failures to tool errors, retaining temporary coordination failures."""
        try:
            resolved = service.resolve(workspace_id=workspace_id, credential_id=credential_id)
        except ToolCredentialNotFoundError as exc:
            if credential_id is not None:
                message = f"Tool credential {credential_id} has been deleted. Select or authorize another credential."
            elif isinstance(self._controller, PluginToolProviderController):
                message = (
                    f"No workspace credential is configured for tool provider {self._provider_id}. "
                    "Authorize the provider or select a credential."
                )
            else:
                message = (
                    f"No credential is configured for built-in tool provider {self._provider_id}. "
                    "Authorize the provider or select a credential."
                )
            raise ToolProviderCredentialValidationError(message) from exc
        except ToolCredentialRefreshError as exc:
            raise ToolProviderCredentialValidationError(str(exc)) from exc
        return resolved.credentials, CredentialType(resolved.credential_type), resolved.credential_id

    def check_policy(self, record: ToolRuntimeCredential) -> None:
        runtime_check_credential_policy_compliance(
            credential_id=record.id,
            provider=self._provider_id,
            credential_type=PluginCredentialType.TOOL,
            check_existence=False,
        )

    def decrypt(self, record: ToolRuntimeCredential) -> dict[str, object]:
        """Decrypt a stored tool snapshot with its runtime cache policy."""
        return decrypt_tool_snapshot(self._controller, record, tool_snapshot_cache(self._provider_id, record))

    def encrypt(self, record: ToolRuntimeCredential, credentials: Mapping[str, object]) -> str:
        """Encrypt refreshed tool values with the schema bound to this credential type."""
        return json.dumps(
            _tool_encrypter(self._controller, record, tool_snapshot_cache(self._provider_id, record)).encrypt(
                credentials
            )
        )

    def invalidate(self, record: ToolRuntimeCredential) -> None:
        tool_snapshot_cache(self._provider_id, record).delete()

    def refresh(self, record: ToolRuntimeCredential, credentials: Mapping[str, object]) -> RefreshedToolCredential:
        provider = ToolProviderID(self._provider_id)
        controller = self._controller if isinstance(self._controller, PluginToolProviderController) else None
        client = BuiltinToolManageService.get_oauth_client(
            record.workspace_id, self._provider_id, provider_controller=controller
        )
        identifier = (
            client.plugin_unique_identifier if client else (controller.plugin_unique_identifier if controller else None)
        )
        try:
            refreshed = OAuthHandler().refresh_credentials(
                tenant_id=record.workspace_id,
                user_id=record.owner_id,
                plugin_id=provider.plugin_id,
                provider=provider.provider_name,
                redirect_uri=f"{self._console_api_url}/console/api/oauth/plugin/{self._provider_id}/tool/callback",
                system_credentials=dict(client.credentials) if client is not None else {},
                plugin_unique_identifier=identifier,
                credentials=credentials,
            )
        except Exception as exc:
            logger.warning("Failed to refresh OAuth credentials for tool provider %s", self._provider_id, exc_info=True)
            raise ToolCredentialRefreshError(
                f"OAuth credential for tool provider {self._provider_id} could not be refreshed. "
                "Reauthorize or select another credential."
            ) from exc
        return RefreshedToolCredential(refreshed.credentials, refreshed.expires_at)
