"""Tests for the file endpoints reached with an AppDeploy file grant."""

import time
from collections.abc import Callable, Iterator
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from typing import IO, cast, overload
from unittest.mock import MagicMock, patch
from uuid import UUID

import jwt
import pytest
from flask import Flask
from pydantic import TypeAdapter
from sqlalchemy import null, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    TooManyFilesError,
)
from controllers.files.appdeploy_files import (
    GrantedFileContentApi,
    GrantedFileResolveApi,
    GrantedFileUploadApi,
    GrantedRemoteFileUploadApi,
    InvalidFileRequestError,
    ProducedFileApi,
)
from controllers.files.wraps import FileGrantInvalidError, GrantedFileNotFoundError
from enums.creator import CreatorUserRole
from extensions.ext_application_services import _build_file_grant_service
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.enums import EndUserType
from models.model import EndUser, UploadFile
from models.tools import ToolFile
from repositories.file.file_grant_repository import FileGrantRepository
from services.entities.file_grant_entities import FileGrantContext, FileGrantScope, FileKind, RemoteFile
from services.errors.file import FileTooLargeError as FileTooLargeServiceError
from services.file_adapters import build_file_service
from services.file_grant_gateways import FILE_CONTENT_AUDIENCE, FileGrantFileGateway
from services.file_grant_service import MAX_FILE_GRANT_REFS, FileGrantService
from tests.helpers.unit.file_grant_test_utils import issue_file_grant

CONTROLLER_MODULE = "controllers.files.appdeploy_files"

SECRET_KEY = "file-grant-test-secret-long-enough-for-hs256"
TENANT_ID = "11111111-1111-4111-8111-111111111111"
OTHER_TENANT_ID = "1a1a1a1a-1111-4111-8111-111111111111"
APP_ID = "22222222-2222-4222-8222-222222222222"
FILE_ID = UUID("66666666-6666-4666-8666-666666666666")
UPLOAD_FILE_ID = "77777777-7777-4777-8777-777777777777"
UPLOADED_AT = datetime(2026, 8, 20, 12, 0)

# What ``POST /v1/files/upload`` answers with. The grant channel is a drop-in
# for it, so the whole key set travels together and a key dify leaves null must
# still be present and null here.
DIFY_UPLOAD_RESPONSE_KEYS = frozenset(
    {
        "id",
        "reference",
        "name",
        "size",
        "extension",
        "mime_type",
        "created_by",
        "created_at",
        "preview_url",
        "source_url",
        "original_url",
        "user_id",
        "tenant_id",
        "conversation_id",
        "file_key",
    }
)

# The subset dify's own web upload client reads, from
# ``web/app/components/base/file-uploader/utils.ts``.
WEB_CLIENT_KEYS = frozenset(
    {
        "id",
        "name",
        "size",
        "extension",
        "mime_type",
        "created_by",
        "created_at",
        "preview_url",
        "source_url",
    }
)


@pytest.fixture(autouse=True)
def granted_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        SECRET_KEY=SECRET_KEY,
        FILES_URL="https://files.example.com",
        INTERNAL_FILES_URL="http://dify-api.dify.svc:5001",
        FILES_ACCESS_TIMEOUT=300,
        inner_upload_file_extension_blacklist="exe",
    )


@pytest.fixture
def sqlite_db(sqlite_engine: Engine) -> Iterator[FileGrantService]:
    factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
    service = _build_file_grant_service(
        files=build_file_service(session_factory=factory),
        repository=FileGrantRepository(session_factory=factory),
    )
    services = SimpleNamespace(file_grants=service)
    with (
        patch(f"{CONTROLLER_MODULE}.application_services", return_value=services),
        patch("controllers.files.wraps.application_services", return_value=services),
    ):
        yield service


@pytest.fixture
def file_gateway(sqlite_db: FileGrantService) -> FileGrantFileGateway:
    return cast(FileGrantFileGateway, sqlite_db._files)


