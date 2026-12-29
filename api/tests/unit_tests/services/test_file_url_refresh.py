"""Unit tests for refreshing expiring signed file URLs in stored payloads."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from enum import Enum
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, selectinload

from core.workflow.file_reference import build_file_reference
from extensions.storage.storage_type import StorageType
from fields.workflow_run_fields import (
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionResponse,
    node_execution_response_source,
    workflow_run_response_source,
)
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import FileTransferMethod, FileType
from graphon.file.constants import FILE_MODEL_IDENTITY
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.tools import ToolFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from services.file_url_refresh import FileUrlPayloadValue, SerializedFilePayload, refresh_file_urls
from services.workflow_node_execution_trace_service import WorkflowNodeExecutionTrace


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


class _AllowAllAuthorizer:
    """In-memory FileRecordAuthorizer that authorizes every requested id for tenant-1."""

    def authorize_upload_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        return frozenset(file_ids) if tenant_id == "tenant-1" else frozenset()

    def authorize_tool_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        return frozenset(file_ids) if tenant_id == "tenant-1" else frozenset()


class _RaisingSqlAuthorizer:
    """In-memory FileRecordAuthorizer that raises SQLAlchemy OperationalError."""

    def authorize_upload_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        raise OperationalError(
            "SELECT 1", {"tenant_id": tenant_id, "file_ids": tuple(file_ids)}, RuntimeError("db unavailable")
        )

    def authorize_tool_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        raise OperationalError(
            "SELECT 1", {"tenant_id": tenant_id, "file_ids": tuple(file_ids)}, RuntimeError("db unavailable")
        )


class _CountingAuthorizer:
    """In-memory FileRecordAuthorizer that records calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, frozenset[str]]] = []

    def authorize_upload_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        ids = frozenset(file_ids)
        self.calls.append(("upload", tenant_id, ids))
        return ids

    def authorize_tool_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        ids = frozenset(file_ids)
        self.calls.append(("tool", tenant_id, ids))
        return ids


class _UntrustedTenantObject:
    """Arbitrary non-Mapping object exposing a tenant_id attribute."""

    def __init__(self, *, id: str, tenant_id: str, outputs_dict: dict[str, FileUrlPayloadValue]) -> None:
        self.id = id
        self.tenant_id = tenant_id
        self.graph_dict: dict[str, FileUrlPayloadValue] = {}
        self.inputs_dict: dict[str, FileUrlPayloadValue] = {}
        self.outputs_dict = outputs_dict


class _FailingFileUrlSigner:
    """FileUrlSigner implementation that raises to exercise graceful degradation."""

    def sign_upload_file_url(self, upload_file_id: str) -> str:
        raise RuntimeError(f"workflow file runtime is not configured for {upload_file_id}")

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str:
        raise RuntimeError(f"workflow file runtime is not configured for {tool_file_id}{extension}")


def _store_upload_file(session: Session, *, tenant_id: str, name: str = "photo.jpg") -> UploadFile:
    row = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.OPENDAL,
        key=f"upload_files/{tenant_id}/{uuid4()}.jpg",
        name=name,
        size=1024,
        extension="jpg",
        mime_type="image/jpeg",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime.now(UTC).replace(tzinfo=None),
        used=False,
    )
    session.add(row)
    session.flush()
    return row


