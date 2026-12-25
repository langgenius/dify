"""Unit tests for the KnowledgeFS unified object-storage inner API."""

import hashlib
import inspect
import json
from base64 import urlsafe_b64encode
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask, Response
from sqlalchemy.orm import Session

from controllers.inner_api.knowledge_fs.storage import (
    KnowledgeFSObjectApi,
    KnowledgeFSObjectHealthApi,
    KnowledgeFSObjectListApi,
    KnowledgeFSObjectMetadataApi,
    KnowledgeFSObjectStorageHttpError,
    KnowledgeFSQueryImageApi,
    KnowledgeFSRemoteImageApi,
)
from enums.creator import CreatorUserRole
from extensions.ext_application_services import ApplicationServices
from extensions.storage.storage_type import StorageType
from graphon.file import File, FileTransferMethod, FileType
from models.model import UploadFile
from services.knowledge_fs.object_storage import (
    KnowledgeFSObjectList,
    KnowledgeFSObjectMetadata,
    KnowledgeFSObjectStorageChecksumError,
    KnowledgeFSObjectStorageUnavailableError,
)
from services.knowledge_fs.remote_images import KnowledgeFSRemoteImageError, KnowledgeFSResolvedRemoteImage


@pytest.fixture
def object_metadata() -> KnowledgeFSObjectMetadata:
    return KnowledgeFSObjectMetadata(
        checksum_sha256_base64="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        content_type="text/plain",
        key="tenant-1/spaces/space-1/file.txt",
        metadata={"tenantId": "tenant-1"},
        size_bytes=4,
    )


def _metadata_header(metadata: dict[str, str]) -> str:
    return urlsafe_b64encode(json.dumps(metadata).encode()).decode().rstrip("=")


@patch("controllers.inner_api.knowledge_fs.storage.load_remote_image")
def test_remote_image_endpoint_returns_only_sniffed_bounded_image_bytes(
    load_remote_image: MagicMock,
    app: Flask,
) -> None:
    body = b"\x89PNG\r\n\x1a\nremote"
    load_remote_image.return_value = KnowledgeFSResolvedRemoteImage(
        byte_size=len(body),
        mime_type="image/png",
        body=body,
        sha256="a" * 64,
    )
    handler = KnowledgeFSRemoteImageApi()

    with app.test_request_context("/?url=https%3A%2F%2Fcdn.example.test%2Fimage.png"):
        result = inspect.unwrap(handler.get)(handler)

    assert result.get_data() == body
    assert result.content_type == "image/png"
    assert result.headers["X-Knowledge-FS-Remote-Image-Sha256"] == "a" * 64
    load_remote_image.assert_called_once_with("https://cdn.example.test/image.png")


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_BLOCKED", "blocked", retryable=False), 403),
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_HOST_NOT_FOUND", "unresolvable", retryable=False), 404),
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_NOT_FOUND", "missing", retryable=False), 404),
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_TOO_LARGE", "large", retryable=False), 413),
        (
            KnowledgeFSRemoteImageError("REMOTE_IMAGE_CONTENT_UNSUPPORTED", "unsupported", retryable=False),
            415,
        ),
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_RATE_LIMITED", "limited", retryable=True), 429),
        (KnowledgeFSRemoteImageError("REMOTE_IMAGE_UPSTREAM_UNAVAILABLE", "offline", retryable=True), 502),
    ],
)
@patch("controllers.inner_api.knowledge_fs.storage.load_remote_image")
def test_remote_image_endpoint_maps_safe_failure_statuses(
    load_remote_image: MagicMock,
    error: KnowledgeFSRemoteImageError,
    expected_status: int,
    app: Flask,
) -> None:
    load_remote_image.side_effect = error
    handler = KnowledgeFSRemoteImageApi()

    with app.test_request_context("/?url=https%3A%2F%2Fcdn.example.test%2Fimage.png"):
        with pytest.raises(KnowledgeFSObjectStorageHttpError) as exc_info:
            inspect.unwrap(handler.get)(handler)

    assert exc_info.value.code == expected_status


@pytest.mark.parametrize("workflow", [False, True])
def test_query_image_endpoint_reads_actor_and_workflow_files(
    app: Flask,
    application_service_graph: ApplicationServices,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    workflow: bool,
) -> None:
    body = b"\x89PNG\r\n\x1a\nquery"
    upload = UploadFile(
        tenant_id="tenant-1",
        storage_type=StorageType.LOCAL,
        key="image-key",
        name="image.png",
        size=len(body),
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime(2026, 7, 21, 12, 0),
        used=False,
    )
    sqlite_session.add(upload)
    sqlite_session.commit()
    reader = application_service_graph.knowledge_fs.image_reader
    monkeypatch.setattr(
        "controllers.inner_api.knowledge_fs.storage.application_services", lambda: application_service_graph
    )
    monkeypatch.setattr(reader, "_load_stream", lambda key: iter([{"image-key": body}[key]]))
    subject = "dify-account:account-1"
    headers = {}
    if workflow:
        subject = "dify-app:app-1"
        reference = reader.issue(
            app_id="app-1",
            tenant_id="tenant-1",
            file=File(file_type=FileType.IMAGE, transfer_method=FileTransferMethod.LOCAL_FILE, reference=upload.id),
        )
        headers["X-Knowledge-FS-Query-Image-Grant"] = reference.access_grant
    handler = KnowledgeFSQueryImageApi()
    with app.test_request_context(f"/?uploadFileId={upload.id}&tenantId=tenant-1&subjectId={subject}", headers=headers):
        result = inspect.unwrap(handler.get)(handler)
    assert result.get_data() == body
    assert result.content_type == "image/png"
    assert result.headers["X-Query-Image-Sha256"] == hashlib.sha256(body).hexdigest()
    assert result.headers["X-Query-Image-Upload-File-Id"] == upload.id


