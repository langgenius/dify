"""Unit tests for refreshing expiring signed file URLs in stored payloads."""

from __future__ import annotations

import base64
import json
from enum import Enum

from pydantic import BaseModel

from graphon.file import FileTransferMethod
from graphon.file.constants import FILE_MODEL_IDENTITY
from libs.file_url_refresh import FileUrlPayloadValue, SerializedFilePayload, refresh_file_urls


class _RecordingFileUrlSigner:
    """In-memory FileUrlSigner implementation that records every signed record id."""

    def __init__(self) -> None:
        self.signed: dict[str, str] = {}

    def sign_upload_file_url(self, upload_file_id: str) -> str:
        self.signed[upload_file_id] = "upload"
        return f"http://files.example/files/{upload_file_id}/file-preview?timestamp=1&sign=fresh-{upload_file_id}"

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str:
        self.signed[tool_file_id] = "tool"
        return f"http://files.example/files/tools/{tool_file_id}{extension}?timestamp=1&sign=fresh-{tool_file_id}"


class _FailingFileUrlSigner:
    """FileUrlSigner implementation that raises to exercise graceful degradation."""

    def sign_upload_file_url(self, upload_file_id: str) -> str:
        raise RuntimeError(f"workflow file runtime is not configured for {upload_file_id}")

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str:
        raise RuntimeError(f"workflow file runtime is not configured for {tool_file_id}{extension}")


class _LegacyTransferMethod(Enum):
    LOCAL_FILE = "local_file"


class _FileListPayload(BaseModel):
    tupian: list[SerializedFilePayload]


class _NestedFilesContainer(BaseModel):
    nested: list[SerializedFilePayload]


class _OuterNestedPayload(BaseModel):
    outer: list[_NestedFilesContainer]


def _local_file_payload(
    *,
    related_id: str | None = "d3f1a2b4-0000-0000-0000-000000000001",
    reference: str | None = None,
    transfer_method: FileTransferMethod = FileTransferMethod.LOCAL_FILE,
) -> SerializedFilePayload:
    if reference is not None:
        return SerializedFilePayload(
            dify_model_identity=FILE_MODEL_IDENTITY,
            id=None,
            type="image",
            transfer_method=transfer_method,
            reference=reference,
            related_id=related_id,
            filename="IMG_3559.jpg",
            extension=".jpg",
            mime_type="image/jpeg",
            url="http://files.example/files/d3f1a2b4-0000-0000-0000-000000000001/file-preview?timestamp=1&sign=stale",
        )
    return SerializedFilePayload(
        dify_model_identity=FILE_MODEL_IDENTITY,
        id=None,
        type="image",
        transfer_method=transfer_method,
        related_id=related_id,
        filename="IMG_3559.jpg",
        extension=".jpg",
        mime_type="image/jpeg",
        url="http://files.example/files/d3f1a2b4-0000-0000-0000-000000000001/file-preview?timestamp=1&sign=stale",
    )


def _to_wire_dict(file_payload: SerializedFilePayload) -> dict[str, FileUrlPayloadValue]:
    return file_payload.model_dump(mode="json", exclude_unset=True)


