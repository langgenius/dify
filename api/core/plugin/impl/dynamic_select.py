from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from core.plugin.entities.plugin_daemon import PluginDynamicSelectOptionsResponse
from core.plugin.impl.base import BasePluginClient
from models.provider_ids import GenericProviderID
from services.plugin.dispatch_identity import plugin_dispatch_headers


class _DynamicSelectData(BaseModel):
    provider: str
    credentials: Mapping[str, Any]
    credential_type: str
    provider_action: str
    parameter: str
    parameter_values: Mapping[str, Any] | None = None


class _DynamicSelectRequest(BaseModel):
    user_id: str
    data: _DynamicSelectData


class DynamicSelectClient(BasePluginClient):
    def fetch_dynamic_select_options(
        self,
        tenant_id: str,
        user_id: str,
        plugin_id: str,
        provider: str,
        action: str,
        credentials: Mapping[str, Any],
        credential_type: str,
        parameter: str,
        *,
        parameter_values: Mapping[str, Any] | None = None,
        plugin_unique_identifier: str | None = None,
    ) -> PluginDynamicSelectOptionsResponse:
        """
        Fetch dynamic select options for a plugin parameter.
        """
        request = _DynamicSelectRequest(
            user_id=user_id,
            data=_DynamicSelectData(
                provider=GenericProviderID(provider).provider_name,
                credentials=credentials,
                credential_type=credential_type,
                provider_action=action,
                parameter=parameter,
                parameter_values=parameter_values or None,
            ),
        )

        response = self._request_with_plugin_daemon_response_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/dynamic_select/fetch_parameter_options",
            PluginDynamicSelectOptionsResponse,
            data=request.model_dump(mode="json", exclude_none=True),
            headers=plugin_dispatch_headers(plugin_id, plugin_unique_identifier),
        )

        for options in response:
            return options

        raise ValueError(f"Plugin service returned no options for parameter '{parameter}' in provider '{provider}'")
