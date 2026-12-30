import contextlib
import hashlib
import json
from copy import deepcopy
from typing import Any

from pydantic import BaseModel, ValidationError

from core.helper import encrypter
from core.helper.tool_parameter_cache import CachedToolParameters, ToolParameterCache, ToolParameterCacheType
from core.tools.__base.tool import Tool
from core.tools.entities.tool_entities import (
    ToolParameter,
    ToolProviderType,
)


class _CachedToolSecrets(BaseModel, extra="forbid"):
    """Keep cache metadata separate from plugin-defined names, including 'fingerprint' and 'secrets'."""

    fingerprint: str
    secrets: CachedToolParameters


class ToolParameterConfigurationManager:
    """
    Tool parameter configuration manager
    """

    tenant_id: str
    tool_runtime: Tool
    provider_name: str
    provider_type: ToolProviderType
    identity_id: str

    def __init__(
        self, tenant_id: str, tool_runtime: Tool, provider_name: str, provider_type: ToolProviderType, identity_id: str
    ):
        self.tenant_id = tenant_id
        self.tool_runtime = tool_runtime
        self.provider_name = provider_name
        self.provider_type = provider_type
        self.identity_id = identity_id

    def _deep_copy(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """
        deep copy parameters
        """
        return deepcopy(parameters)

    def _merge_parameters(self) -> list[ToolParameter]:
        """
        merge parameters
        """
        # get tool parameters
        tool_parameters = self.tool_runtime.entity.parameters or []
        # get tool runtime parameters
        runtime_parameters = self.tool_runtime.get_runtime_parameters()
        # override parameters
        current_parameters = tool_parameters.copy()
        for runtime_parameter in runtime_parameters:
            found = False
            for index, parameter in enumerate(current_parameters):
                if parameter.name == runtime_parameter.name and parameter.form == runtime_parameter.form:
                    current_parameters[index] = runtime_parameter
                    found = True
                    break

            if not found and runtime_parameter.form == ToolParameter.ToolParameterForm.FORM:
                current_parameters.append(runtime_parameter)

        return current_parameters

    def mask_tool_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """
        mask tool parameters

        return a deep copy of parameters with masked values
        """
        parameters = self._deep_copy(parameters)

        # override parameters
        current_parameters = self._merge_parameters()

        for parameter in current_parameters:
            if (
                parameter.form == ToolParameter.ToolParameterForm.FORM
                and parameter.type == ToolParameter.ToolParameterType.SECRET_INPUT
            ):
                if parameter.name in parameters:
                    if len(parameters[parameter.name]) > 6:
                        parameters[parameter.name] = (
                            parameters[parameter.name][:2]
                            + "*" * (len(parameters[parameter.name]) - 4)
                            + parameters[parameter.name][-2:]
                        )
                    else:
                        parameters[parameter.name] = "*" * len(parameters[parameter.name])

        return parameters

    def encrypt_tool_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """
        encrypt tool parameters with tenant id

        return a deep copy of parameters with encrypted values
        """
        # override parameters
        current_parameters = self._merge_parameters()

        parameters = self._deep_copy(parameters)

        for parameter in current_parameters:
            if (
                parameter.form == ToolParameter.ToolParameterForm.FORM
                and parameter.type == ToolParameter.ToolParameterType.SECRET_INPUT
            ):
                if parameter.name in parameters:
                    encrypted = encrypter.encrypt_token(self.tenant_id, parameters[parameter.name])
                    parameters[parameter.name] = encrypted

        return parameters

    @staticmethod
    def _secret_input_fingerprint(secret_inputs: CachedToolParameters) -> str:
        """Return an order-independent fingerprint of the supplied secret-form inputs before decryption."""
        canonical = json.dumps(secret_inputs, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def decrypt_tool_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of the current call's parameters with supplied secret fields decrypted.

        Reuse only complete cache entries for the same inputs. Legacy or malformed entries
        count as misses. Leave undecryptable inputs unchanged and retry them on the next call.
        Redis errors propagate.
        """
        parameters = self._deep_copy(parameters)
        secret_inputs = {
            parameter.name: parameters[parameter.name]
            for parameter in self._merge_parameters()
            if parameter.form == ToolParameter.ToolParameterForm.FORM
            and parameter.type == ToolParameter.ToolParameterType.SECRET_INPUT
            and parameter.name in parameters
        }
        if not secret_inputs:
            return parameters

        fingerprint = self._secret_input_fingerprint(secret_inputs)
        cache = ToolParameterCache(
            tenant_id=self.tenant_id,
            provider=f"{self.provider_type.value}.{self.provider_name}",
            tool_name=self.tool_runtime.entity.identity.name,
            cache_type=ToolParameterCacheType.PARAMETER,
            identity_id=self.identity_id,
        )
        cached = cache.get()
        if cached is not None:
            with contextlib.suppress(ValidationError):
                entry = _CachedToolSecrets.model_validate(cached)
                if entry.fingerprint == fingerprint and entry.secrets.keys() == secret_inputs.keys():
                    parameters.update(entry.secrets)
                    return parameters

        decrypted: CachedToolParameters = {}
        for name, value in secret_inputs.items():
            with contextlib.suppress(Exception):
                decrypted[name] = encrypter.decrypt_token(self.tenant_id, value)

        if decrypted.keys() == secret_inputs.keys():
            entry = _CachedToolSecrets(fingerprint=fingerprint, secrets=decrypted)
            cache.set(entry.model_dump(mode="json"))

        parameters.update(decrypted)
        return parameters

    def delete_tool_parameters_cache(self):
        cache = ToolParameterCache(
            tenant_id=self.tenant_id,
            provider=f"{self.provider_type.value}.{self.provider_name}",
            tool_name=self.tool_runtime.entity.identity.name,
            cache_type=ToolParameterCacheType.PARAMETER,
            identity_id=self.identity_id,
        )
        cache.delete()