@pytest.fixture
def end_user(sqlite_session: Session) -> EndUser:
    record = EndUser(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        type=EndUserType.APP_DEPLOY,
        _is_anonymous=True,
        session_id="seeded",
        external_user_id="adp1.seeded",
    )
    sqlite_session.add(record)
    sqlite_session.commit()
    return record


def _bearer(*scopes: FileGrantScope, end_user_id: str, tenant_id: str = TENANT_ID) -> dict[str, str]:
    token, _ = issue_file_grant(
        end_user_id=end_user_id,
        tenant_id=tenant_id,
        app_id=APP_ID,
        scopes=scopes,
        ttl_seconds=600,
    )
    return {"Authorization": f"Bearer {token}"}


type _UploadResource = GrantedFileUploadApi | GrantedRemoteFileUploadApi | ProducedFileApi
type _UploadResult = tuple[dict[str, object], int]
type _ResolveResult = dict[str, list[dict[str, object]]]


@overload
def _post_with_file_grant(resource: _UploadResource) -> _UploadResult: ...


@overload
def _post_with_file_grant(resource: GrantedFileResolveApi) -> _ResolveResult: ...


def _post_with_file_grant(resource: _UploadResource | GrantedFileResolveApi) -> _UploadResult | _ResolveResult:
    """Call the grant decorator and validate its raw response.

    Preconditions: The resource owns a callable grant-decorated POST method.
    Postconditions: Return its validated upload tuple or resolution dictionary.
    Invalid response shapes raise a validation error. Grant admission is preserved.
    """
    post: Callable[..., object] = resource.post
    result = post()
    return TypeAdapter(_UploadResult | _ResolveResult).validate_python(result, strict=True)


def _content_token(*, file_id: str, kind: FileKind, expires_in: int = 300) -> str:
    return jwt.encode(
        {
            "aud": FILE_CONTENT_AUDIENCE,
            "kind": str(kind),
            "file_id": file_id,
            "nonce": "0011223344556677",
            "exp": int(time.time()) + expires_in,
        },
        SECRET_KEY,
        algorithm="HS256",
    )


def _stub_upload_file(**overrides: object) -> SimpleNamespace:
    """Stand in for the ``upload_files`` row ``FileService`` hands back."""

    return SimpleNamespace(
        **{
            "id": UPLOAD_FILE_ID,
            "name": "report.pdf",
            "size": 2048,
            "extension": "pdf",
            "mime_type": "application/pdf",
            "tenant_id": TENANT_ID,
            "created_by": "99999999-9999-4999-8999-999999999999",
            "created_at": UPLOADED_AT,
            "source_url": "",
            **overrides,
        }
    )


def _persist_upload_file(session: Session, *, owner_id: str, tenant_id: str = TENANT_ID) -> UploadFile:
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.OPENDAL,
        key="upload_files/report.pdf",
        name="report.pdf",
        size=2048,
        extension="pdf",
        mime_type="application/pdf",
        created_by=owner_id,
        created_by_role=CreatorUserRole.END_USER,
        created_at=naive_utc_now(),
        used=False,
    )
    session.add(upload_file)
    session.commit()
    return upload_file


def _persist_tool_file(session: Session, *, owner_id: str, mimetype: str = "image/png") -> ToolFile:
    tool_file = ToolFile(
        user_id=owner_id,
        tenant_id=TENANT_ID,
        conversation_id=None,
        file_key="tools/chart.png",
        mimetype=mimetype,
        name="chart.png",
        size=64,
    )
    session.add(tool_file)
    session.commit()
    return tool_file


def test_upload_stores_the_file_for_the_grant_end_user(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    with (
        patch.object(file_gateway, "store_upload", wraps=file_gateway.store_upload) as store_upload,
        patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()),
    ):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
            content_type="multipart/form-data",
        ):
            body, status = _post_with_file_grant(GrantedFileUploadApi())

    assert status == 201
    assert body["id"] == UPLOAD_FILE_ID
    assert body["extension"] == "pdf"
    assert store_upload.call_args.kwargs["context"].end_user_id == end_user.id


