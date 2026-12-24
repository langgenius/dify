"""Tests for the file endpoints reached with an AppDeploy file grant."""

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from typing import IO, cast, overload
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit
from uuid import UUID

import jwt
import pytest
from flask import Flask, Response
from pydantic import TypeAdapter
from sqlalchemy import null, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    TooManyFilesError,
)
from controllers.files import bp as files_blueprint
from controllers.files.appdeploy_files import (
    GrantedFileContentApi,
    GrantedFilePreviewApi,
    GrantedFileResolveApi,
    GrantedFileUploadApi,
    GrantedRemoteFileUploadApi,
    InvalidFileRequestError,
    InvalidParamError,
    ProducedFileApi,
)
from controllers.files.wraps import FileGrantInvalidError, GrantedFileNotFoundError
from enums.creator import CreatorUserRole
from extensions.ext_application_services import _build_file_grant_service
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.enums import EndUserType
from models.model import App, AppMode, EndUser, UploadFile
from models.tools import ToolFile
from repositories.file.file_grant_repository import FileGrantRepository
from services.entities.file_grant_entities import FileGrantClaims, FileGrantScope, FileKind, RemoteFile
from services.errors.file import FileTooLargeError as FileTooLargeServiceError
from services.file_adapters import build_file_service
from services.file_grant_gateways import FILE_CONTENT_AUDIENCE, FileGrantFileGateway
from services.file_grant_service import (
    RUN_CREATOR_SERVICE_API_USER,
    FileGrantService,
)
from tests.helpers.unit.file_grant_test_utils import issue_file_grant, issue_gateway_upload_grant

CONTROLLER_MODULE = "controllers.files.appdeploy_files"

SECRET_KEY = "file-grant-test-secret-long-enough-for-hs256"
TENANT_ID = "11111111-1111-4111-8111-111111111111"
OTHER_TENANT_ID = "1a1a1a1a-1111-4111-8111-111111111111"
APP_ID = "22222222-2222-4222-8222-222222222222"
ENVIRONMENT_ID = "33333333-3333-4333-8333-333333333333"
FILE_ID = UUID("66666666-6666-4666-8666-666666666666")
UPLOAD_FILE_ID = "77777777-7777-4777-8777-777777777777"
UPLOADED_AT = datetime(2026, 8, 20, 12, 0)
SUBJECT = FileGrantService.encode_run_subject(
    environment_id=ENVIRONMENT_ID,
    kind="webapp_end_user",
    subject_id="55555555-5555-4555-8555-555555555555",
)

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
def seeded_app(sqlite_session: Session) -> App:
    app_model = App(
        id=APP_ID,
        tenant_id=TENANT_ID,
        name="deployed app",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
    )
    sqlite_session.add(app_model)
    sqlite_session.commit()
    return app_model


@pytest.fixture
def end_user(sqlite_session: Session, seeded_app: App) -> EndUser:
    del seeded_app
    record = EndUser(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        type=EndUserType.APP_DEPLOY,
        _is_anonymous=True,
        session_id=FileGrantService.session_id_for_subject(SUBJECT),
        external_user_id=SUBJECT,
    )
    sqlite_session.add(record)
    sqlite_session.commit()
    return record


def _bearer(
    *scopes: FileGrantScope,
    subject: str = SUBJECT,
    tenant_id: str = TENANT_ID,
    is_anonymous: bool = True,
) -> dict[str, str]:
    token, _ = issue_file_grant(
        subject=subject,
        tenant_id=tenant_id,
        app_id=APP_ID,
        scopes=scopes,
        ttl_seconds=600,
        is_anonymous=is_anonymous,
    )
    return {"Authorization": f"Bearer {token}"}


