from pydantic import AliasPath, BaseModel, Field, InstanceOf, JsonValue, OnErrorOmit, field_validator

# Omit malformed items but keep each dictionary by reference so import can rewrite the graph in place.
type _ToolConfigs = list[OnErrorOmit[InstanceOf[dict[str, JsonValue]]]]


class AgentToolLists(BaseModel):
    """Read both workflow node layouts. A missing or malformed list is absent."""

    tools: _ToolConfigs | None = None
    parameter_tools: _ToolConfigs | None = Field(
        default=None, validation_alias=AliasPath("agent_parameters", "tools", "value")
    )

    @field_validator("tools", "parameter_tools", mode="before")
    @classmethod
    def _list_or_none(cls, value: JsonValue) -> list[JsonValue] | None:
        """Treat non-list inputs as absent so a malformed top-level value allows fallback."""
        return value if isinstance(value, list) else None

    @property
    def configs(self) -> list[dict[str, JsonValue]]:
        """Return tool dictionaries in order, preferring even an empty top-level list."""
        return self.tools if self.tools is not None else self.parameter_tools or []
