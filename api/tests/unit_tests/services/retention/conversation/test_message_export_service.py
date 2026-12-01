import datetime
import json

import pytest

from services.retention.conversation.message_export_service import AppMessageExportService
from tests.helpers.unit.model_factories import make_message


def test_validate_export_filename_accepts_relative_path() -> None:
    assert AppMessageExportService.validate_export_filename("exports/2026/test01") == "exports/2026/test01"


@pytest.mark.parametrize(
    "filename",
    [
        "test01.jsonl.gz",
        "test01.jsonl",
        "test01.gz",
        "/tmp/test01",
        "exports/../test01",
        "bad\x00name",
        "bad\tname",
        "a" * 1025,
    ],
)
def test_validate_export_filename_rejects_invalid_values(filename: str) -> None:
    with pytest.raises(
        ValueError,
        match=(
            "(?:\\-\\-filename is too long; max length is 1024\\.|\\-\\-filename "
            "must be a relative path; absolute paths are not allowed\\.|"
            "\\-\\-filename must not contain '\\.' or '\\.\\.' path segments\\.|"
            "\\-\\-filename must not contain control characters or NUL\\.|"
            "\\-\\-filename must not include \\.jsonl\\.gz/\\.jsonl/\\.gz suffix; "
            "pass base filename only\\.)"
        ),
    ):
        AppMessageExportService.validate_export_filename(filename)


def test_service_derives_output_names_from_filename_base() -> None:
    service = AppMessageExportService(
        app_id="736b9b03-20f2-4697-91da-8d00f6325900",
        start_from=None,
        end_before=datetime.datetime(2026, 3, 1),
        filename="exports/2026/test01",
        batch_size=1000,
        use_cloud_storage=True,
        dry_run=True,
    )

    assert service._filename_base == "exports/2026/test01"
    assert service.output_gz_name == "exports/2026/test01.jsonl.gz"
    assert service.output_jsonl_name == "exports/2026/test01.jsonl"


@pytest.mark.parametrize(
    ("metadata", "expected_resources"),
    [
        pytest.param(json.dumps({"retriever_resources": [{"id": "r1"}]}), [{"id": "r1"}], id="valid-json"),
        pytest.param("{not json", [], id="invalid-json"),
        pytest.param('{"retriever_resources": ["bad entry"]}', [], id="invalid-resource"),
    ],
)
def test_build_record_exports_inputs_and_retriever_resources(
    metadata: str, expected_resources: list[dict[str, str]]
) -> None:
    """Pass through message inputs and return empty resources for malformed metadata."""
    inputs = {"question": "q", "nested": {"items": [1, False, None]}}
    message = make_message(inputs=inputs, query="q", answer="a")
    message.message_metadata = metadata
    record = AppMessageExportService._build_record(message, {})

    assert record.message_id == message.id
    assert record.inputs == inputs
    assert record.retriever_resources == expected_resources