def _gateway_bearer(
    *,
    tenant_id: str = TENANT_ID,
    app_id: str = APP_ID,
    environment_id: str = ENVIRONMENT_ID,
    ttl_seconds: int = 60,
) -> dict[str, str]:
    token, _ = issue_gateway_upload_grant(
        tenant_id=tenant_id,
        app_id=app_id,
        environment_id=environment_id,
        ttl_seconds=ttl_seconds,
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
    post: Callable[..., object] = resource.post
    result = post()
    return TypeAdapter(_UploadResult | _ResolveResult).validate_python(result, strict=True)


def _get_with_file_grant(resource: GrantedFilePreviewApi, file_id: str | UUID) -> Response:
    get: Callable[..., Response] = resource.get
    return get(file_id)


def _content_token(*, file_id: str, kind: FileKind, owner_id: str, expires_in: int = 300) -> str:
    return jwt.encode(
        {
            "aud": FILE_CONTENT_AUDIENCE,
            "kind": str(kind),
            "file_id": file_id,
            "tenant_id": TENANT_ID,
            "app_id": APP_ID,
            "end_user_id": owner_id,
            "nonce": "0011223344556677",
            "exp": int(time.time()) + expires_in,
        },
        SECRET_KEY,
        algorithm="HS256",
    )


@dataclass(frozen=True, slots=True)
class _ProducedToolFile:
    id: str
    name: str
    size: int
    mimetype: str


def _stub_upload_file(**overrides: object) -> SimpleNamespace:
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


def _persist_upload_file(
    session: Session,
    *,
    owner_id: str,
    tenant_id: str = TENANT_ID,
    name: str = "report.pdf",
    extension: str = "pdf",
    mime_type: str = "application/pdf",
) -> UploadFile:
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.OPENDAL,
        key="upload_files/report.pdf",
        name=name,
        size=2048,
        extension=extension,
        mime_type=mime_type,
        created_by=owner_id,
        created_by_role=CreatorUserRole.END_USER,
        created_at=naive_utc_now(),
        used=False,
    )
    session.add(upload_file)
    session.commit()
    return upload_file


def _persist_tool_file(
    session: Session,
    *,
    owner_id: str,
    mimetype: str = "image/png",
    name: str = "chart.png",
) -> ToolFile:
    tool_file = ToolFile(
        user_id=owner_id,
        tenant_id=TENANT_ID,
        conversation_id=None,
        file_key="tools/chart.png",
        mimetype=mimetype,
        name=name,
        size=64,
    )
    session.add(tool_file)
    session.commit()
    return tool_file


@pytest.mark.usefixtures("sqlite_db", "seeded_app")
def test_owner_requires_no_body_and_reuses_only_the_signed_subject(sqlite_session: Session) -> None:
    app = Flask(__name__)
    app.register_blueprint(files_blueprint)
    client = app.test_client()
    headers = _bearer(FileGrantScope.PRODUCE)

    first = client.post("/files/appdeploy/owner", headers=headers)
    assert first.status_code == 200
    second = client.post(
        "/files/appdeploy/owner",
        headers=headers,
        json={"subject": "ignored", "tenant_id": OTHER_TENANT_ID, "app_id": "ignored", "is_anonymous": False},
    )
    assert second.status_code == 200

    owner = sqlite_session.scalars(select(EndUser)).one()
    assert first.get_json() == second.get_json() == {"end_user_id": owner.id}
    assert UUID(owner.id).version == 4
    assert (owner.tenant_id, owner.app_id, owner.type) == (TENANT_ID, APP_ID, EndUserType.APP_DEPLOY)
    assert owner._is_anonymous is True
    assert owner.session_id == FileGrantService.session_id_for_subject(SUBJECT)
    assert owner.external_user_id == SUBJECT
    assert sqlite_session.scalars(select(UploadFile)).all() == []
    assert sqlite_session.scalars(select(ToolFile)).all() == []