def test_upload_answers_in_dify_s_own_upload_shape(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    """A client moving off ``POST /v1/files/upload`` must not meet a second shape."""

    with patch.object(
        file_gateway._file_service,
        "upload_file",
        return_value=_stub_upload_file(created_by=end_user.id),
    ):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
            content_type="multipart/form-data",
        ):
            body, _ = _post_with_file_grant(GrantedFileUploadApi())

    source_url = body.pop("source_url")
    assert body == {
        "id": UPLOAD_FILE_ID,
        "reference": None,
        "name": "report.pdf",
        "size": 2048,
        "extension": "pdf",
        "mime_type": "application/pdf",
        "created_by": end_user.id,
        "created_at": int(UPLOADED_AT.timestamp()),
        "preview_url": None,
        "original_url": None,
        "user_id": None,
        "tenant_id": TENANT_ID,
        "conversation_id": None,
        "file_key": None,
    }
    assert isinstance(source_url, str)
    assert source_url.startswith(f"https://files.example.com/files/appdeploy/{UPLOAD_FILE_ID}/content?token=")


def test_upload_carries_every_key_dify_s_web_client_reads(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    with patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
            content_type="multipart/form-data",
        ):
            body, _ = _post_with_file_grant(GrantedFileUploadApi())

    assert set(body) >= WEB_CLIENT_KEYS


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_grant_from_another_tenant(app: Flask, end_user: EndUser) -> None:
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id, tenant_id=OTHER_TENANT_ID),
        data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(GrantedFileNotFoundError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_applies_the_shared_per_extension_size_limit(
    app: Flask, end_user: EndUser, config_overrides: Callable[..., None]
) -> None:
    config_overrides(UPLOAD_FILE_SIZE_LIMIT=1)

    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
        data={"file": (BytesIO(b"0" * (1024 * 1024 + 1)), "big.bin")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(FileTooLargeError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_blacklisted_extension(app: Flask, end_user: EndUser) -> None:
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
        data={"file": (BytesIO(b"MZ"), "payload.exe")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(BlockedFileExtensionError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_request_carrying_no_file(app: Flask, end_user: EndUser) -> None:
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
        data={"note": "no file here"},
        content_type="multipart/form-data",
    ):
        with pytest.raises(NoFileUploadedError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_batch_of_files(app: Flask, end_user: EndUser) -> None:
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
        data={
            "file": (BytesIO(b"first"), "first.pdf"),
            "second": (BytesIO(b"second"), "second.pdf"),
        },
        content_type="multipart/form-data",
    ):
        with pytest.raises(TooManyFilesError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_file_without_a_name(app: Flask, end_user: EndUser) -> None:
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
        data={"file": (BytesIO(b"nameless"), "")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(FilenameNotExistsError):
            _post_with_file_grant(GrantedFileUploadApi())


def test_remote_upload_fetches_through_the_ssrf_safe_fetcher(
    app: Flask, end_user: EndUser, sqlite_db: FileGrantService, file_gateway: FileGrantFileGateway
) -> None:
    url = "https://example.com/docs/report.pdf"

    with (
        patch.object(
            sqlite_db._remote_files,
            "fetch",
            return_value=RemoteFile(filename="report.pdf", mimetype="application/pdf", content=b"pdf-bytes"),
        ) as fetch,
        patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()) as upload_file,
    ):
        with app.test_request_context(
            "/files/appdeploy/remote-upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            json={"url": url},
        ):
            with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
                files_ns.payload = {"url": url}
                body, status = _post_with_file_grant(GrantedRemoteFileUploadApi())

    assert status == 201
    assert body["id"] == UPLOAD_FILE_ID
    fetch.assert_called_once_with(url)
    kwargs = upload_file.call_args.kwargs
    assert kwargs["source_url"] == url
    assert kwargs["content"] == b"pdf-bytes"
    assert kwargs["actor"].id == end_user.id
    assert kwargs["actor"].creator_role == CreatorUserRole.END_USER


def test_remote_upload_answers_in_the_upload_shape_plus_dify_s_url_key(
    app: Flask, end_user: EndUser, sqlite_db: FileGrantService, file_gateway: FileGrantFileGateway
) -> None:
    """Dify's own remote upload answers under ``url``, so this one answers under both."""

    url = "https://example.com/docs/report.pdf"
    with (
        patch.object(
            sqlite_db._remote_files,
            "fetch",
            return_value=RemoteFile(filename="report.pdf", mimetype="application/pdf", content=b"pdf-bytes"),
        ),
        patch.object(
            file_gateway._file_service,
            "upload_file",
            return_value=_stub_upload_file(source_url=url),
        ),
    ):
        with app.test_request_context(
            "/files/appdeploy/remote-upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            json={"url": url},
        ):
            with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
                files_ns.payload = {"url": url}
                body, _ = _post_with_file_grant(GrantedRemoteFileUploadApi())

    assert set(body) == DIFY_UPLOAD_RESPONSE_KEYS | {"url"}
    # The row records where the bytes came from; the response hands back the
    # signed URL that fetches them, exactly as dify's own remote upload does.
    assert isinstance(body["source_url"], str)
    assert body["source_url"].startswith(f"https://files.example.com/files/appdeploy/{UPLOAD_FILE_ID}/content?token=")
    # One URL under both names, not two signings of the same file.
    assert body["url"] == body["source_url"]


def test_remote_upload_honours_the_size_precheck(app: Flask, end_user: EndUser, sqlite_db: FileGrantService) -> None:
    url = "https://example.com/docs/huge.pdf"
    with patch.object(
        sqlite_db._remote_files,
        "fetch",
        side_effect=FileTooLargeServiceError("too large"),
    ):
        with app.test_request_context(
            "/files/appdeploy/remote-upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD, end_user_id=end_user.id),
            json={"url": url},
        ):
            with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
                files_ns.payload = {"url": url}
                with pytest.raises(FileTooLargeError):
                    _post_with_file_grant(GrantedRemoteFileUploadApi())


def test_produced_stores_a_tool_file_and_returns_both_urls(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    tool_file = SimpleNamespace(
        id="88888888-8888-4888-8888-888888888888",
        name="chart.png",
        size=64,
        mimetype="image/png",
    )

    with patch.object(file_gateway._tool_files, "create_file_by_raw", return_value=tool_file) as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE, end_user_id=end_user.id),
            data={"file": (BytesIO(b"0" * 16), "chart.png")},
            content_type="multipart/form-data",
        ):
            body, status = _post_with_file_grant(ProducedFileApi())

    assert status == 201
    kwargs = create_file.call_args.kwargs
    assert kwargs["user_id"] == end_user.id
    assert kwargs["tenant_id"] == TENANT_ID
    assert kwargs["conversation_id"] is None
    assert isinstance(body["url"], str)
    assert isinstance(body["internal_url"], str)
    assert body["url"].startswith(f"https://files.example.com/files/appdeploy/{tool_file.id}/content?token=")
    assert body["internal_url"].startswith(
        f"http://dify-api.dify.svc:5001/files/appdeploy/{tool_file.id}/content?token="
    )


def test_produced_detects_octet_stream_without_consuming_content(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    content = b"binary-content" * 100
    with (
        patch(f"{CONTROLLER_MODULE}.WebhookRequestParser._detect_binary_mimetype", return_value="image/png") as detect,
        patch.object(
            file_gateway._tool_files,
            "create_file_by_raw",
            return_value=SimpleNamespace(
                id="88888888-8888-4888-8888-888888888888", name="image.png", size=len(content), mimetype="image/png"
            ),
        ) as create_file,
    ):
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE, end_user_id=end_user.id),
            data={"file": (BytesIO(content), "image", "application/octet-stream")},
            content_type="multipart/form-data",
        ):
            _, status = _post_with_file_grant(ProducedFileApi())
    assert status == 201
    detect.assert_called_once_with(content[:1024])
    assert create_file.call_args.kwargs["file_binary"] == content
    assert create_file.call_args.kwargs["mimetype"] == "image/png"


@pytest.mark.usefixtures("sqlite_db")
@pytest.mark.parametrize(
    ("content", "mime_type", "extension"),
    [
        ("原文保持不变\r\nhello\tworld\n".encode() * 100, "text/plain", ".txt"),
        (b"%PDF-1.7\n" + b"1 0 obj\n<< /Type /Catalog >>\nendobj\n" * 100 + b"%%EOF\n", "application/pdf", ".pdf"),
    ],
    ids=["text-original-bytes", "pdf-complete-content"],
)
def test_produced_accepts_unnamed_octet_stream_and_generates_filename(
    app: Flask,
    end_user: EndUser,
    sqlite_session: Session,
    content: bytes,
    mime_type: str,
    extension: str,
) -> None:
    """Native unnamed multipart parts retain all bytes through real MIME/name handling."""
    with patch("core.tools.tool_file_manager.storage") as storage:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE, end_user_id=end_user.id),
            data={"file": (BytesIO(content), "", "application/octet-stream")},
            content_type="multipart/form-data",
        ):
            body, status = _post_with_file_grant(ProducedFileApi())

    assert status == 201
    assert body["mime_type"] == mime_type
    assert isinstance(body["name"], str)
    assert body["name"].endswith(extension)
    assert len(body["name"].removesuffix(extension)) == 32
    assert body["size"] == len(content)
    stored = sqlite_session.get(ToolFile, body["id"])
    assert stored is not None
    assert stored.name == body["name"]
    assert stored.user_id == end_user.id
    assert stored.file_key.endswith(extension)
    storage.save.assert_called_once_with(stored.file_key, content)


def test_produced_rejects_a_grant_whose_subject_was_deleted(app: Flask, file_gateway: FileGrantFileGateway) -> None:
    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(
                FileGrantScope.PRODUCE,
                end_user_id="99999999-9999-4999-8999-999999999999",
            ),
            data={"file": (BytesIO(b"content"), "chart.png")},
            content_type="multipart/form-data",
        ):
            with pytest.raises(GrantedFileNotFoundError):
                _post_with_file_grant(ProducedFileApi())

    create_file.assert_not_called()


