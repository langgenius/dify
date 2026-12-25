import io
import types
from collections.abc import Callable
from dataclasses import dataclass
from inspect import unwrap
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

import controllers.files.plugin_file_upload as module
from controllers.files import bp as files_blueprint
from core.tools.signature import PluginUploadUserKind, get_signed_file_uri_for_plugin
from core.tools.tool_file_manager import ToolFileManager
from core.workflow.file_reference import build_file_reference
from enums import DeploymentEdition
from extensions.ext_storage import Storage
from extensions.storage.opendal_storage import OpenDALStorage
from libs.exception import BaseHTTPException
from models.tools import ToolFile
from repositories.file.file_grant_repository import FileGrantRepository
from repositories.file.plugin_file_upload_repository import SQLAlchemyPluginFileUploadOwnerRepository
from services.errors.file import FileTooLargeError as ServiceFileTooLargeError
from services.errors.file import UnsupportedFileTypeError as ServiceUnsupportedFileTypeError
from services.file_grant_service import FileGrantService
from services.plugin_file_upload_gateway import ToolFilePluginUploadGateway
from services.plugin_file_upload_service import (
    PluginFileUploadAccessDeniedError,
    PluginFileUploadResult,
    PluginFileUploadService,
)
from tests.helpers.unit.model_factories import make_app


@dataclass(frozen=True, slots=True)
class _PluginUploadApplicationServices:
    plugin_file_uploads: PluginFileUploadService


class DummyFile:
    def __init__(
        self,
        *,
        filename: str | None = "report.pdf",
        mimetype: str | None = "application/pdf",
        content: bytes = b"content",
    ) -> None:
        self.filename = filename
        self.mimetype = mimetype
        self.stream = io.BytesIO(content)


def _fake_request(args: dict[str, str], *, file: DummyFile | None = None) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        args=types.SimpleNamespace(to_dict=lambda **_kwargs: args),
        files={"file": file} if file is not None else {},
    )


def _result() -> PluginFileUploadResult:
    return PluginFileUploadResult(
        id="file-id",
        reference=build_file_reference(record_id="file-id"),
        name="report.pdf",
        size=7,
        extension=".pdf",
        mime_type="application/pdf",
        preview_url="https://files.example.com/files/tools/file-id.pdf?signed",
        source_url=None,
        original_url=None,
        user_id="user-id",
        tenant_id="tenant-id",
        conversation_id="conversation-id",
        file_key="tools/tenant-id/file.pdf",
    )


def _valid_args() -> dict[str, str]:
    return {
        "timestamp": "123",
        "nonce": "nonce",
        "sign": "signature",
        "tenant_id": "tenant-id",
        "user_id": "user-id",
        "user_from": "end-user",
        "conversation_id": "conversation-id",
        "max_size": "1024",
    }


def _post_multipart(app: Flask, *, query: dict[str, str], with_file: bool = True) -> TestResponse:
    return app.test_client().post(
        "/files/upload/for-plugin",
        query_string=query,
        data={"file": (io.BytesIO(b"content"), "report.pdf")} if with_file else {},
        content_type="multipart/form-data",
    )


@pytest.fixture(scope="module")
def _files_app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(files_blueprint)
    return app


@pytest.fixture
def files_app(_files_app: Flask, config_overrides: Callable[..., None]) -> Flask:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    return _files_app


