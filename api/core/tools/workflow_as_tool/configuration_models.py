"""Typed workflow-tool graph and feature payloads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from graphon.nodes.base.entities import OutputVariableEntity
from graphon.variables.input_entities import VariableEntity


class WorkflowToolGraphNodeData(BaseModel):
    """Stored payload for node types without a typed workflow-tool projection."""

    model_config = ConfigDict(extra="allow")

    type: str | None = None


class WorkflowToolStartNodeData(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["start"] = "start"
    variables: list[VariableEntity] = Field(default_factory=list)


class WorkflowToolEndNodeData(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["end"] = "end"
    outputs: list[OutputVariableEntity] = Field(default_factory=list)


type WorkflowToolGraphNodeDataValue = WorkflowToolStartNodeData | WorkflowToolEndNodeData | WorkflowToolGraphNodeData


class WorkflowToolGraphNode(BaseModel):
    id: str = ""
    data: WorkflowToolGraphNodeDataValue = Field(default_factory=WorkflowToolGraphNodeData)

    @model_validator(mode="before")
    @classmethod
    def _parse_node_data(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            raw_data = value.get("data")
            if isinstance(raw_data, Mapping):
                match raw_data.get("type"):
                    case "start":
                        data: WorkflowToolGraphNodeDataValue = WorkflowToolStartNodeData.model_validate(raw_data)
                    case "end":
                        data = WorkflowToolEndNodeData.model_validate(raw_data)
                    case _:
                        data = WorkflowToolGraphNodeData.model_validate(raw_data)
                return {**value, "data": data}
        return value


class WorkflowToolGraph(BaseModel):
    nodes: list[WorkflowToolGraphNode] = Field(default_factory=list)


class WorkflowToolFileUploadFeature(BaseModel):
    enabled: bool = False
    allowed_file_types: list[str] = Field(default_factory=list)
    allowed_file_upload_methods: list[str] = Field(default_factory=list)
    number_limits: int = 3


class WorkflowToolFeatures(BaseModel):
    file_upload: WorkflowToolFileUploadFeature | None = None