@pytest.fixture
def one_megabyte_image_limit(config_overrides: Callable[..., None]) -> int:
    """Hold images to one mebibyte while every other kind stays far above it."""

    config_overrides(
        UPLOAD_FILE_SIZE_LIMIT=64,
        UPLOAD_IMAGE_FILE_SIZE_LIMIT=1,
        UPLOAD_VIDEO_FILE_SIZE_LIMIT=64,
        UPLOAD_AUDIO_FILE_SIZE_LIMIT=64,
    )
    return 1024 * 1024


def test_produced_accepts_a_file_of_exactly_the_per_extension_limit(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway, one_megabyte_image_limit: int
) -> None:
    with patch.object(
        file_gateway._tool_files,
        "create_file_by_raw",
        return_value=SimpleNamespace(
            id="88888888-8888-4888-8888-888888888888",
            name="chart.png",
            size=one_megabyte_image_limit,
            mimetype="image/png",
        ),
    ) as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE, end_user_id=end_user.id),
            data={"file": (BytesIO(b"0" * one_megabyte_image_limit), "chart.png")},
            content_type="multipart/form-data",
        ):
            _, status = _post_with_file_grant(ProducedFileApi())

    assert status == 201
    assert len(create_file.call_args.kwargs["file_binary"]) == one_megabyte_image_limit


