import binascii
from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from core.plugin.entities.request import RequestRequestDownloadFile, TriggerDispatchResponse
from core.workflow.file_reference import build_file_reference


def test_request_download_file_accepts_tool_file_reference() -> None:
    reference = build_file_reference(record_id="tool-file-1")
    payload = RequestRequestDownloadFile.model_validate(
        {
            "tenant_id": "tenant-1",
            "user_id": "user-1",
            "user_from": "account",
            "invoke_from": "debugger",
            "file": {
                "transfer_method": "tool_file",
                "reference": reference,
            },
        }
    )

    assert payload.file.transfer_method == "tool_file"
    assert payload.file.reference == reference
    assert payload.for_external is True


@pytest.mark.parametrize("source", ["service-api", "mcp"])
def test_request_download_file_accepts_remote_url(source: str) -> None:
    payload = RequestRequestDownloadFile.model_validate(
        {
            "tenant_id": "tenant-1",
            "user_id": "user-1",
            "user_from": "end-user",
            "invoke_from": source,
            "file": {
                "transfer_method": "remote_url",
                "url": "https://example.com/report.pdf",
            },
        }
    )

    assert payload.file.transfer_method == "remote_url"
    assert payload.file.url == "https://example.com/report.pdf"
    assert payload.invoke_from == source


def test_request_download_file_accepts_internal_download_request() -> None:
    reference = build_file_reference(record_id="tool-file-1")
    payload = RequestRequestDownloadFile.model_validate(
        {
            "tenant_id": "tenant-1",
            "user_id": "user-1",
            "user_from": "account",
            "invoke_from": "debugger",
            "file": {
                "transfer_method": "tool_file",
                "reference": reference,
            },
            "for_external": False,
        }
    )

    assert payload.for_external is False


def test_request_download_file_rejects_remote_url_without_url() -> None:
    with pytest.raises(ValidationError, match="url is required"):
        _ = RequestRequestDownloadFile.model_validate(
            {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "invoke_from": "debugger",
                "file": {
                    "transfer_method": "remote_url",
                },
            }
        )


def test_request_download_file_rejects_remote_url_with_reference() -> None:
    reference = build_file_reference(record_id="tool-file-1")
    with pytest.raises(ValidationError, match="reference is not allowed"):
        _ = RequestRequestDownloadFile.model_validate(
            {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "invoke_from": "debugger",
                "file": {
                    "transfer_method": "remote_url",
                    "url": "https://example.com/report.pdf",
                    "reference": reference,
                },
            }
        )


@pytest.mark.parametrize("transfer_method", ["tool_file", "local_file"])
def test_request_download_file_rejects_non_remote_without_reference(transfer_method: str) -> None:
    with pytest.raises(ValidationError, match="reference is required"):
        _ = RequestRequestDownloadFile.model_validate(
            {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "invoke_from": "debugger",
                "file": {
                    "transfer_method": transfer_method,
                },
            }
        )


def test_request_download_file_rejects_non_canonical_reference() -> None:
    with pytest.raises(ValidationError, match="canonical Dify file reference"):
        _ = RequestRequestDownloadFile.model_validate(
            {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "invoke_from": "debugger",
                "file": {
                    "transfer_method": "tool_file",
                    "reference": "raw-tool-file-uuid",
                },
            }
        )


@pytest.mark.parametrize("transfer_method", ["tool_file", "local_file", "datasource_file"])
def test_request_download_file_rejects_non_remote_with_url(transfer_method: str) -> None:
    reference = build_file_reference(record_id="tool-file-1")
    with pytest.raises(ValidationError, match="url is not allowed"):
        _ = RequestRequestDownloadFile.model_validate(
            {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "invoke_from": "debugger",
                "file": {
                    "transfer_method": transfer_method,
                    "reference": reference,
                    "url": "https://example.com/report.pdf",
                },
            }
        )


def test_trigger_dispatch_response() -> None:
    raw_http_response = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{"message": "Hello, world!"}'

    data: Mapping[str, object] = {
        "user_id": "123",
        "events": ["event1", "event2"],
        "response": binascii.hexlify(raw_http_response).decode(),
        "payload": {"key": "value"},
    }

    response = TriggerDispatchResponse.model_validate(data)

    assert response.response.status_code == 200
    assert response.response.headers["Content-Type"] == "application/json"
    assert response.response.get_data(as_text=True) == '{"message": "Hello, world!"}'