@pytest.mark.usefixtures("sqlite_db", "seeded_app")
@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("missing_token", 401),
        ("gateway_token", 401),
        ("resolve_only", 403),
        ("invalid_subject", 401),
        ("wrong_tenant", 404),
    ],
)
def test_owner_rejects_invalid_grants_and_never_creates_an_end_user(
    sqlite_session: Session, case: str, status: int
) -> None:
    headers_by_case: dict[str, dict[str, str]] = {
        "missing_token": {},
        "gateway_token": _gateway_bearer(),
        "resolve_only": _bearer(FileGrantScope.RESOLVE),
        "invalid_subject": _bearer(FileGrantScope.PRODUCE, subject="a\x00b"),
        "wrong_tenant": _bearer(FileGrantScope.PRODUCE, tenant_id=OTHER_TENANT_ID),
    }
    headers = headers_by_case[case]
    app = Flask(__name__)
    app.register_blueprint(files_blueprint)
    response = app.test_client().post("/files/appdeploy/owner", headers=headers)

    assert response.status_code == status
    assert sqlite_session.scalars(select(EndUser)).all() == []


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
            headers=_bearer(FileGrantScope.UPLOAD),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
            content_type="multipart/form-data",
        ):
            body, status = _post_with_file_grant(GrantedFileUploadApi())

    assert status == 201
    assert body["id"] == UPLOAD_FILE_ID
    assert body["extension"] == "pdf"
    assert store_upload.call_args.kwargs["context"].end_user_id == end_user.id


def test_upload_lazily_creates_end_user_and_ignores_form_user_for_standard_grant(
    app: Flask, seeded_app: App, sqlite_session: Session, file_gateway: FileGrantFileGateway
) -> None:
    del seeded_app
    with (
        patch.object(file_gateway, "store_upload", wraps=file_gateway.store_upload) as store_upload,
        patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()),
    ):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf"), "user": "spoofed-user"},
            content_type="multipart/form-data",
        ):
            _, status = _post_with_file_grant(GrantedFileUploadApi())

    assert status == 201
    rows = sqlite_session.scalars(select(EndUser)).all()
    assert len(rows) == 1
    assert rows[0].type == EndUserType.APP_DEPLOY
    assert rows[0].session_id == FileGrantService.session_id_for_subject(SUBJECT)
    assert store_upload.call_args.kwargs["context"].end_user_id == rows[0].id


def test_gateway_upload_reads_form_user_and_lazily_materializes_owner(
    app: Flask, seeded_app: App, sqlite_session: Session, file_gateway: FileGrantFileGateway
) -> None:
    del seeded_app
    raw_user = " 用户/张三:测试 "
    with (
        patch.object(file_gateway, "store_upload", wraps=file_gateway.store_upload) as store_upload,
        patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()),
    ):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_gateway_bearer(),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf"), "user": raw_user},
            content_type="multipart/form-data",
        ):
            _, status = _post_with_file_grant(GrantedFileUploadApi())

    assert status == 201
    expected_subject = FileGrantService.encode_run_subject(
        environment_id=ENVIRONMENT_ID,
        kind=RUN_CREATOR_SERVICE_API_USER,
        subject_id=raw_user,
    )
    rows = sqlite_session.scalars(select(EndUser)).all()
    assert len(rows) == 1
    assert rows[0].type == EndUserType.APP_DEPLOY
    assert rows[0].session_id == FileGrantService.session_id_for_subject(expected_subject)
    assert rows[0].external_user_id == expected_subject
    assert store_upload.call_args.kwargs["context"].end_user_id == rows[0].id


@pytest.mark.usefixtures("sqlite_db", "seeded_app")
@pytest.mark.parametrize("user_value", [None, "", "   ", "ali\x00ce", "a" * 513])
def test_gateway_upload_rejects_missing_or_invalid_user_without_creating_end_user(
    app: Flask, sqlite_session: Session, user_value: str | None
) -> None:
    data: dict[str, object] = {"file": (BytesIO(b"pdf-bytes"), "report.pdf")}
    if user_value is not None:
        data["user"] = user_value

    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_gateway_bearer(),
        data=data,
        content_type="multipart/form-data",
    ):
        with pytest.raises(InvalidParamError):
            _post_with_file_grant(GrantedFileUploadApi())

    assert sqlite_session.scalars(select(EndUser)).all() == []


