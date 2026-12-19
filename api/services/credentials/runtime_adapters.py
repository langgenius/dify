"""Bind runtime provider schemas and codecs for one trusted workspace at a time."""

from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.tools.tool_manager import ToolManager
from domain.plugins.model_credentials import configured_provider_names, secret_variables
from services.credentials.query import ToolRuntimeCredential
from services.credentials.runtime_types import ModelCredentialSchema, ModelSchemaLookup, ToolDecryptor
from services.credentials.tool_cache import ToolProviderCredentialsCache
from services.credentials.tool_runtime_adapters import decrypt_tool_snapshot


def load_model_schemas(workspace_id: str) -> ModelSchemaLookup:
    """Load one tenant catalog for this batch. Only project schemas for requested providers."""
    configurations = create_plugin_provider_manager(tenant_id=workspace_id).get_configurations(workspace_id)

    def lookup(provider: str) -> ModelCredentialSchema | None:
        """Return allowed stored names and secrets for this provider, or None for a missing provider."""
        configuration = configurations.get(provider)
        if configuration is None:
            return None
        entity = configuration.provider
        schema = entity.provider_credential_schema
        return ModelCredentialSchema(
            provider_names=configured_provider_names(entity.provider),
            secret_fields=tuple(secret_variables(schema.credential_form_schemas if schema else [])),
        )

    return lookup


def load_tool_decryptor(workspace_id: str, provider: str) -> ToolDecryptor:
    """Resolve the tool first so provider failures precede any credential lookup."""
    controller = ToolManager.get_builtin_provider(provider, workspace_id)

    def decrypt(record: ToolRuntimeCredential) -> dict[str, object]:
        """Use the AppRunner cache key for the scoped record, including for OAuth credentials."""
        cache = ToolProviderCredentialsCache(tenant_id=workspace_id, provider=provider, credential_id=record.id)
        return decrypt_tool_snapshot(controller, record, cache)

    return decrypt
