"""Validate and normalize saved draft graph wrappers before variable resolution."""

from collections.abc import Mapping
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, model_validator

from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict


class _WorkflowGraphNodeData(BaseNodeData):
    """Node data fields the runner needs before concrete node validation."""

    start_node_id: str | None = None
    iteration_id: str | None = None
    loop_id: str | None = None


class _WorkflowGraphNodeConfig(BaseModel):
    """Top-level node wrapper used for runner graph filtering."""

    id: str
    data: _WorkflowGraphNodeData

    model_config = ConfigDict(extra="allow", strict=True)

    def to_graph_node_config(self) -> dict[str, Any]:
        return {
            **self.model_dump(mode="python", exclude={"data"}, exclude_unset=True),
            "data": self.data.model_dump(mode="python", exclude_unset=True),
        }

    def to_typed_node_config(self) -> NodeConfigDict:
        return cast(NodeConfigDict, {**self.model_dump(mode="python", exclude={"data"}), "data": self.data})


class _WorkflowGraphEdgeConfig(BaseModel):
    """Top-level edge wrapper translating editor default handles for Graphon."""

    source: str | None = None
    target: str | None = None

    model_config = ConfigDict(extra="allow", strict=True)

    @model_validator(mode="before")
    @classmethod
    def normalize_default_source_handle(cls, value: object) -> object:
        """Copy editor edges with an empty default handle to Graphon's ``source``.

        Preconditions: value is an unvalidated persisted edge payload.
        Postconditions: empty editor handles use the engine's success path;
        named handles and the original payload remain unchanged. Other invalid
        values retain the existing model/graph validation failures.
        """
        if isinstance(value, Mapping) and value.get("sourceHandle") == "":
            return {**value, "sourceHandle": "source"}
        return value


class _WorkflowGraphConfig(BaseModel):
    """Validated graph config boundary for runner methods.

    Workflow graph payloads are persisted JSON mappings with extra metadata used
    by graphon, so validation is intentionally limited to the top-level graph
    shape this runner needs before passing the mapping onward.
    """

    nodes: list[_WorkflowGraphNodeConfig]
    edges: list[_WorkflowGraphEdgeConfig]

    model_config = ConfigDict(extra="allow", strict=True)

    def to_graph_config(self) -> dict[str, Any]:
        return self.model_dump(mode="python", exclude_unset=True)
