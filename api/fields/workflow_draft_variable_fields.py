"""Response schemas of the draft-variable inspector, built from the capability's records."""

from __future__ import annotations

from typing import Any

from pydantic import model_validator

from fields.base import ResponseModel
from graphon.file import helpers as file_helpers
from services.workflow.draft_variables.contracts import OffloadedContent

type RecursiveJSONValue = str | int | float | bool | dict[str, "RecursiveJSONValue"] | list["RecursiveJSONValue"] | None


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
