from pydantic import AliasPath, BaseModel, Field, JsonValue, field_validator


class AgentToolLists(BaseModel):
    """Read both workflow node layouts. A missing or malformed list is absent."""

    tools: list[JsonValue] | None = None
    parameter_tools: list[JsonValue] | None = Field(
        default=None, validation_alias=AliasPath("agent_parameters", "tools", "value")
    )

    @field_validator("tools", "parameter_tools", mode="plain")
    @classmethod
    def _original_list(cls, value: JsonValue) -> list[JsonValue] | None:
        """Keep the input list by reference so provider ID edits reach the original graph."""
        return value if isinstance(value, list) else None

    @property
    def configs(self) -> list[dict[str, JsonValue]]:
        """Return tool dictionaries in order, preferring even an empty top-level list."""
        selected = self.tools if self.tools is not None else self.parameter_tools
        return [tool for tool in selected or [] if isinstance(tool, dict)]
