from collections.abc import Generator
from typing import Any

from pydantic import BaseModel, JsonValue

from configs import dify_config

# from core.plugin.entities.plugin import GenericProviderID, ToolProviderID
from core.plugin.entities.plugin_daemon import (
    CredentialType,
    PluginBasicBooleanResponse,
    PluginDaemonRawResponse,
    PluginToolProviderEntity,
    as_plugin_daemon_json_array,
    as_plugin_daemon_json_object,
    validate_plugin_daemon_json_value,
)
from core.plugin.impl.base import (
    BasePluginClient,
    keep_declaration_items_with_identity,
    plugin_daemon_item_identity_hint,
)
from core.plugin.utils.chunk_merger import merge_blob_chunks
from core.schemas.resolver import resolve_dify_schema_refs
from core.tools.entities.tool_entities import ToolInvokeMessage, ToolParameter
from models.provider_ids import GenericProviderID, ToolProviderID

# ListTools accepts page >= 1 and page_size <= 256 and returns no total.
_TOOL_PROVIDER_PAGE_SIZE = 256
# Bound the scan if the daemon never returns a final page.
_MAX_TOOL_PROVIDER_PAGES = 40


def _resolve_output_schema_refs(item: dict[str, JsonValue]) -> None:
    output_schema = as_plugin_daemon_json_object(item.get("output_schema"))
    if output_schema:
        item["output_schema"] = validate_plugin_daemon_json_value(resolve_dify_schema_refs(output_schema))


