from collections.abc import Generator
from dataclasses import replace
from typing import Any
from uuid import uuid4

from core.agent.entities import AgentInvokeMessage
from core.logging.context import IdentityContext, get_logging_context, validate_request_id
from core.plugin.entities.plugin_daemon import (
    PluginAgentProviderEntity,
    PluginDaemonRawResponse,
    as_plugin_daemon_json_array,
    as_plugin_daemon_json_object,
)
from core.plugin.entities.request import PluginInvokeContext
from core.plugin.impl.base import (
    BasePluginClient,
    keep_declaration_items_with_identity,
    observe_plugin_call,
    plugin_daemon_item_identity_hint,
)
from core.plugin.utils.chunk_merger import merge_blob_chunks
from models.provider_ids import GenericProviderID


class PluginAgentClient(BasePluginClient):
    def fetch_agent_strategy_providers(self, tenant_id: str) -> list[PluginAgentProviderEntity]:
        """
        Fetch agent providers for the given tenant.
        """

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich valid identities and return it."""
            for provider_value in as_plugin_daemon_json_array(json_response.data):
                if not isinstance(provider_value, dict):
                    continue
                declaration = provider_value.get("declaration")
                if not isinstance(declaration, dict):
                    continue
                identity = declaration.get("identity")
                provider_name = identity.get("name") if isinstance(identity, dict) else None
                declaration["strategies"] = keep_declaration_items_with_identity(
                    declaration.get("strategies"),
                    provider_name,
                    item_kind="strategy",
                    provider_hint=plugin_daemon_item_identity_hint(provider_value),
                )

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/agent_strategies",
            list[PluginAgentProviderEntity],
            params={"page": 1, "page_size": 256},
            transformer=transformer,
        )

        for provider in response:
            provider.declaration.identity.name = f"{provider.plugin_id}/{provider.declaration.identity.name}"

            # override the provider name for each tool to plugin_id/provider_name
            for strategy in provider.declaration.strategies:
                strategy.identity.provider = provider.declaration.identity.name

        return response

    def fetch_agent_strategy_provider(self, tenant_id: str, provider: str) -> PluginAgentProviderEntity:
        """
        Fetch tool provider for the given tenant and plugin.
        """
        agent_provider_id = GenericProviderID(provider)

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich valid identities and return it."""
            declaration = as_plugin_daemon_json_object(
                as_plugin_daemon_json_object(json_response.data).get("declaration")
            )
            for strategy_value in as_plugin_daemon_json_array(declaration.get("strategies")):
                strategy = as_plugin_daemon_json_object(strategy_value)
                as_plugin_daemon_json_object(strategy.get("identity"))["provider"] = agent_provider_id.provider_name

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/agent_strategy",
            PluginAgentProviderEntity,
            params={"provider": agent_provider_id.provider_name, "plugin_id": agent_provider_id.plugin_id},
            transformer=transformer,
        )

        response.declaration.identity.name = f"{response.plugin_id}/{response.declaration.identity.name}"

        # override the provider name for each tool to plugin_id/provider_name
        for strategy in response.declaration.strategies:
            strategy.identity.provider = response.declaration.identity.name

        return response

    def invoke(
        self,
        tenant_id: str,
        user_id: str,
        agent_provider: str,
        agent_strategy: str,
        agent_params: dict[str, Any],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
        context: PluginInvokeContext | None = None,
    ) -> Generator[AgentInvokeMessage]:
        """Dispatch one strategy with a fresh parent ID and retain it until its stream closes."""
        current = get_logging_context().for_tenant(tenant_id)
        user_type = current.identity.user_type if current.identity.user_id == user_id else ""
        snapshot = replace(
            current,
            identity=IdentityContext(tenant_id, user_id, user_type),
            app_id=app_id or current.app_id,
            invocation_id=str(uuid4()),
            parent_invocation_id=current.invocation_id or current.parent_invocation_id,
            callback_attempt_id="",
        )
        attributes = {
            key: value
            for key, value in {
                "conversation_id": validate_request_id(conversation_id),
                "message_id": validate_request_id(message_id),
            }.items()
            if value
        }

        def dispatch() -> Generator[AgentInvokeMessage]:
            """Use daemon headers for correlation without changing strategy parameters or credentials."""
            agent_provider_id = GenericProviderID(agent_provider)
            correlation = {
                "X-Dify-" + key.replace("_", "-").title(): value
                for key, value in snapshot.execution_attributes().items()
                if validate_request_id(value)
            }
            response = self._request_with_plugin_daemon_response_stream(
                "POST",
                f"plugin/{tenant_id}/dispatch/agent_strategy/invoke",
                AgentInvokeMessage,
                data={
                    "user_id": user_id,
                    "conversation_id": conversation_id,
                    "app_id": app_id,
                    "message_id": message_id,
                    "context": context.model_dump() if context else {},
                    "data": {
                        "agent_strategy_provider": agent_provider_id.provider_name,
                        "agent_strategy": agent_strategy,
                        "agent_strategy_params": agent_params,
                    },
                },
                headers={
                    **correlation,
                    "X-Plugin-ID": agent_provider_id.plugin_id,
                    "Content-Type": "application/json",
                },
            )
            return merge_blob_chunks(response)

        return observe_plugin_call("plugin.agent.dispatch", snapshot, attributes, dispatch)