def test_produced_rejects_a_file_one_byte_over_the_per_extension_limit(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway, one_megabyte_image_limit: int
) -> None:
    """``create_file_by_raw`` has no limit of its own, so nothing else would stop this."""

    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE, end_user_id=end_user.id),
            data={"file": (BytesIO(b"0" * (one_megabyte_image_limit + 1)), "chart.png")},
            content_type="multipart/form-data",
        ):
            with pytest.raises(FileTooLargeError) as raised:
                _post_with_file_grant(ProducedFileApi())

    assert raised.value.code == 413
    create_file.assert_not_called()


class _CountingStream:
    """A body that reports how much of itself a reader actually pulled."""

    def __init__(self, size: int) -> None:
        self._remaining = size
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        served = self._remaining if size < 0 else min(size, self._remaining)
        self._remaining -= served
        self.bytes_read += served
        return b"0" * served


def test_produced_stops_reading_an_oversized_body_at_the_per_extension_limit(
    end_user: EndUser,
    sqlite_db: FileGrantService,
    file_gateway: FileGrantFileGateway,
    one_megabyte_image_limit: int,
) -> None:
    """The caller is a worker running plugin code with no proxy body limit in front of it."""

    stream = _CountingStream(one_megabyte_image_limit * 64)

    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with pytest.raises(FileTooLargeServiceError):
            sqlite_db.store_produced(
                context=FileGrantContext(TENANT_ID, APP_ID, end_user.id),
                filename="chart.png",
                stream=cast(IO[bytes], stream),
                mimetype="image/png",
            )

    assert stream.bytes_read == one_megabyte_image_limit + 1
    create_file.assert_not_called()


