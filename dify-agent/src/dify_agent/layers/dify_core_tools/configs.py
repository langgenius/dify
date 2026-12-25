"""Client-safe DTOs for the Dify core-tools layer.

This layer exposes API-routed tool invocations for the Dify-owned provider
families that should execute inside the API service boundary: `plugin`,
`builtin`, `api`, `workflow`, and `mcp`. Prepared parameter declarations and
LLM-facing JSON schema are still sent by the API side so the agent runtime does
not need to inspect provider internals or storage state.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from dify_agent.layers.dify_plugin.configs import DifyPluginToolParameter

type DifyCoreToolProviderType = Literal["plugin", "builtin", "api", "workflow", "mcp"]


def _default_parameters_json_schema() -> dict[str, JsonValue]:
    return {"type": "object", "properties": {}, "required": []}


class DifyCoreToolConfig(BaseModel):
    """Prepared API-routed tool declaration exposed to the model."""

    provider_type: DifyCoreToolProviderType
    provider_id: str
    tool_name: str
    credential_id: str | None = None
    # An opaque API-owned reference, omitted for tools without dynamic MCP headers.
    mcp_header_token: str | None = Field(default=None, repr=False, exclude_if=lambda value: value is None)
    name: str | None = None
    description: str | None = None
    runtime_parameters: dict[str, JsonValue] = Field(default_factory=dict)
    parameters: list[DifyPluginToolParameter] = Field(default_factory=list)
    parameters_json_schema: dict[str, JsonValue] = Field(default_factory=_default_parameters_json_schema)
    # None leaves this operation unlimited and preserves pre-limit wire contracts.
    max_calls_per_run: int | None = Field(default=None, strict=True, gt=0, exclude_if=lambda value: value is None)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", arbitrary_types_allowed=True)


class DifyCoreToolsLayerConfig(BaseModel):
    """Public config for the Dify core-tools layer."""

    execution_context: str = "execution_context"

    tools: list[DifyCoreToolConfig] = Field(default_factory=list)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", arbitrary_types_allowed=True)
