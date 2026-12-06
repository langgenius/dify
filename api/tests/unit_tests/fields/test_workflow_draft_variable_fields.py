"""Draft-variable response schemas built from the capability's records."""

import pytest

from domain.workflow.draft_variables import DraftVariableGroup
from fields.workflow_draft_variable_fields import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
)
from libs.helper import dump_response
from services.workflow.draft_variables.contracts import (
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariableSummary,
    EnvironmentVariableView,
    OffloadedContent,
)
from tests.helpers.unit.config_override import config_overrides_context


def _detail(*, full_content: OffloadedContent | None = None) -> DraftVariableDetail:
    return DraftVariableDetail(
        id="variable-1",
        type=DraftVariableGroup.NODE,
        name="text",
        description="An output",
        selector=("llm", "text"),
        value_type="object",
        edited=True,
        visible=True,
        is_truncated=full_content is not None,
        value={"nested": [1, "two", None]},
        stored_value_type="object",
        full_content=full_content,
    )


def test_a_variable_serializes_its_value_and_hides_the_stored_type() -> None:
    assert dump_response(WorkflowDraftVariableResponse, _detail()) == {
        "id": "variable-1",
        "type": "node",
        "name": "text",
        "description": "An output",
        "selector": ["llm", "text"],
        "value_type": "object",
        "edited": True,
        "visible": True,
        "is_truncated": False,
        "value": {"nested": [1, "two", None]},
        "full_content": None,
    }


def test_offloaded_content_gets_a_signed_download_link() -> None:
    content = OffloadedContent(upload_file_id="upload-1", size_bytes=2048, value_type="string", length=None)

    with config_overrides_context(SECRET_KEY="field-test-secret", FILES_URL="https://files.example.test"):
        body = dump_response(WorkflowDraftVariableResponse, _detail(full_content=content))

    full_content = body["full_content"]
    assert {key: full_content[key] for key in ("size_bytes", "value_type", "length")} == {
        "size_bytes": 2048,
        "value_type": "string",
        "length": None,
    }
    assert full_content["download_url"].startswith("https://files.example.test/files/upload-1/file-preview?")
    assert "as_attachment=true" in full_content["download_url"]
    assert "sign=" in full_content["download_url"]


@pytest.mark.parametrize("total", [3, None])
def test_a_page_lists_summaries_without_values(total: int | None) -> None:
    summary = DraftVariableSummary(
        id="variable-1",
        type=DraftVariableGroup.SYSTEM,
        name="query",
        description="",
        selector=("sys", "query"),
        value_type="string",
        edited=False,
        visible=True,
        is_truncated=False,
    )

    body = dump_response(
        WorkflowDraftVariableListWithoutValueResponse, DraftVariablePage(items=(summary,), total=total)
    )

    assert body["total"] == total
    assert body["items"] == [
        {
            "id": "variable-1",
            "type": "sys",
            "name": "query",
            "description": "",
            "selector": ["sys", "query"],
            "value_type": "string",
            "edited": False,
            "visible": True,
            "is_truncated": False,
        }
    ]


def test_environment_variables_keep_their_definition_value() -> None:
    variable = EnvironmentVariableView(
        id="environment-1",
        type="env",
        name="limits",
        description="",
        selector=("env", "limits"),
        value_type="object",
        value={"rpm": 60},
        edited=False,
        visible=True,
        editable=True,
    )

    assert dump_response(EnvironmentVariableListResponse, {"items": [variable]})["items"][0]["value"] == {"rpm": 60}