@pytest.mark.usefixtures("sqlite_db", "seeded_app")
def test_gateway_upload_grant_is_rejected_on_non_upload_endpoints(app: Flask) -> None:
    headers = _gateway_bearer()
    with app.test_request_context("/files/appdeploy/resolve", method="POST", headers=headers, json={"files": []}):
        with pytest.raises(FileGrantInvalidError):
            _post_with_file_grant(GrantedFileResolveApi())

    with app.test_request_context(f"/files/appdeploy/{FILE_ID}/preview", method="GET", headers=headers):
        with pytest.raises(FileGrantInvalidError):
            _get_with_file_grant(GrantedFilePreviewApi(), FILE_ID)


def test_upload_answers_in_dify_s_own_upload_shape(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    with patch.object(
        file_gateway._file_service,
        "upload_file",
        return_value=_stub_upload_file(created_by=end_user.id),
    ):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD),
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
    del end_user
    with patch.object(file_gateway._file_service, "upload_file", return_value=_stub_upload_file()):
        with app.test_request_context(
            "/files/appdeploy/upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD),
            data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
            content_type="multipart/form-data",
        ):
            body, _ = _post_with_file_grant(GrantedFileUploadApi())

    assert set(body) >= WEB_CLIENT_KEYS


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_grant_from_another_tenant(app: Flask, end_user: EndUser) -> None:
    del end_user
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD, tenant_id=OTHER_TENANT_ID),
        data={"file": (BytesIO(b"pdf-bytes"), "report.pdf")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(GrantedFileNotFoundError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_applies_the_shared_per_extension_size_limit(
    app: Flask, end_user: EndUser, config_overrides: Callable[..., None]
) -> None:
    del end_user
    config_overrides(UPLOAD_FILE_SIZE_LIMIT=1)

    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD),
        data={"file": (BytesIO(b"0" * (1024 * 1024 + 1)), "big.bin")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(FileTooLargeError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_blacklisted_extension(app: Flask, end_user: EndUser) -> None:
    del end_user
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD),
        data={"file": (BytesIO(b"MZ"), "payload.exe")},
        content_type="multipart/form-data",
    ):
        with pytest.raises(BlockedFileExtensionError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_request_carrying_no_file(app: Flask, end_user: EndUser) -> None:
    del end_user
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD),
        data={"note": "no file here"},
        content_type="multipart/form-data",
    ):
        with pytest.raises(NoFileUploadedError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
@pytest.mark.parametrize("part_name", ["file", "second"])
def test_upload_rejects_a_batch_of_files(app: Flask, end_user: EndUser, part_name: str) -> None:
    del end_user
    first = (BytesIO(b"first"), "first.pdf")
    second = (BytesIO(b"second"), "second.pdf")
    data = {"file": [first, second]} if part_name == "file" else {"file": first, part_name: second}
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD),
        data=data,
        content_type="multipart/form-data",
    ):
        with pytest.raises(TooManyFilesError):
            _post_with_file_grant(GrantedFileUploadApi())


@pytest.mark.usefixtures("sqlite_db")
def test_upload_rejects_a_file_without_a_name(app: Flask, end_user: EndUser) -> None:
    del end_user
    with app.test_request_context(
        "/files/appdeploy/upload",
        method="POST",
        headers=_bearer(FileGrantScope.UPLOAD),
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
            headers=_bearer(FileGrantScope.UPLOAD),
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
    del end_user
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
            headers=_bearer(FileGrantScope.UPLOAD),
            json={"url": url},
        ):
            with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
                files_ns.payload = {"url": url}
                body, _ = _post_with_file_grant(GrantedRemoteFileUploadApi())

    assert set(body) == DIFY_UPLOAD_RESPONSE_KEYS | {"url"}
    assert isinstance(body["source_url"], str)
    assert body["source_url"].startswith(f"https://files.example.com/files/appdeploy/{UPLOAD_FILE_ID}/content?token=")
    assert body["url"] == body["source_url"]


