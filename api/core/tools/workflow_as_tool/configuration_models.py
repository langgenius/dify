"""Typed workflow-tool graph and feature payloads."""

from __future__ import annotations

from pydantic import BaseModel, Field, JsonValue


class WorkflowToolGraphNode(BaseModel):
    id: str = ""
    data: dict[str, JsonValue] = Field(default_factory=dict)


class WorkflowToolGraph(BaseModel):
    nodes: list[WorkflowToolGraphNode] = Field(default_factory=list)


class WorkflowToolFileUploadFeature(BaseModel):
    enabled: bool = False
    allowed_file_types: list[str] = Field(default_factory=list)
    allowed_file_upload_methods: list[str] = Field(default_factory=list)
    number_limits: int = 3


class WorkflowToolFeatures(BaseModel):
    file_upload: WorkflowToolFileUploadFeature | None = None