class TestPluginUploadFileApi:
    @patch.object(module, "application_services")
    def test_upload_passes_the_file_and_every_signed_value_to_the_service(
        self,
        application_services: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        file = DummyFile()
        monkeypatch.setattr(module, "request", _fake_request(_valid_args(), file=file))
        service = application_services.return_value.plugin_file_uploads
        service.upload.return_value = _result()

        _, status = unwrap(module.PluginUploadFileApi.post)(module.PluginUploadFileApi())

        assert status == 201
        service.upload.assert_called_once_with(
            stream=file.stream,
            filename="report.pdf",
            mimetype="application/pdf",
            tenant_id="tenant-id",
            user_id="user-id",
            user_from="end-user",
            conversation_id="conversation-id",
            timestamp="123",
            nonce="nonce",
            sign="signature",
            max_size=1024,
        )

    @pytest.mark.parametrize(
        ("file", "expected_error"),
        [
            pytest.param(DummyFile(filename=""), module.FilenameNotExistsError, id="filename"),
            pytest.param(DummyFile(mimetype=""), module.UnsupportedFileTypeError, id="mimetype"),
        ],
    )
    def test_invalid_file_metadata_has_a_specific_client_error(
        self,
        monkeypatch: pytest.MonkeyPatch,
        file: DummyFile,
        expected_error: type[Exception],
    ) -> None:
        monkeypatch.setattr(module, "request", _fake_request(_valid_args(), file=file))

        with pytest.raises(expected_error):
            unwrap(module.PluginUploadFileApi.post)(module.PluginUploadFileApi())

    @pytest.mark.parametrize(
        ("service_error", "expected_error", "expected_status"),
        [
            pytest.param(
                PluginFileUploadAccessDeniedError(), module.InvalidPluginFileUploadError, 403, id="access-denied"
            ),
            pytest.param(
                ServiceFileTooLargeError("signed limit exceeded"), module.FileTooLargeError, 413, id="signed-size-limit"
            ),
            pytest.param(ServiceUnsupportedFileTypeError(), module.UnsupportedFileTypeError, 415, id="file-type"),
        ],
    )
    @patch.object(module, "application_services")
    def test_service_rejection_is_reported_as_a_client_error(
        self,
        application_services: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service_error: Exception,
        expected_error: type[BaseHTTPException],
        expected_status: int,
    ) -> None:
        monkeypatch.setattr(module, "request", _fake_request(_valid_args(), file=DummyFile()))
        application_services.return_value.plugin_file_uploads.upload.side_effect = service_error

        with pytest.raises(expected_error) as error_info:
            unwrap(module.PluginUploadFileApi.post)(module.PluginUploadFileApi())

        assert error_info.value.code == expected_status
        assert error_info.value.__cause__ is service_error

    @patch.object(module, "application_services")
    def test_unexpected_failure_is_not_relabelled_as_a_client_error(
        self,
        application_services: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        storage_error = OSError("storage unavailable")
        monkeypatch.setattr(module, "request", _fake_request(_valid_args(), file=DummyFile()))
        application_services.return_value.plugin_file_uploads.upload.side_effect = storage_error

        with pytest.raises(OSError, match="storage unavailable") as error_info:
            unwrap(module.PluginUploadFileApi.post)(module.PluginUploadFileApi())

        assert error_info.value is storage_error


class TestPluginUploadFileHttpContract:
    def test_signed_end_user_callback_persists_the_materialized_appdeploy_owner(
        self,
        files_app: Flask,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        tenant_id, app_id = str(uuid4()), str(uuid4())
        with sqlite_session_factory.begin() as session:
            session.add(make_app(app_id=app_id, tenant_id=tenant_id))
        repository = FileGrantRepository(session_factory=sqlite_session_factory)
        subject = "appdeploy-plugin-caller"
        owner_id = repository.get_or_create_subject(
            tenant_id=tenant_id,
            app_id=app_id,
            session_id=FileGrantService.session_id_for_subject(subject),
            external_user_id=subject,
            is_anonymous=False,
        )
        assert owner_id is not None

        storage = Storage()
        storage.storage_runner = OpenDALStorage(scheme="fs", root=str(tmp_path))
        monkeypatch.setattr("core.tools.tool_file_manager.storage", storage)
        service = PluginFileUploadService(
            owners=SQLAlchemyPluginFileUploadOwnerRepository(session_factory=sqlite_session_factory),
            files=ToolFilePluginUploadGateway(tool_files=ToolFileManager()),
        )
        monkeypatch.setattr(
            module,
            "application_services",
            lambda: _PluginUploadApplicationServices(plugin_file_uploads=service),
        )

        signed = urlsplit(
            get_signed_file_uri_for_plugin(
                filename="report.pdf",
                mimetype="application/pdf",
                tenant_id=tenant_id,
                user_id=owner_id,
                user_from=PluginUploadUserKind.LEGACY_END_USER,
                max_size=7,
            )
        )
        client = files_app.test_client()
        query = dict(parse_qsl(signed.query))
        tampered = client.post(
            signed.path,
            query_string={**query, "user_from": "end-user"},
            data={"file": (io.BytesIO(b"content"), "report.pdf", "application/pdf")},
        )
        assert tampered.status_code == 403
        response = client.post(
            signed.path,
            query_string=query,
            data={"file": (io.BytesIO(b"content"), "report.pdf", "application/pdf")},
        )
        assert response.status_code == 201, response.get_json()
        body = response.get_json()
        with sqlite_session_factory() as session:
            stored = session.scalars(select(ToolFile)).one()
        assert (stored.id, stored.tenant_id, stored.user_id) == (body["id"], tenant_id, owner_id)
        assert body["user_id"] == owner_id
        assert storage.load_once(stored.file_key) == b"content"

    @patch.object(module, "application_services")
    def test_multipart_upload_returns_strict_201_and_consumer_fields(
        self,
        application_services: MagicMock,
        files_app: Flask,
    ) -> None:
        application_services.return_value.plugin_file_uploads.upload.return_value = _result()

        response = _post_multipart(files_app, query=_valid_args())

        assert response.status_code == 201
        assert response.get_json() == {
            "id": "file-id",
            "reference": build_file_reference(record_id="file-id"),
            "name": "report.pdf",
            "size": 7,
            "extension": ".pdf",
            "mime_type": "application/pdf",
            "created_by": None,
            "created_at": None,
            "preview_url": "https://files.example.com/files/tools/file-id.pdf?signed",
            "source_url": None,
            "original_url": None,
            "user_id": "user-id",
            "tenant_id": "tenant-id",
            "conversation_id": "conversation-id",
            "file_key": "tools/tenant-id/file.pdf",
        }

    @patch.object(module, "application_services")
    def test_invalid_signature_returns_a_structured_403(
        self,
        application_services: MagicMock,
        files_app: Flask,
    ) -> None:
        application_services.return_value.plugin_file_uploads.upload.side_effect = PluginFileUploadAccessDeniedError()

        response = _post_multipart(files_app, query=_valid_args())

        assert response.status_code == 403
        assert response.get_json() == {
            "code": "invalid_plugin_file_upload",
            "message": "The plugin file upload request is invalid or expired.",
            "status": 403,
        }

    @patch.object(module, "application_services")
    def test_signed_size_limit_returns_a_structured_413(
        self,
        application_services: MagicMock,
        files_app: Flask,
    ) -> None:
        application_services.return_value.plugin_file_uploads.upload.side_effect = ServiceFileTooLargeError(
            "signed limit exceeded"
        )

        response = _post_multipart(files_app, query=_valid_args())

        assert response.status_code == 413
        assert response.get_json() == {
            "code": "file_too_large",
            "message": "signed limit exceeded",
            "status": 413,
        }

    def test_missing_signed_user_id_returns_400_before_service_call(self, files_app: Flask) -> None:
        query = _valid_args()
        del query["user_id"]

        with patch.object(module, "application_services") as application_services:
            response = _post_multipart(files_app, query=query)

        assert response.status_code == 400
        assert response.get_json()["code"] == "invalid_param"
        application_services.assert_not_called()

    def test_missing_file_returns_a_structured_400(self, files_app: Flask) -> None:
        with patch.object(module, "application_services") as application_services:
            response = _post_multipart(files_app, query=_valid_args(), with_file=False)

        assert response.status_code == 400
        assert response.get_json() == {
            "code": "no_file_uploaded",
            "message": "Please upload your file.",
            "status": 400,
        }
        application_services.assert_not_called()