def test_remote_upload_honours_the_size_precheck(app: Flask, end_user: EndUser, sqlite_db: FileGrantService) -> None:
    del end_user
    url = "https://example.com/docs/huge.pdf"
    with patch.object(
        sqlite_db._remote_files,
        "fetch",
        side_effect=FileTooLargeServiceError("too large"),
    ):
        with app.test_request_context(
            "/files/appdeploy/remote-upload",
            method="POST",
            headers=_bearer(FileGrantScope.UPLOAD),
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
            headers=_bearer(FileGrantScope.PRODUCE),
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
    del end_user
    content = b"binary-content" * 100
    with (
        patch(f"{CONTROLLER_MODULE}.WebhookRequestParser._detect_binary_mimetype", return_value="image/png") as detect,
        patch.object(
            file_gateway._tool_files,
            "create_file_by_raw",
            return_value=_ProducedToolFile(
                id="88888888-8888-4888-8888-888888888888",
                name="image.png",
                size=len(content),
                mimetype="image/png",
            ),
        ) as create_file,
    ):
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE),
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
    with patch("core.tools.tool_file_manager.storage") as storage:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE),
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


def test_produced_rejects_a_grant_for_an_unknown_app(app: Flask, file_gateway: FileGrantFileGateway) -> None:
    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE),
            data={"file": (BytesIO(b"content"), "chart.png")},
            content_type="multipart/form-data",
        ):
            with pytest.raises(GrantedFileNotFoundError):
                _post_with_file_grant(ProducedFileApi())

    create_file.assert_not_called()


def test_produced_rejects_blocked_extension_before_storing(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway
) -> None:
    del end_user

    with (
        patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file,
        app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE),
            data={"file": (BytesIO(b"content"), "artifact.EXE")},
            content_type="multipart/form-data",
        ),
        pytest.raises(BlockedFileExtensionError),
    ):
        _post_with_file_grant(ProducedFileApi())

    create_file.assert_not_called()


@pytest.fixture
def one_megabyte_image_limit(config_overrides: Callable[..., None]) -> int:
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
    del end_user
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
            headers=_bearer(FileGrantScope.PRODUCE),
            data={"file": (BytesIO(b"0" * one_megabyte_image_limit), "chart.png")},
            content_type="multipart/form-data",
        ):
            _, status = _post_with_file_grant(ProducedFileApi())

    assert status == 201
    assert len(create_file.call_args.kwargs["file_binary"]) == one_megabyte_image_limit


def test_produced_rejects_a_file_one_byte_over_the_per_extension_limit(
    app: Flask, end_user: EndUser, file_gateway: FileGrantFileGateway, one_megabyte_image_limit: int
) -> None:
    del end_user
    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with app.test_request_context(
            "/files/appdeploy/produced",
            method="POST",
            headers=_bearer(FileGrantScope.PRODUCE),
            data={"file": (BytesIO(b"0" * (one_megabyte_image_limit + 1)), "chart.png")},
            content_type="multipart/form-data",
        ):
            with pytest.raises(FileTooLargeError) as raised:
                _post_with_file_grant(ProducedFileApi())

    assert raised.value.code == 413
    create_file.assert_not_called()


class _CountingStream:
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
    del end_user
    stream = _CountingStream(one_megabyte_image_limit * 64)

    with patch.object(file_gateway._tool_files, "create_file_by_raw") as create_file:
        with pytest.raises(FileTooLargeServiceError):
            sqlite_db.store_produced(
                claims=FileGrantClaims(
                    tenant_id=TENANT_ID,
                    app_id=APP_ID,
                    subject=SUBJECT,
                    is_anonymous=True,
                    scopes=[FileGrantScope.PRODUCE],
                    exp=int(time.time()) + 600,
                ),
                filename="chart.png",
                stream=cast(IO[bytes], stream),
                mimetype="image/png",
            )

    assert stream.bytes_read == one_megabyte_image_limit + 1
    create_file.assert_not_called()