@pytest.mark.usefixtures("sqlite_db")
def test_resolve_signs_urls_per_item_and_hides_foreign_files(
    app: Flask, end_user: EndUser, sqlite_session: Session
) -> None:
    owned = _persist_upload_file(sqlite_session, owner_id=end_user.id)
    foreign = _persist_upload_file(sqlite_session, owner_id="00000000-0000-4000-8000-000000000000")
    payload = {
        "files": [
            {"id": owned.id, "kind": "upload"},
            {"id": foreign.id, "kind": "upload"},
        ]
    }

    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE, end_user_id=end_user.id),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            body = _post_with_file_grant(GrantedFileResolveApi())

    resolved, hidden = body["files"]
    assert resolved["ok"] is True
    assert resolved["kind"] == "upload"
    assert resolved["extension"] == "pdf"
    assert isinstance(resolved["url"], str)
    assert isinstance(resolved["internal_url"], str)
    assert resolved["url"].startswith(f"https://files.example.com/files/appdeploy/{owned.id}/content?token=")
    assert resolved["internal_url"].startswith(
        f"http://dify-api.dify.svc:5001/files/appdeploy/{owned.id}/content?token="
    )
    assert hidden == {
        "id": foreign.id,
        "ok": False,
        "kind": None,
        "name": None,
        "size": None,
        "extension": None,
        "mime_type": None,
        "url": None,
        "internal_url": None,
        "error": "not_found",
    }


@pytest.mark.usefixtures("sqlite_db")
def test_resolve_answers_a_mixed_batch_item_by_item(app: Flask, end_user: EndUser, sqlite_session: Session) -> None:
    owned_upload = _persist_upload_file(sqlite_session, owner_id=end_user.id)
    owned_tool = _persist_tool_file(sqlite_session, owner_id=end_user.id)
    missing_id = "44444444-4444-4444-8444-444444444444"
    payload = {
        "files": [
            {"id": owned_upload.id, "kind": "upload"},
            {"id": missing_id, "kind": "upload"},
            # A real file, but looked up in the wrong table.
            {"id": owned_upload.id, "kind": "tool"},
            {"id": owned_tool.id, "kind": "tool"},
        ]
    }

    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE, end_user_id=end_user.id),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            body = _post_with_file_grant(GrantedFileResolveApi())

    assert [(file["id"], file["ok"], file["kind"], file["error"]) for file in body["files"]] == [
        (owned_upload.id, True, "upload", None),
        (missing_id, False, None, "not_found"),
        (owned_upload.id, False, None, "not_found"),
        (owned_tool.id, True, "tool", None),
    ]


@pytest.mark.usefixtures("sqlite_db")
def test_resolve_returns_an_empty_batch_unchanged(app: Flask, end_user: EndUser) -> None:
    payload: dict[str, object] = {"files": []}

    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE, end_user_id=end_user.id),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            assert _post_with_file_grant(GrantedFileResolveApi()) == {"files": []}


