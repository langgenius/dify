"""Response schemas of the draft-variable inspector, built from the capability's records."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from pydantic import model_validator

from fields.base import ResponseModel
from graphon.file import helpers as file_helpers
from graphon.variables.segment_group import SegmentGroup
from graphon.variables.segments import ArrayFileSegment, FileSegment, Segment
from services.workflow.draft_variables.contracts import OffloadedContent
from services.workflow.variable_contracts import DraftVariableView

type RecursiveJSONValue = str | int | float | bool | dict[str, "RecursiveJSONValue"] | list["RecursiveJSONValue"] | None


def _convert_values_to_json_serializable_object(value: Segment) -> RecursiveJSONValue:
    match value:
        case FileSegment():
            return value.value.model_dump()
        case ArrayFileSegment():
            return [item.model_dump() for item in value.value]
        case SegmentGroup():
            return [_convert_values_to_json_serializable_object(item) for item in value.value]
        case _:
            return value.value


def _serialize_segment(value: Segment) -> RecursiveJSONValue:
    # Create a copy to avoid mutating the model's cached deserialized value.
    value = value.model_copy(deep=True)
    # Refresh URL signatures immediately before returning file values to the client.
    match value:
        case FileSegment():
            value.value.remote_url = value.value.generate_url()
        case ArrayFileSegment():
            for file in value.value:
                file.remote_url = file.generate_url()
    return _convert_values_to_json_serializable_object(value)


class WorkflowDraftVariableFullContentResponse(ResponseModel):
    size_bytes: int | None
    value_type: str
    length: int | None
    download_url: str

    @model_validator(mode="before")
    @classmethod
    def _sign_download_link(cls, value: Any) -> Any:
        """Sign the link when the response is produced, so it is valid from the moment it is sent."""
        if isinstance(value, OffloadedContent):
            return {
                "size_bytes": value.size_bytes,
                "value_type": value.value_type,
                "length": value.length,
                "download_url": file_helpers.get_signed_file_url(value.upload_file_id, as_attachment=True),
            }
        return value


class WorkflowDraftVariableWithoutValueResponse(ResponseModel):
    id: str
    type: str
    name: str
    description: str
    selector: list[str]
    value_type: str
    edited: bool
    visible: bool
    is_truncated: bool


class WorkflowDraftVariableResponse(WorkflowDraftVariableWithoutValueResponse):
    value: RecursiveJSONValue
    full_content: WorkflowDraftVariableFullContentResponse | None

    @model_validator(mode="before")
    @classmethod
    def _from_workflow_draft_variable(cls, value: Any) -> Any:
        """Serialize a loaded draft view with fresh file links and leave other response inputs unchanged."""
        if isinstance(value, DraftVariableView):
            assert value.value is not None
            file = value.full_content
            return {
                **asdict(value),
                "value": _serialize_segment(value.value),
                "full_content": {
                    "size_bytes": file.size,
                    "length": file.length,
                    "value_type": file.value_type,
                    "download_url": file_helpers.get_signed_file_url(file.upload_file_id, as_attachment=True),
                }
                if file is not None
                else None,
            }
        return value


class WorkflowDraftVariableListWithoutValueResponse(ResponseModel):
    items: list[WorkflowDraftVariableWithoutValueResponse]
    total: int | None


class WorkflowDraftVariableListResponse(ResponseModel):
    items: list[WorkflowDraftVariableResponse]


class EnvironmentVariableItemResponse(ResponseModel):
    id: str
    type: str
    name: str
    description: str | None = None
    selector: list[str]
    value_type: str
    value: Any
    edited: bool
    visible: bool
    editable: bool


class EnvironmentVariableListResponse(ResponseModel):
    items: list[EnvironmentVariableItemResponse]
