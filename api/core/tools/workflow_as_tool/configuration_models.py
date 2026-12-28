"""Typed workflow-tool graph and feature payloads."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class WorkflowToolGraphNodeData(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str | None = None
    variables: list[dict[str, JsonValue]] | dict[str, JsonValue] = Field(default_factory=list)
    outputs: list[dict[str, JsonValue]] | dict[str, JsonValue] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_node_collections(self) -> Self:
        if self.type == "start" and not isinstance(self.variables, list):
            raise ValueError("Start node variables must be a list")
        if self.type == "end" and not isinstance(self.outputs, list):
            raise ValueError("End node outputs must be a list")
        return self


class WorkflowToolGraphNode(BaseModel):
    id: str = ""
    data: WorkflowToolGraphNodeData = Field(default_factory=WorkflowToolGraphNodeData)


class WorkflowToolGraph(BaseModel):
    nodes: list[WorkflowToolGraphNode] = Field(default_factory=list)


class WorkflowToolFileUploadFeature(BaseModel):
    enabled: bool = False
    allowed_file_types: list[str] = Field(default_factory=list)
    allowed_file_upload_methods: list[str] = Field(default_factory=list)
    number_limits: int = 3


class WorkflowToolFeatures(BaseModel):
    file_upload: WorkflowToolFileUploadFeature | None = None