class PluginToolManager(BasePluginClient):
    def fetch_tool_providers(self, tenant_id: str) -> list[PluginToolProviderEntity]:
        """Fetch the first provider page used by the Console tool listing."""
        return self._fetch_tool_provider_page(tenant_id, 1)

    def fetch_complete_tool_providers(self, tenant_id: str) -> list[PluginToolProviderEntity]:
        """Fetch the tenant's tool providers using plugin-daemon 0.6.16+.

        For an unchanged inventory, the daemon's stable ordering makes a short
        page sufficient to end the scan. This is not an atomic snapshot.
        Page failures, inconsistent rows, or a scan that reaches the page limit
        without a short page raise rather than returning a partial inventory.
        """
        providers: dict[str, PluginToolProviderEntity] = {}
        for page in range(1, _MAX_TOOL_PROVIDER_PAGES + 1):
            page_providers = self._fetch_tool_provider_page(tenant_id, page)
            for provider in page_providers:
                self._check_provider_identity(provider)
                if provider.plugin_id in providers:
                    raise ValueError(
                        f"tool provider plugin {provider.plugin_id} listed more than once; inventory is incomplete"
                    )
                providers[provider.plugin_id] = provider
            if len(page_providers) < _TOOL_PROVIDER_PAGE_SIZE:
                return list(providers.values())
        raise ValueError(
            f"plugin daemon reached {_MAX_TOOL_PROVIDER_PAGES} full tool provider pages; inventory is incomplete"
        )

    @staticmethod
    def _check_provider_identity(provider: PluginToolProviderEntity) -> None:
        """Reject provider metadata that disagrees with itself: the normalized
        full id must be ``plugin_id/provider`` and the unique identifier must
        belong to the same plugin (``<plugin_id>:<version>@<checksum>``)."""
        plugin_id = provider.plugin_id
        if provider.declaration.identity.name != f"{plugin_id}/{provider.provider}":
            raise ValueError(f"tool provider {provider.declaration.identity.name} disagrees with its plugin id")
        if provider.plugin_unique_identifier.split(":", 1)[0] != plugin_id:
            raise ValueError(f"tool provider {provider.declaration.identity.name} has another plugin's identifier")

    def _fetch_tool_provider_page(self, tenant_id: str, page: int) -> list[PluginToolProviderEntity]:
        """Fetch one ``management/tools`` page with stable ``plugin_id/provider`` names."""

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich valid items and skip malformed ones."""
            for provider_value in as_plugin_daemon_json_array(json_response.data):
                if not isinstance(provider_value, dict):
                    continue
                declaration = provider_value.get("declaration")
                if not isinstance(declaration, dict):
                    continue
                identity = declaration.get("identity")
                provider_name = identity.get("name") if isinstance(identity, dict) else None
                declaration["tools"] = keep_declaration_items_with_identity(
                    declaration.get("tools"),
                    provider_name,
                    item_kind="tool",
                    provider_hint=plugin_daemon_item_identity_hint(provider_value),
                    mutate_item=_resolve_output_schema_refs,
                )

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/tools",
            list[PluginToolProviderEntity],
            params={"page": page, "page_size": _TOOL_PROVIDER_PAGE_SIZE},
            transformer=transformer,
        )

        for provider in response:
            provider.declaration.identity.name = f"{provider.plugin_id}/{provider.declaration.identity.name}"

            # override the provider name for each tool to plugin_id/provider_name
            for tool in provider.declaration.tools:
                tool.identity.provider = provider.declaration.identity.name

        return response

    def fetch_tool_provider(self, tenant_id: str, provider: str) -> PluginToolProviderEntity:
        """
        Fetch tool provider for the given tenant and plugin.
        """
        tool_provider_id = ToolProviderID(provider)

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich identities/schemas; resolver errors propagate."""
            declaration = as_plugin_daemon_json_object(
                as_plugin_daemon_json_object(json_response.data).get("declaration")
            )
            for tool_value in as_plugin_daemon_json_array(declaration.get("tools")):
                tool = as_plugin_daemon_json_object(tool_value)
                as_plugin_daemon_json_object(tool.get("identity"))["provider"] = tool_provider_id.provider_name
                output_schema = as_plugin_daemon_json_object(tool.get("output_schema"))
                if output_schema:
                    tool["output_schema"] = validate_plugin_daemon_json_value(resolve_dify_schema_refs(output_schema))

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/tool",
            PluginToolProviderEntity,
            params={"provider": tool_provider_id.provider_name, "plugin_id": tool_provider_id.plugin_id},
            transformer=transformer,
        )

        response.declaration.identity.name = f"{response.plugin_id}/{response.declaration.identity.name}"

        # override the provider name for each tool to plugin_id/provider_name
        for tool in response.declaration.tools:
            tool.identity.provider = response.declaration.identity.name

        return response

    def invoke(
        self,
        tenant_id: str,
        user_id: str,
        tool_provider: str,
        tool_name: str,
        credentials: dict[str, Any],
        credential_type: CredentialType,
        tool_parameters: dict[str, Any],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        """
        Invoke the tool with the given tenant, user, plugin, provider, name, credentials and parameters.
        """

        tool_provider_id = GenericProviderID(tool_provider)

        response = self._request_with_plugin_daemon_response_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/tool/invoke",
            ToolInvokeMessage,
            data={
                "user_id": user_id,
                "conversation_id": conversation_id,
                "app_id": app_id,
                "message_id": message_id,
                "data": {
                    "provider": tool_provider_id.provider_name,
                    "tool": tool_name,
                    "credentials": credentials,
                    "credential_type": credential_type,
                    "tool_parameters": tool_parameters,
                },
            },
            headers={
                "X-Plugin-ID": tool_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )

        return merge_blob_chunks(response, max_file_size=dify_config.PLUGIN_MAX_FILE_SIZE)

    def validate_provider_credentials(
        self, tenant_id: str, user_id: str, provider: str, credentials: dict[str, Any]
    ) -> bool:
        """
        validate the credentials of the provider
        """
        tool_provider_id = GenericProviderID(provider)

        response = self._request_with_plugin_daemon_response_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/tool/validate_credentials",
            PluginBasicBooleanResponse,
            data={
                "user_id": user_id,
                "data": {
                    "provider": tool_provider_id.provider_name,
                    "credentials": credentials,
                },
            },
            headers={
                "X-Plugin-ID": tool_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )

        for resp in response:
            return resp.result

        return False

    def validate_datasource_credentials(
        self, tenant_id: str, user_id: str, provider: str, credentials: dict[str, Any]
    ) -> bool:
        """
        validate the credentials of the datasource
        """
        tool_provider_id = GenericProviderID(provider)

        response = self._request_with_plugin_daemon_response_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/validate_credentials",
            PluginBasicBooleanResponse,
            data={
                "user_id": user_id,
                "data": {
                    "provider": tool_provider_id.provider_name,
                    "credentials": credentials,
                },
            },
            headers={
                "X-Plugin-ID": tool_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )

        for resp in response:
            return resp.result

        return False

    def get_runtime_parameters(
        self,
        tenant_id: str,
        user_id: str,
        provider: str,
        credentials: dict[str, Any],
        tool: str,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> list[ToolParameter]:
        """
        get the runtime parameters of the tool
        """
        tool_provider_id = GenericProviderID(provider)

        class RuntimeParametersResponse(BaseModel):
            parameters: list[ToolParameter]

        response = self._request_with_plugin_daemon_response_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/tool/get_runtime_parameters",
            RuntimeParametersResponse,
            data={
                "user_id": user_id,
                "conversation_id": conversation_id,
                "app_id": app_id,
                "message_id": message_id,
                "data": {
                    "provider": tool_provider_id.provider_name,
                    "tool": tool,
                    "credentials": credentials,
                },
            },
            headers={
                "X-Plugin-ID": tool_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )

        for resp in response:
            return resp.parameters

        return []