class TestRefreshFileUrls:
    def test_resigns_local_file_url(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = {"tupian": [_to_wire_dict(_local_file_payload())]}

        refreshed = refresh_file_urls(payload, signer=signer)

        parsed = _FileListPayload.model_validate(refreshed)
        url = parsed.tupian[0].url
        assert url is not None
        assert "sign=fresh-d3f1a2b4-0000-0000-0000-000000000001" in url
        assert signer.signed == {"d3f1a2b4-0000-0000-0000-000000000001": "upload"}

    def test_resigns_tool_file_url_with_extension(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = _to_wire_dict(
            SerializedFilePayload(
                dify_model_identity=FILE_MODEL_IDENTITY,
                type="image",
                transfer_method=FileTransferMethod.TOOL_FILE,
                related_id="aaaabbbb-0000-0000-0000-000000000002",
                extension=".png",
                url="http://files.example/files/tools/aaaabbbb-0000-0000-0000-000000000002.png?sign=stale",
            )
        )

        refreshed = SerializedFilePayload.model_validate(refresh_file_urls(payload, signer=signer))

        assert refreshed.url is not None
        assert refreshed.url.startswith("http://files.example/files/tools/aaaabbbb-0000-0000-0000-000000000002.png?")
        assert "sign=fresh-aaaabbbb-0000-0000-0000-000000000002" in refreshed.url

    def test_tool_file_without_extension_falls_back_to_bin(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = _to_wire_dict(
            SerializedFilePayload(
                dify_model_identity=FILE_MODEL_IDENTITY,
                type="image",
                transfer_method=FileTransferMethod.TOOL_FILE,
                related_id="aaaabbbb-0000-0000-0000-000000000003",
                extension=None,
                url="http://files.example/files/tools/aaaabbbb-0000-0000-0000-000000000003?sign=stale",
            )
        )

        refreshed = SerializedFilePayload.model_validate(refresh_file_urls(payload, signer=signer))

        assert refreshed.url is not None
        assert "/tools/aaaabbbb-0000-0000-0000-000000000003.bin?" in refreshed.url

    def test_remote_url_files_are_left_untouched(self) -> None:
        signer = _RecordingFileUrlSigner()
        external = "https://cdn.example.com/picture.jpg"
        payload = _to_wire_dict(
            SerializedFilePayload(
                dify_model_identity=FILE_MODEL_IDENTITY,
                type="image",
                transfer_method=FileTransferMethod.REMOTE_URL,
                remote_url=external,
                url=external,
            )
        )

        assert refresh_file_urls(payload, signer=signer) == payload
        assert signer.signed == {}

    def test_file_without_record_id_is_kept_as_is(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = _to_wire_dict(_local_file_payload(related_id=None))

        assert refresh_file_urls(payload, signer=signer) == payload
        assert signer.signed == {}

    def test_non_file_values_pass_through(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload: dict[str, FileUrlPayloadValue] = {
            "inputs": {"query": "hi", "count": 2, "tags": ["a", "b"]},
            "status": "succeeded",
        }

        assert refresh_file_urls(payload, signer=signer) == payload
        assert signer.signed == {}

    def test_resigns_files_nested_in_lists_and_dicts(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = {
            "outer": [
                {"nested": [_to_wire_dict(_local_file_payload())]},
            ],
        }

        refreshed = refresh_file_urls(payload, signer=signer)

        parsed = _OuterNestedPayload.model_validate(refreshed)
        url = parsed.outer[0].nested[0].url
        assert url is not None
        assert "sign=fresh-d3f1a2b4-0000-0000-0000-000000000001" in url

    def test_signing_failure_keeps_original_mapping(self) -> None:
        payload = _to_wire_dict(_local_file_payload())

        refreshed = refresh_file_urls(payload, signer=_FailingFileUrlSigner())

        assert refreshed == payload

    def test_accepts_enum_transfer_method(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload: dict[str, FileUrlPayloadValue] = {
            **_to_wire_dict(_local_file_payload()),
            "transfer_method": _LegacyTransferMethod.LOCAL_FILE,
        }

        refreshed = SerializedFilePayload.model_validate(refresh_file_urls(payload, signer=signer))

        assert refreshed.url is not None
        assert "sign=fresh-d3f1a2b4-0000-0000-0000-000000000001" in refreshed.url

    def test_resolves_canonical_file_reference(self) -> None:
        signer = _RecordingFileUrlSigner()
        record_id = "ccccdddd-0000-0000-0000-000000000004"
        encoded = base64.urlsafe_b64encode(json.dumps({"record_id": record_id}).encode()).decode()
        payload = _to_wire_dict(
            _local_file_payload(
                related_id=None,
                reference=f"dify-file-ref:{encoded}",
            )
        )

        refreshed = SerializedFilePayload.model_validate(refresh_file_urls(payload, signer=signer))

        assert refreshed.url is not None
        assert f"sign=fresh-{record_id}" in refreshed.url
        assert signer.signed == {record_id: "upload"}