@pytest.mark.usefixtures("sqlite_db", "seeded_app")
def test_resolve_returns_404_without_creating_end_user_when_subject_unseen(sqlite_session: Session) -> None:
    app = Flask(__name__)
    app.register_blueprint(files_blueprint)
    response = app.test_client().post(
        "/files/appdeploy/resolve",
        headers=_bearer(FileGrantScope.RESOLVE),
        json={"files": [{"id": str(FILE_ID), "kind": "upload"}]},
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == "file_not_found"
    assert sqlite_session.scalars(select(EndUser)).all() == []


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
        headers=_bearer(FileGrantScope.RESOLVE),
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
            {"id": owned_upload.id, "kind": "tool"},
            {"id": owned_tool.id, "kind": "tool"},
        ]
    }

    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE),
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
    del end_user
    payload: dict[str, object] = {"files": []}

    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            assert _post_with_file_grant(GrantedFileResolveApi()) == {"files": []}


@pytest.mark.parametrize(("size", "accepted"), [(200, True), (201, False)])
def test_resolve_bounds_combined_required_and_optional_batch(
    app: Flask, end_user: EndUser, sqlite_db: FileGrantService, size: int, accepted: bool
) -> None:
    del end_user, sqlite_db
    payload = {"files": [{"id": f"00000000-0000-4000-8000-{index:012d}", "kind": "upload"} for index in range(size)]}
    with app.test_request_context(
        "/files/appdeploy/resolve",
        method="POST",
        headers=_bearer(FileGrantScope.RESOLVE),
        json=payload,
    ):
        with patch(f"{CONTROLLER_MODULE}.files_ns") as files_ns:
            files_ns.payload = payload
            if accepted:
                body = _post_with_file_grant(GrantedFileResolveApi())
                assert len(body["files"]) == 200
            else:
                with pytest.raises(InvalidFileRequestError):
                    _post_with_file_grant(GrantedFileResolveApi())