def _store_tool_file(
    session: Session,
    *,
    tenant_id: str,
    mimetype: str = "image/png",
    name: str = "artifact.png",
    agent_run_id: str | None = None,
) -> ToolFile:
    row = ToolFile(
        tenant_id=tenant_id,
        user_id="account-1",
        conversation_id=None,
        file_key=f"tools/{tenant_id}/{uuid4()}",
        mimetype=mimetype,
        name=name,
        agent_run_id=agent_run_id,
    )
    session.add(row)
    session.flush()
    return row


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

        refreshed = refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())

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

        refreshed = SerializedFilePayload.model_validate(
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())
        )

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

        refreshed = SerializedFilePayload.model_validate(
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())
        )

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

        assert (
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()) == payload
        )
        assert signer.signed == {}

    def test_file_without_record_id_is_kept_as_is(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = _to_wire_dict(_local_file_payload(related_id=None))

        assert (
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()) == payload
        )
        assert signer.signed == {}

    def test_non_file_values_pass_through(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload: dict[str, FileUrlPayloadValue] = {
            "inputs": {"query": "hi", "count": 2, "tags": ["a", "b"]},
            "status": "succeeded",
        }

        assert (
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()) == payload
        )
        assert signer.signed == {}

    def test_resigns_files_nested_in_lists_and_dicts(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = {
            "outer": [
                {"nested": [_to_wire_dict(_local_file_payload())]},
            ],
        }

        refreshed = refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())

        parsed = _OuterNestedPayload.model_validate(refreshed)
        url = parsed.outer[0].nested[0].url
        assert url is not None
        assert "sign=fresh-d3f1a2b4-0000-0000-0000-000000000001" in url

    def test_signing_failure_keeps_original_mapping(self) -> None:
        payload = _to_wire_dict(_local_file_payload())

        refreshed = refresh_file_urls(
            payload,
            tenant_id="tenant-1",
            signer=_FailingFileUrlSigner(),
            authorizer=_AllowAllAuthorizer(),
        )

        assert refreshed == payload

    def test_accepts_enum_transfer_method(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload: dict[str, FileUrlPayloadValue] = {
            **_to_wire_dict(_local_file_payload()),
            "transfer_method": _LegacyTransferMethod.LOCAL_FILE,
        }

        refreshed = SerializedFilePayload.model_validate(
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())
        )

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

        refreshed = SerializedFilePayload.model_validate(
            refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())
        )

        assert refreshed.url is not None
        assert f"sign=fresh-{record_id}" in refreshed.url
        assert signer.signed == {record_id: "upload"}

    def test_drops_undeclared_fields_when_refreshing_and_preserving(self) -> None:
        signer = _RecordingFileUrlSigner()
        local_payload: dict[str, FileUrlPayloadValue] = {
            **_to_wire_dict(_local_file_payload()),
            "size": 2048,
            "storage_key": "internal/secret-key",
            "tenant_id": "tenant-1",
        }

        refreshed_local = refresh_file_urls(
            local_payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()
        )

        assert isinstance(refreshed_local, dict)
        assert "storage_key" not in refreshed_local
        assert "tenant_id" not in refreshed_local
        assert refreshed_local["size"] == 2048
        assert isinstance(refreshed_local["url"], str)
        assert "sign=fresh-d3f1a2b4-0000-0000-0000-000000000001" in refreshed_local["url"]

        remote_payload: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "remote_url": "https://cdn.example.com/picture.jpg",
            "url": "https://cdn.example.com/picture.jpg",
            "unexpected": "should-not-leak",
        }

        refreshed_remote = refresh_file_urls(
            remote_payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()
        )

        assert refreshed_remote == {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "remote_url": "https://cdn.example.com/picture.jpg",
            "url": "https://cdn.example.com/picture.jpg",
        }

    def test_preserves_datasource_file_id_and_size_without_signing(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload = _to_wire_dict(
            SerializedFilePayload(
                dify_model_identity=FILE_MODEL_IDENTITY,
                type="document",
                transfer_method=FileTransferMethod.DATASOURCE_FILE,
                datasource_file_id="ds-0000-0000-0000-000000000005",
                filename="notes.pdf",
                extension=".pdf",
                mime_type="application/pdf",
                size=4096,
            )
        )

        refreshed = refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())

        assert refreshed == payload
        assert signer.signed == {}

    def test_validates_size_metadata_and_degrades_on_invalid_payload(self) -> None:
        signer = _RecordingFileUrlSigner()
        invalid_payload: dict[str, FileUrlPayloadValue] = {
            **_to_wire_dict(_local_file_payload()),
            "size": "not-an-int",
        }

        with pytest.raises(ValidationError):
            SerializedFilePayload.model_validate(invalid_payload)

        refreshed = refresh_file_urls(
            invalid_payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer()
        )

        assert refreshed == invalid_payload
        assert signer.signed == {}

    def test_sets_refreshed_url_when_url_was_omitted(self) -> None:
        signer = _RecordingFileUrlSigner()
        payload: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.LOCAL_FILE.value,
            "related_id": "eeeeffff-0000-0000-0000-000000000006",
            "size": 512,
        }

        refreshed = refresh_file_urls(payload, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())

        assert refreshed == {
            **payload,
            "url": "http://files.example/files/eeeeffff-0000-0000-0000-000000000006/file-preview?timestamp=1&sign=fresh-eeeeffff-0000-0000-0000-000000000006",
        }
        assert signer.signed == {"eeeeffff-0000-0000-0000-000000000006": "upload"}

    def test_tool_file_videos_are_left_untouched_for_ownership_scoped_refresh(self) -> None:
        signer = _RecordingFileUrlSigner()
        video_id = "11112222-3333-4444-5555-666677778888"
        encoded = base64.urlsafe_b64encode(json.dumps({"record_id": video_id}).encode()).decode()
        payloads: list[dict[str, FileUrlPayloadValue]] = [
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "video",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "mime_type": "video/mp4",
                "related_id": video_id,
                "url": "/files/tools/expired.mp4",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": FileType.VIDEO.value,
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "mime_type": "video/mp4",
                "related_id": None,
                "reference": f"dify-file-ref:{encoded}",
                "url": "/files/tools/expired.mp4",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "video",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "mime_type": "video/mp4",
                "related_id": "invalid",
                "url": "/files/tools/expired.mp4",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "video",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "mime_type": "video/mp4",
                "related_id": video_id,
                "url": None,
            },
        ]

        assert (
            refresh_file_urls(payloads, tenant_id="tenant-1", signer=signer, authorizer=_AllowAllAuthorizer())
            == payloads
        )
        assert signer.signed == {}

    def test_missing_tenant_id_fails_closed_without_signing(self) -> None:
        signer = _RecordingFileUrlSigner()
        upload_id = str(uuid4())
        tool_id = str(uuid4())
        payloads: list[dict[str, FileUrlPayloadValue]] = [
            _to_wire_dict(_local_file_payload(related_id=upload_id)),
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "related_id": tool_id,
                "extension": ".png",
                "url": f"http://files.example/files/tools/{tool_id}.png?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "reference": build_file_reference(record_id=upload_id),
                "related_id": upload_id,
                "remote_url": f"http://files.example/files/{upload_id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{upload_id}/file-preview?sign=stale",
            },
        ]

        assert refresh_file_urls(payloads, tenant_id=None, signer=signer, authorizer=_AllowAllAuthorizer()) == payloads
        assert signer.signed == {}

    def test_tool_file_authorization_enforces_tenant_agent_and_mimetype_against_db(
        self, sqlite_session: Session
    ) -> None:
        signer = _RecordingFileUrlSigner()
        foreign_tool = _store_tool_file(sqlite_session, tenant_id="tenant-2", mimetype="image/png")
        agent_tool = _store_tool_file(
            sqlite_session, tenant_id="tenant-1", mimetype="image/png", agent_run_id=str(uuid4())
        )
        video_tool = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="video/mp4", name="clip.mp4")
        video_upper_tool = _store_tool_file(
            sqlite_session, tenant_id="tenant-1", mimetype="VIDEO/MP4", name="clip2.mp4"
        )
        video_param_tool = _store_tool_file(
            sqlite_session, tenant_id="tenant-1", mimetype="video/mp4; codecs=avc1", name="clip3.mp4"
        )
        video_padded_tool = _store_tool_file(
            sqlite_session, tenant_id="tenant-1", mimetype=" video/mp4 ", name="clip4.mp4"
        )
        empty_mime_tool = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="   ", name="empty.bin")
        owned_image = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="image/png", name="pic.png")
        owned_doc = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="application/pdf", name="doc.pdf")
        owned_audio = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="audio/mpeg", name="a.mp3")
        owned_custom = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="text/plain", name="note.txt")
        sqlite_session.commit()

        def make_entry(tool_id: str, declared_type: str, extension: str) -> dict[str, FileUrlPayloadValue]:
            return {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": declared_type,
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "related_id": tool_id,
                "extension": extension,
                "url": f"http://files.example/files/tools/{tool_id}{extension}?sign=stale",
            }

        denied_payloads = [
            make_entry(foreign_tool.id, "image", ".png"),
            make_entry(agent_tool.id, "image", ".png"),
            make_entry(video_tool.id, "image", ".mp4"),
            make_entry(video_upper_tool.id, "image", ".mp4"),
            make_entry(video_param_tool.id, "image", ".mp4"),
            make_entry(video_padded_tool.id, "image", ".mp4"),
            make_entry(empty_mime_tool.id, "custom", ".bin"),
        ]
        allowed_payloads = [
            make_entry(owned_image.id, "image", ".png"),
            make_entry(owned_doc.id, "document", ".pdf"),
            make_entry(owned_audio.id, "audio", ".mp3"),
            make_entry(owned_custom.id, "custom", ".txt"),
        ]

        refreshed = refresh_file_urls(
            [*denied_payloads, *allowed_payloads],
            tenant_id="tenant-1",
            signer=signer,
        )

        assert isinstance(refreshed, list)
        assert refreshed[: len(denied_payloads)] == denied_payloads
        for item, expected in zip(
            refreshed[len(denied_payloads) :], (owned_image, owned_doc, owned_audio, owned_custom), strict=True
        ):
            assert isinstance(item, dict)
            assert isinstance(item["url"], str)
            assert f"sign=fresh-{expected.id}" in item["url"]
        assert signer.signed == {
            owned_image.id: "tool",
            owned_doc.id: "tool",
            owned_audio.id: "tool",
            owned_custom.id: "tool",
        }

    def test_upload_backed_remote_url_refreshes_preview_and_external_passes_through(
        self, sqlite_session: Session
    ) -> None:
        signer = _RecordingFileUrlSigner()
        owned_upload = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        foreign_upload = _store_upload_file(sqlite_session, tenant_id="tenant-2")
        sqlite_session.commit()

        owned_remote: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": build_file_reference(record_id=owned_upload.id),
            "related_id": owned_upload.id,
            "remote_url": f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale",
            "url": f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale",
        }
        owned_remote_no_url: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": build_file_reference(record_id=owned_upload.id),
            "remote_url": f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale",
        }
        foreign_remote: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": build_file_reference(record_id=foreign_upload.id),
            "related_id": foreign_upload.id,
            "remote_url": f"http://files.example/files/{foreign_upload.id}/file-preview?sign=stale",
            "url": f"http://files.example/files/{foreign_upload.id}/file-preview?sign=stale",
        }
        external_remote: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "remote_url": "https://cdn.example.com/picture.jpg",
            "url": "https://cdn.example.com/picture.jpg",
        }
        non_canonical_remote: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned_upload.id,
            "remote_url": "https://cdn.example.com/picture.jpg",
            "url": "https://cdn.example.com/picture.jpg",
        }
        malformed_ref_remote: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": "dify-file-ref:not-valid-base64",
            "related_id": owned_upload.id,
            "remote_url": "https://cdn.example.com/picture.jpg",
            "url": "https://cdn.example.com/picture.jpg",
        }

        refreshed = refresh_file_urls(
            [
                owned_remote,
                owned_remote_no_url,
                foreign_remote,
                external_remote,
                non_canonical_remote,
                malformed_ref_remote,
            ],
            tenant_id="tenant-1",
            signer=signer,
        )

        assert isinstance(refreshed, list)
        expected_fresh = (
            f"http://files.example/files/{owned_upload.id}/file-preview?timestamp=1&sign=fresh-{owned_upload.id}"
        )
        assert refreshed[0] == {**owned_remote, "url": expected_fresh, "remote_url": expected_fresh}
        assert refreshed[1] == {**owned_remote_no_url, "url": expected_fresh, "remote_url": expected_fresh}
        assert refreshed[2] == foreign_remote
        assert refreshed[3] == external_remote
        assert refreshed[4] == non_canonical_remote
        assert refreshed[5] == malformed_ref_remote
        assert signer.signed == {owned_upload.id: "upload"}

    def test_response_models_use_trusted_source_tenant_and_reject_dict_tenant_id(self, sqlite_session: Session) -> None:
        owned_upload = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        owned_tool = _store_tool_file(sqlite_session, tenant_id="tenant-1", mimetype="image/png")
        foreign_tool = _store_tool_file(sqlite_session, tenant_id="tenant-2", mimetype="image/png")
        run = WorkflowRun(
            id=str(uuid4()),
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="wf-1",
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
            version="v1",
            graph="{}",
            inputs=json.dumps(
                {
                    "upload": {
                        "dify_model_identity": FILE_MODEL_IDENTITY,
                        "type": "image",
                        "transfer_method": "remote_url",
                        "reference": build_file_reference(record_id=owned_upload.id),
                        "remote_url": f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale",
                        "url": f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale",
                    }
                }
            ),
            status=WorkflowExecutionStatus.SUCCEEDED,
            outputs=json.dumps(
                {
                    "foreign": {
                        "dify_model_identity": FILE_MODEL_IDENTITY,
                        "type": "image",
                        "transfer_method": "tool_file",
                        "related_id": foreign_tool.id,
                        "extension": ".png",
                        "url": f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale",
                    },
                    "owned": {
                        "dify_model_identity": FILE_MODEL_IDENTITY,
                        "type": "image",
                        "transfer_method": "tool_file",
                        "related_id": owned_tool.id,
                        "extension": ".png",
                        "url": f"http://files.example/files/tools/{owned_tool.id}.png?sign=stale",
                    },
                }
            ),
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
        )
        execution = WorkflowNodeExecutionModel(
            id=str(uuid4()),
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="wf-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            index=1,
            node_id="code-1",
            node_type="code",
            title="Code",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
        )
        execution.outputs = run.outputs
        sqlite_session.add_all([run, execution])
        sqlite_session.commit()
        loaded_execution = sqlite_session.scalar(
            select(WorkflowNodeExecutionModel)
            .options(selectinload(WorkflowNodeExecutionModel.offload_data))
            .where(WorkflowNodeExecutionModel.id == execution.id)
        )
        assert loaded_execution is not None

        detail = WorkflowRunDetailResponse.model_validate(workflow_run_response_source(run, session=sqlite_session))
        assert detail.inputs["upload"]["url"] != f"http://files.example/files/{owned_upload.id}/file-preview?sign=stale"
        assert detail.inputs["upload"]["remote_url"] == detail.inputs["upload"]["url"]
        assert detail.outputs["foreign"]["url"] == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        assert detail.outputs["owned"]["url"] != f"http://files.example/files/tools/{owned_tool.id}.png?sign=stale"

        node_resp = WorkflowRunNodeExecutionResponse.model_validate(
            node_execution_response_source(loaded_execution, session=sqlite_session)
        )
        assert (
            node_resp.outputs["foreign"]["url"] == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        )
        assert node_resp.outputs["owned"]["url"] != f"http://files.example/files/tools/{owned_tool.id}.png?sign=stale"

        trace = WorkflowNodeExecutionTrace(
            id=execution.id,
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="wf-1",
            triggered_from="workflow-run",
            created_by="account-1",
            outputs=run.outputs_dict,
        )
        trace_resp = WorkflowRunNodeExecutionResponse.model_validate(trace, from_attributes=True)
        assert (
            trace_resp.outputs["foreign"]["url"] == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        )
        assert trace_resp.outputs["owned"]["url"] != f"http://files.example/files/tools/{owned_tool.id}.png?sign=stale"

        spoofed_dict_resp = WorkflowRunDetailResponse.model_validate(
            {
                "id": run.id,
                "tenant_id": "tenant-2",
                "graph_dict": {},
                "inputs_dict": {},
                "outputs_dict": {
                    "foreign": {
                        "dify_model_identity": FILE_MODEL_IDENTITY,
                        "type": "image",
                        "transfer_method": "tool_file",
                        "related_id": foreign_tool.id,
                        "extension": ".png",
                        "url": f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale",
                    }
                },
            }
        )
        assert (
            spoofed_dict_resp.outputs["foreign"]["url"]
            == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        )

        untrusted_obj_resp = WorkflowRunDetailResponse.model_validate(
            _UntrustedTenantObject(
                id=run.id,
                tenant_id="tenant-2",
                outputs_dict={
                    "foreign": {
                        "dify_model_identity": FILE_MODEL_IDENTITY,
                        "type": "image",
                        "transfer_method": "tool_file",
                        "related_id": foreign_tool.id,
                        "extension": ".png",
                        "url": f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale",
                    }
                },
            ),
            from_attributes=True,
        )
        assert (
            untrusted_obj_resp.outputs["foreign"]["url"]
            == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        )

        process_trace = WorkflowNodeExecutionTrace(
            id=execution.id,
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="wf-1",
            triggered_from="workflow-run",
            created_by="account-1",
            process_data=run.outputs_dict,
        )
        process_resp = WorkflowRunNodeExecutionResponse.model_validate(process_trace, from_attributes=True)
        assert (
            process_resp.process_data["foreign"]["url"]
            == f"http://files.example/files/tools/{foreign_tool.id}.png?sign=stale"
        )
        assert (
            process_resp.process_data["owned"]["url"]
            != f"http://files.example/files/tools/{owned_tool.id}.png?sign=stale"
        )

    def test_whitespace_tenant_id_fails_closed_without_querying_or_signing(self) -> None:
        signer = _RecordingFileUrlSigner()
        authorizer = _CountingAuthorizer()
        upload_id = str(uuid4())
        tool_id = str(uuid4())
        payloads: list[dict[str, FileUrlPayloadValue]] = [
            _to_wire_dict(_local_file_payload(related_id=upload_id)),
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "related_id": tool_id,
                "extension": ".png",
                "url": f"http://files.example/files/tools/{tool_id}.png?sign=stale",
            },
        ]

        assert refresh_file_urls(payloads, tenant_id="   ", signer=signer, authorizer=authorizer) == payloads
        assert authorizer.calls == []
        assert signer.signed == {}

    def test_sqlalchemy_error_in_authorizer_fails_closed(self) -> None:
        signer = _RecordingFileUrlSigner()
        upload_id = str(uuid4())
        tool_id = str(uuid4())
        payloads: list[dict[str, FileUrlPayloadValue]] = [
            _to_wire_dict(_local_file_payload(related_id=upload_id)),
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.TOOL_FILE.value,
                "related_id": tool_id,
                "extension": ".png",
                "url": f"http://files.example/files/tools/{tool_id}.png?sign=stale",
            },
        ]

        refreshed = refresh_file_urls(
            payloads,
            tenant_id="tenant-1",
            signer=signer,
            authorizer=_RaisingSqlAuthorizer(),
        )

        assert refreshed == payloads
        assert signer.signed == {}

    def test_legacy_upload_backed_remote_url_variants_refresh_matching_preview_urls(
        self,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(
            FILES_URL="http://files.example",
            INTERNAL_FILES_URL="http://internal-files.example",
        )
        signer = _RecordingFileUrlSigner()
        owned_related = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        owned_raw_ref = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        owned_upload_field = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        owned_relative = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        owned_internal = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        sqlite_session.commit()

        legacy_related: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned_related.id,
            "remote_url": f"http://files.example/files/{owned_related.id}/file-preview?sign=stale",
            "url": f"http://files.example/files/{owned_related.id}/file-preview?sign=stale",
        }
        legacy_raw_reference: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": owned_raw_ref.id.upper(),
            "remote_url": f"http://files.example/files/{owned_raw_ref.id}/image-preview?sign=stale",
        }
        legacy_upload_file_id: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "upload_file_id": owned_upload_field.id,
            "url": f"http://files.example/files/{owned_upload_field.id}/file-preview?sign=stale",
        }
        legacy_relative: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned_relative.id,
            "remote_url": f"/files/{owned_relative.id}/image-preview?sign=stale",
            "url": f"/files/{owned_relative.id}/file-preview?sign=stale",
        }
        legacy_internal: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned_internal.id,
            "remote_url": f"http://internal-files.example/files/{owned_internal.id}/file-preview?sign=stale",
            "url": f"http://internal-files.example/files/{owned_internal.id}/file-preview?sign=stale",
        }

        payloads = [legacy_related, legacy_raw_reference, legacy_upload_file_id, legacy_relative, legacy_internal]
        refreshed = refresh_file_urls(payloads, tenant_id="tenant-1", signer=signer)

        assert isinstance(refreshed, list)
        expected_ids = (
            owned_related.id,
            owned_raw_ref.id,
            owned_upload_field.id,
            owned_relative.id,
            owned_internal.id,
        )
        for original, item, file_id in zip(payloads, refreshed, expected_ids, strict=True):
            fresh = f"http://files.example/files/{file_id}/file-preview?timestamp=1&sign=fresh-{file_id}"
            assert item == {**original, "url": fresh, "remote_url": fresh}
        assert signer.signed == dict.fromkeys(expected_ids, "upload")

    def test_legacy_upload_backed_remote_url_rejects_untrusted_mismatched_and_foreign_entries(
        self,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(
            FILES_URL="http://files.example",
            INTERNAL_FILES_URL="",
        )
        signer = _RecordingFileUrlSigner()
        owned = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        other_owned = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        foreign = _store_upload_file(sqlite_session, tenant_id="tenant-2")
        sqlite_session.commit()

        rejected_payloads: list[dict[str, FileUrlPayloadValue]] = [
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"https://evil.example/files/{owned.id}/file-preview?sign=stale",
                "url": f"https://evil.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": "https://cdn.example.com/pic.png",
                "url": "https://cdn.example.com/pic.png",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"//files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://files.example:8080/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"https://files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://user@files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale#frag",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview\n",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": "https://cdn.example.com/pic.png",
                "url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{other_owned.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{other_owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{other_owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": owned.id,
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "reference": "dify-file-ref:not-valid-base64",
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "reference": "not-a-uuid",
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "related_id": foreign.id,
                "remote_url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "reference": foreign.id,
                "remote_url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "upload_file_id": foreign.id,
                "remote_url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
            },
            {
                "dify_model_identity": FILE_MODEL_IDENTITY,
                "type": "image",
                "transfer_method": FileTransferMethod.REMOTE_URL.value,
                "reference": build_file_reference(record_id=foreign.id),
                "related_id": owned.id,
                "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
                "url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
            },
        ]

        refreshed = refresh_file_urls(rejected_payloads, tenant_id="tenant-1", signer=signer)
        assert refreshed == rejected_payloads
        assert signer.signed == {}

        canonical_with_spoofed_related: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "reference": build_file_reference(record_id=owned.id),
            "related_id": foreign.id,
            "remote_url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
            "url": f"http://files.example/files/{foreign.id}/file-preview?sign=stale",
        }
        canonical_refreshed = refresh_file_urls(canonical_with_spoofed_related, tenant_id="tenant-1", signer=signer)
        expected_fresh = f"http://files.example/files/{owned.id}/file-preview?timestamp=1&sign=fresh-{owned.id}"
        assert canonical_refreshed == {
            **canonical_with_spoofed_related,
            "url": expected_fresh,
            "remote_url": expected_fresh,
        }
        assert signer.signed == {owned.id: "upload"}

    def test_legacy_upload_backed_remote_url_respects_empty_and_subpath_files_url(
        self,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
    ) -> None:
        owned = _store_upload_file(sqlite_session, tenant_id="tenant-1")
        sqlite_session.commit()

        config_overrides(FILES_URL="", INTERNAL_FILES_URL="")
        signer = _RecordingFileUrlSigner()
        absolute_payload: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned.id,
            "remote_url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
            "url": f"http://files.example/files/{owned.id}/file-preview?sign=stale",
        }
        relative_payload: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned.id,
            "remote_url": f"/files/{owned.id}/file-preview?sign=stale",
            "url": f"/files/{owned.id}/file-preview?sign=stale",
        }
        refreshed = refresh_file_urls([absolute_payload, relative_payload], tenant_id="tenant-1", signer=signer)
        assert isinstance(refreshed, list)
        expected_fresh = f"http://files.example/files/{owned.id}/file-preview?timestamp=1&sign=fresh-{owned.id}"
        assert refreshed[0] == absolute_payload
        assert refreshed[1] == {**relative_payload, "url": expected_fresh, "remote_url": expected_fresh}

        config_overrides(FILES_URL="https://files.example/dify", INTERNAL_FILES_URL="")
        signer_subpath = _RecordingFileUrlSigner()
        subpath_valid: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned.id,
            "remote_url": f"https://files.example/dify/files/{owned.id}/file-preview?sign=stale",
            "url": f"https://files.example/dify/files/{owned.id}/file-preview?sign=stale",
        }
        subpath_invalid: dict[str, FileUrlPayloadValue] = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "image",
            "transfer_method": FileTransferMethod.REMOTE_URL.value,
            "related_id": owned.id,
            "remote_url": f"https://files.example/other/files/{owned.id}/file-preview?sign=stale",
            "url": f"https://files.example/other/files/{owned.id}/file-preview?sign=stale",
        }
        subpath_refreshed = refresh_file_urls(
            [subpath_valid, subpath_invalid], tenant_id="tenant-1", signer=signer_subpath
        )
        assert isinstance(subpath_refreshed, list)
        assert subpath_refreshed[0] == {**subpath_valid, "url": expected_fresh, "remote_url": expected_fresh}
        assert subpath_refreshed[1] == subpath_invalid
        assert signer_subpath.signed == {owned.id: "upload"}