def test_resolve_rejects_an_unbounded_batch(app: Flask, end_user: EndUser, sqlite_db: FileGrantService) -> None:
    del sqlite_db
    payload = {
        "files": [
            {"id": f"00000000-0000-4000-8000-{index:012d}", "kind": "upload"}
            for index in range(MAX_FILE_GRANT_REFS + 1)
        ]
    }
    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE, end_user_id=end_user.id),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            with pytest.raises(InvalidFileRequestError):
                _post_with_file_grant(GrantedFileResolveApi())


@pytest.fixture
def stored_bytes(file_gateway: FileGrantFileGateway) -> Iterator[MagicMock]:
    with patch.object(file_gateway._storage, "load", return_value=iter([b"file-bytes"])) as load:
        yield load


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
@pytest.mark.parametrize(
    ("mime_type", "expected_content_type", "expects_attachment"),
    [
        ("image/png", "image/png", False),
        ("image/jpeg", "image/jpeg", False),
        ("image/gif", "image/gif", False),
        ("image/webp", "image/webp", False),
        # Case and parameters are normalized before the whitelist is consulted.
        ("IMAGE/PNG; charset=binary", "image/png", False),
        ("application/pdf", "application/octet-stream", True),
        ("image/svg+xml", "application/octet-stream", True),
        ("text/html", "application/octet-stream", True),
        ("application/xhtml+xml", "application/octet-stream", True),
        ("text/javascript", "application/octet-stream", True),
        ("audio/mpeg", "application/octet-stream", True),
        ("video/mp4", "application/octet-stream", True),
    ],
)
def test_content_disposition_follows_the_inline_whitelist(
    app: Flask,
    sqlite_session: Session,
    mime_type: str,
    expected_content_type: str,
    expects_attachment: bool,
) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone", mimetype=mime_type)
    token = _content_token(file_id=tool_file.id, kind=FileKind.TOOL)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        response = GrantedFileContentApi().get(UUID(tool_file.id))

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith(expected_content_type)
    assert ("Content-Disposition" in response.headers) is expects_attachment
    if expects_attachment:
        assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''chart.png"
    # Range is never honoured here, so the hint must not be advertised either.
    assert "Accept-Ranges" not in response.headers
    assert response.headers["Content-Length"] == "64"


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_downloads_a_file_with_no_recorded_mime_type(app: Flask, sqlite_session: Session) -> None:
    upload_file = _persist_upload_file(sqlite_session, owner_id="anyone")
    sqlite_session.execute(update(UploadFile).where(UploadFile.id == upload_file.id).values(mime_type=null()))
    sqlite_session.commit()
    token = _content_token(file_id=upload_file.id, kind=FileKind.UPLOAD)

    with app.test_request_context(f"/files/appdeploy/{upload_file.id}/content", query_string={"token": token}):
        response = GrantedFileContentApi().get(UUID(upload_file.id))

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith("application/octet-stream")
    assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''report.pdf"


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_rejects_an_expired_token(app: Flask, sqlite_session: Session) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone")
    token = _content_token(file_id=tool_file.id, kind=FileKind.TOOL, expires_in=-1)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        with pytest.raises(FileGrantInvalidError):
            GrantedFileContentApi().get(UUID(tool_file.id))


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_rejects_a_token_minted_for_another_file(app: Flask, sqlite_session: Session) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone")
    token = _content_token(file_id=str(FILE_ID), kind=FileKind.TOOL)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        with pytest.raises(GrantedFileNotFoundError):
            GrantedFileContentApi().get(UUID(tool_file.id))


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_rejects_a_token_naming_the_wrong_table(app: Flask, sqlite_session: Session) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone")
    token = _content_token(file_id=tool_file.id, kind=FileKind.UPLOAD)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        with pytest.raises(GrantedFileNotFoundError):
            GrantedFileContentApi().get(UUID(tool_file.id))


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_rejects_a_file_grant_replayed_as_a_content_token(app: Flask, sqlite_session: Session) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone")
    grant, _ = issue_file_grant(
        end_user_id="anyone",
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        scopes=[FileGrantScope.RESOLVE],
        ttl_seconds=600,
    )

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": grant}):
        with pytest.raises(FileGrantInvalidError):
            GrantedFileContentApi().get(UUID(tool_file.id))
