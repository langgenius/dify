from collections.abc import Mapping
from typing import Any, Literal

from graphon.entities.graph_config import NodeConfigDict
from pydantic import BaseModel, TypeAdapter


class PublishedWorkflow(BaseModel):
    kind: Literal["graph"]
    graph: dict[str, Any]


NODES = TypeAdapter(list[NodeConfigDict])


def graph_nodes(graph: Mapping[str, Any]) -> list[NodeConfigDict]:
    return NODES.validate_python(
        [node for node in graph["nodes"] if isinstance(node, dict) and node.get("type") != "custom-note"]
    )