@patch("controllers.inner_api.knowledge_fs.storage.KnowledgeFSObjectStorageService")
def test_put_decodes_portable_metadata_and_returns_camel_case(
    service_cls: MagicMock,
    app: Flask,
    object_metadata: KnowledgeFSObjectMetadata,
) -> None:
    service_cls.return_value.put_object.return_value = object_metadata
    handler = KnowledgeFSObjectApi()

    with app.test_request_context(
        f"/?key={object_metadata.key}",
        method="PUT",
        data=b"data",
        headers={
            "Content-Type": "application/octet-stream",
            "X-Knowledge-FS-Checksum-Sha256": object_metadata.checksum_sha256_base64,
            "X-Knowledge-FS-Content-Type": "text/plain",
            "X-Knowledge-FS-Metadata": _metadata_header({"tenantId": "tenant-1"}),
        },
    ):
        result = inspect.unwrap(handler.put)(handler)

    assert result == {
        "checksumSha256Base64": object_metadata.checksum_sha256_base64,
        "contentType": "text/plain",
        "key": object_metadata.key,
        "metadata": {"tenantId": "tenant-1"},
        "sizeBytes": 4,
    }
    service_cls.return_value.put_object.assert_called_once_with(
        body=b"data",
        checksum_sha256_base64=object_metadata.checksum_sha256_base64,
        content_type="text/plain",
        key=object_metadata.key,
        metadata={"tenantId": "tenant-1"},
    )


@patch("controllers.inner_api.knowledge_fs.storage.KnowledgeFSObjectStorageService")
def test_get_streams_object_with_portable_headers(
    service_cls: MagicMock,
    app: Flask,
    object_metadata: KnowledgeFSObjectMetadata,
) -> None:
    service_cls.return_value.head_object.return_value = object_metadata
    service_cls.return_value.load_stream.return_value = iter((b"da", b"ta"))
    handler = KnowledgeFSObjectApi()

    with app.test_request_context(f"/?key={object_metadata.key}"):
        result = inspect.unwrap(handler.get)(handler)
        assert isinstance(result, Response)
        assert result.get_data() == b"data"

    assert result.content_length == 4
    assert result.content_type == "text/plain"
    assert result.headers["X-Knowledge-FS-Checksum-Sha256"] == object_metadata.checksum_sha256_base64


@patch("controllers.inner_api.knowledge_fs.storage.KnowledgeFSObjectStorageService")
def test_head_list_delete_and_health_handlers(
    service_cls: MagicMock,
    app: Flask,
    object_metadata: KnowledgeFSObjectMetadata,
) -> None:
    service = service_cls.return_value
    service.head_object.return_value = object_metadata
    service.list_objects.return_value = KnowledgeFSObjectList(
        objects=(object_metadata,),
        next_cursor=object_metadata.key,
    )
    service.health.return_value = True

    with app.test_request_context(f"/?key={object_metadata.key}"):
        metadata_result = inspect.unwrap(KnowledgeFSObjectMetadataApi().get)(KnowledgeFSObjectMetadataApi())
    with app.test_request_context(f"/?prefix=tenant-1/spaces/&cursor={object_metadata.key}&limit=1"):
        list_result = inspect.unwrap(KnowledgeFSObjectListApi().get)(KnowledgeFSObjectListApi())
    with app.test_request_context(f"/?key={object_metadata.key}", method="DELETE"):
        delete_result = inspect.unwrap(KnowledgeFSObjectApi().delete)(KnowledgeFSObjectApi())
    with app.test_request_context():
        health_result = inspect.unwrap(KnowledgeFSObjectHealthApi().get)(KnowledgeFSObjectHealthApi())

    assert metadata_result["key"] == object_metadata.key
    assert list_result == {
        "nextCursor": object_metadata.key,
        "objects": [metadata_result],
    }
    assert delete_result == ("", 204)
    assert health_result == {"ok": True}
    service.delete_object.assert_called_once_with(key=object_metadata.key)
    service.list_objects.assert_called_once_with(
        cursor=object_metadata.key,
        limit=1,
        prefix="tenant-1/spaces/",
    )


@patch("controllers.inner_api.knowledge_fs.storage.KnowledgeFSObjectStorageService")
def test_missing_object_returns_404(service_cls: MagicMock, app: Flask) -> None:
    service_cls.return_value.head_object.return_value = None
    handler = KnowledgeFSObjectMetadataApi()

    with app.test_request_context("/?key=tenant-1/missing"):
        with pytest.raises(KnowledgeFSObjectStorageHttpError) as exc_info:
            inspect.unwrap(handler.get)(handler)

    assert exc_info.value.code == 404


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (KnowledgeFSObjectStorageChecksumError("mismatch"), 422),
        (KnowledgeFSObjectStorageUnavailableError("unavailable"), 503),
    ],
)
@patch("controllers.inner_api.knowledge_fs.storage.KnowledgeFSObjectStorageService")
def test_storage_errors_are_mapped_to_safe_http_statuses(
    service_cls: MagicMock,
    error: Exception,
    expected_status: int,
    app: Flask,
) -> None:
    service_cls.return_value.put_object.side_effect = error
    handler = KnowledgeFSObjectApi()

    with app.test_request_context(
        "/?key=tenant-1/file.txt",
        method="PUT",
        data=b"data",
        headers={"X-Knowledge-FS-Metadata": _metadata_header({})},
    ):
        with pytest.raises(KnowledgeFSObjectStorageHttpError) as exc_info:
            inspect.unwrap(handler.put)(handler)

    assert exc_info.value.code == expected_status