@pytest.fixture
def stored_bytes(file_gateway: FileGrantFileGateway) -> Iterator[MagicMock]:
    with patch.object(file_gateway._storage, "load", return_value=iter([b"file-bytes"])) as load:
        yield load


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_preview_streams_owned_file_with_metadata_headers(
    app: Flask, end_user: EndUser, sqlite_session: Session
) -> None:
    upload_file = _persist_upload_file(
        sqlite_session,
        owner_id=end_user.id,
        name="报告 2026.pdf",
        extension="pdf",
        mime_type="application/pdf",
    )

    with app.test_request_context(
        f"/files/appdeploy/{upload_file.id}/preview",
        method="GET",
        query_string={"kind": "upload"},
        headers=_bearer(FileGrantScope.RESOLVE),
    ):
        response = _get_with_file_grant(GrantedFilePreviewApi(), UUID(upload_file.id))

    assert response.status_code == 200
    assert b"".join(response.iter_encoded()) == b"file-bytes"
    assert response.headers["X-File-Name"] == "%E6%8A%A5%E5%91%8A%202026.pdf"
    assert response.headers["X-File-Mime-Type"] == "application/pdf"
    assert response.headers["X-File-Extension"] == "pdf"
    assert response.headers["X-File-Size"] == "2048"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith("application/octet-stream")


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_preview_hides_foreign_file_and_never_creates_end_user(seeded_app: App, sqlite_session: Session) -> None:
    del seeded_app
    foreign = _persist_upload_file(sqlite_session, owner_id="00000000-0000-4000-8000-000000000000")
    app = Flask(__name__)
    app.register_blueprint(files_blueprint)

    response = app.test_client().get(
        f"/files/appdeploy/{foreign.id}/preview",
        query_string={"kind": "upload"},
        headers=_bearer(FileGrantScope.RESOLVE),
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == "file_not_found"
    assert sqlite_session.scalars(select(EndUser)).all() == []


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
@pytest.mark.parametrize(
    ("mime_type", "expected_content_type", "expects_attachment"),
    [
        ("image/png", "image/png", False),
        ("image/jpeg", "image/jpeg", False),
        ("image/gif", "image/gif", False),
        ("image/webp", "image/webp", False),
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
    end_user: EndUser,
    mime_type: str,
    expected_content_type: str,
    expects_attachment: bool,
) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id=end_user.id, mimetype=mime_type)
    token = _content_token(file_id=tool_file.id, kind=FileKind.TOOL, owner_id=end_user.id)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        response = GrantedFileContentApi().get(UUID(tool_file.id))

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith(expected_content_type)
    assert ("Content-Disposition" in response.headers) is expects_attachment
    if expects_attachment:
        assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''chart.png"
    assert "Accept-Ranges" not in response.headers
    assert response.headers["Content-Length"] == "64"


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_downloads_a_file_with_no_recorded_mime_type(
    app: Flask, sqlite_session: Session, end_user: EndUser
) -> None:
    upload_file = _persist_upload_file(sqlite_session, owner_id=end_user.id)
    sqlite_session.execute(update(UploadFile).where(UploadFile.id == upload_file.id).values(mime_type=null()))
    sqlite_session.commit()
    token = _content_token(file_id=upload_file.id, kind=FileKind.UPLOAD, owner_id=end_user.id)

    with app.test_request_context(f"/files/appdeploy/{upload_file.id}/content", query_string={"token": token}):
        response = GrantedFileContentApi().get(UUID(upload_file.id))

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Type"].startswith("application/octet-stream")
    assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''report.pdf"


@pytest.mark.usefixtures("sqlite_db", "stored_bytes")
def test_content_rejects_an_expired_token(app: Flask, sqlite_session: Session) -> None:
    tool_file = _persist_tool_file(sqlite_session, owner_id="anyone")
    token = _content_token(file_id=tool_file.id, kind=FileKind.TOOL, owner_id="anyone", expires_in=-1)

    with app.test_request_context(f"/files/appdeploy/{tool_file.id}/content", query_string={"token": token}):
        with pytest.raises(FileGrantInvalidError):
            GrantedFileContentApi().get(UUID(tool_file.id))


@pytest.mark.usefixtures("sqlite_db")
@pytest.mark.parametrize("kind", [FileKind.UPLOAD, FileKind.TOOL])
@pytest.mark.parametrize("change", ["owner_deleted", "file_reassigned"])
def test_issued_content_url_stops_working_when_ownership_changes(
    sqlite_session: Session, end_user: EndUser, stored_bytes: MagicMock, kind: FileKind, change: str
) -> None:
    file = (
        _persist_upload_file(sqlite_session, owner_id=end_user.id)
        if kind == FileKind.UPLOAD
        else _persist_tool_file(sqlite_session, owner_id=end_user.id)
    )
    app = Flask(__name__)
    app.register_blueprint(files_blueprint)
    client = app.test_client()
    grant = _bearer(FileGrantScope.RESOLVE)
    ref = {"id": file.id, "kind": kind}
    resolved = client.post("/files/appdeploy/resolve", headers=grant, json={"files": [ref]})
    assert resolved.status_code == 200
    url = urlsplit(resolved.get_json()["files"][0]["internal_url"])
    target = f"{url.path}?{url.query}"
    response = client.get(target)
    assert response.status_code == 200
    assert response.data == b"file-bytes"
    stored_bytes.assert_called_once()

    if change == "owner_deleted":
        sqlite_session.delete(end_user)
    else:
        replacement = EndUser(tenant_id=TENANT_ID, app_id=APP_ID, type=EndUserType.APP_DEPLOY, session_id="replacement")
        sqlite_session.add(replacement)
        if isinstance(file, UploadFile):
            file.created_by = replacement.id
        else:
            file.user_id = replacement.id
    sqlite_session.commit()

    response = client.get(target)
    assert response.status_code == 404
    assert response.get_json()["code"] == "file_not_found"
    stored_bytes.assert_called_once()
    owner_ids = sqlite_session.scalars(select(EndUser.id)).all()
    assert len(owner_ids) == (0 if change == "owner_deleted" else 2)
