"""
Unit tests for Service API File controllers.

Tests coverage for:
- File upload validation (size, type, filename)
- Error type mappings
"""

import uuid
from dataclasses import replace
from functools import wraps

# =============================================================================
# API Endpoint Tests
#
# ``FileApi.post`` is wrapped by ``@validate_app_token(fetch_user_arg=...)``
# which preserves ``__wrapped__`` via ``functools.wraps``.  We call the
# unwrapped method directly to bypass the decorator.
# =============================================================================
from inspect import unwrap
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    NoFileUploadedError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.common.schema import JsonResponseWithStatus
from controllers.service_api import bp
from extensions.ext_application_services import ApplicationServices
from models import App, EndUser
from models.enums import CreatorUserRole
from services.file_adapters import build_file_service
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_upload_file


@pytest.fixture(scope="module")
def service_api_file_app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(bp)
    return app


@pytest.fixture
def mock_app_model() -> App:
    app = App(
        id=str(uuid.uuid4()),
        tenant_id=str(uuid.uuid4()),
    )
    return app


@pytest.fixture
def mock_end_user(mock_app_model: App) -> EndUser:
    user = EndUser(
        id=str(uuid.uuid4()),
        tenant_id=mock_app_model.tenant_id,
        app_id=mock_app_model.id,
    )
    return user


class TestFileApiPost:
    """Test suite for FileApi.post() endpoint.

    ``post`` is wrapped by ``@validate_app_token(fetch_user_arg=...)``
    which preserves ``__wrapped__``.
    """

    @patch("controllers.service_api.app.file.application_services")
    def test_upload_file_success(
        self,
        mock_application_services: MagicMock,
        app: Flask,
        mock_app_model: App,
        mock_end_user: EndUser,
    ) -> None:
        """Test successful file upload."""
        from io import BytesIO

        from controllers.service_api.app.file import FileApi

        upload_file = make_upload_file(
            tenant_id=mock_end_user.tenant_id,
            name="test.pdf",
            size=1024,
            extension="pdf",
            mime_type="application/pdf",
            created_by=mock_end_user.id,
            created_by_role=CreatorUserRole.END_USER,
        )
        file_service = mock_application_services.return_value.files
        file_service.upload_file.return_value = upload_file

        data = {"file": (BytesIO(b"file content"), "test.pdf", "application/pdf")}

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            response, status = unwrap(api.post)(
                api,
                app_model=mock_app_model,
                end_user=mock_end_user,
            )

        assert status == 201
        assert response["id"] == upload_file.id
        assert response["name"] == "test.pdf"
        assert response["tenant_id"] == mock_end_user.tenant_id
        file_service.upload_file.assert_called_once()
        kwargs = file_service.upload_file.call_args.kwargs
        assert kwargs["filename"] == "test.pdf"
        assert kwargs["content"] == b"file content"
        assert kwargs["mimetype"] == "application/pdf"
        assert kwargs["actor"].id == mock_end_user.id
        assert kwargs["actor"].creator_role == CreatorUserRole.END_USER
        assert kwargs["tenant_id"] == mock_app_model.tenant_id

    def test_upload_no_file(self, app: Flask, mock_app_model: App, mock_end_user: EndUser) -> None:
        """Test NoFileUploadedError when no file in request."""
        from controllers.service_api.app.file import FileApi

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data={},
        ):
            api = FileApi()
            with pytest.raises(NoFileUploadedError):
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

    def test_upload_too_many_files(self, app: Flask, mock_app_model: App, mock_end_user: EndUser) -> None:
        """Test TooManyFilesError when multiple files uploaded."""
        from io import BytesIO

        from controllers.service_api.app.file import FileApi

        data = {
            "file": (BytesIO(b"content1"), "file1.pdf", "application/pdf"),
            "extra": (BytesIO(b"content2"), "file2.pdf", "application/pdf"),
        }

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            with pytest.raises(TooManyFilesError):
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

    def test_upload_no_mimetype(self, app: Flask, mock_app_model: App, mock_end_user: EndUser) -> None:
        """Test UnsupportedFileTypeError when file has no mimetype."""
        from io import BytesIO

        from controllers.service_api.app.file import FileApi

        data = {"file": (BytesIO(b"content"), "test.bin", "")}

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            with pytest.raises(UnsupportedFileTypeError):
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

    def test_upload_no_filename(self, app: Flask, mock_app_model: App, mock_end_user: EndUser) -> None:
        """Test FilenameNotExistsError when the uploaded file has no filename."""
        from io import BytesIO

        from controllers.service_api.app.file import FileApi

        data = {"file": (BytesIO(b"content"), "", "application/pdf")}

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            with pytest.raises(FilenameNotExistsError):
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

    def test_upload_exceeding_image_limit_returns_413(
        self,
        service_api_file_app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mock_app_model: App,
        mock_end_user: EndUser,
        application_service_graph: ApplicationServices,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """A multipart image one byte over its limit must report that limit even if the general limit is higher."""
        from io import BytesIO

        from controllers.service_api.app.file import FileApi

        apply_config_overrides(monkeypatch, UPLOAD_IMAGE_FILE_SIZE_LIMIT=1, UPLOAD_FILE_SIZE_LIMIT=5)
        monkeypatch.setitem(
            service_api_file_app.extensions,
            "application_services",
            replace(application_service_graph, files=build_file_service(session_factory=sqlite_session_factory)),
        )
        handler = unwrap(FileApi.post)

        @wraps(FileApi.post)
        def admitted_post(api: FileApi) -> JsonResponseWithStatus:
            return handler(api, app_model=mock_app_model, end_user=mock_end_user)

        monkeypatch.setattr(FileApi, "post", admitted_post)
        data = {"file": (BytesIO(b"x" * (1024 * 1024 + 1)), "photo.jpg", "image/jpeg")}
        response = service_api_file_app.test_client().post("/v1/files/upload", data=data)

        assert response.status_code == 413
        assert response.get_json() == {
            "status": 413,
            "code": "file_too_large",
            "message": "File size exceeded. The limit is 1 MiB.",
        }

    def test_upload_exceeding_limit_rejects_before_service_call(
        self,
        app: Flask,
        mock_app_model: App,
        mock_end_user: EndUser,
    ) -> None:
        from io import BytesIO

        from controllers.service_api.app.file import FileApi
        from tests.helpers.unit.config_override import config_overrides_context

        with (
            config_overrides_context(UPLOAD_FILE_SIZE_LIMIT=1),
            patch("controllers.service_api.app.file.application_services") as services,
            app.test_request_context(
                "/files/upload",
                method="POST",
                content_type="multipart/form-data",
                data={"file": (BytesIO(b"x" * (1024 * 1024 + 1)), "big.pdf", "application/pdf")},
            ),
        ):
            with pytest.raises(FileTooLargeError) as raised:
                unwrap(FileApi.post)(FileApi(), app_model=mock_app_model, end_user=mock_end_user)

        assert raised.value.code == 413
        services.return_value.files.upload_file.assert_not_called()

    @patch("controllers.service_api.app.file.application_services")
    def test_upload_unsupported_file_type(
        self,
        mock_application_services: MagicMock,
        app: Flask,
        mock_app_model: App,
        mock_end_user: EndUser,
    ) -> None:
        """Test UnsupportedFileTypeError from FileService."""
        from io import BytesIO

        import services.errors.file
        from controllers.service_api.app.file import FileApi

        service_error = services.errors.file.UnsupportedFileTypeError()
        mock_application_services.return_value.files.upload_file.side_effect = service_error

        data = {"file": (BytesIO(b"content"), "test.xyz", "application/octet-stream")}

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            with pytest.raises(UnsupportedFileTypeError) as raised:
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

        assert raised.value.__cause__ is service_error

    @patch("controllers.service_api.app.file.application_services")
    def test_upload_blocked_file_extension(
        self,
        mock_application_services: MagicMock,
        app: Flask,
        mock_app_model: App,
        mock_end_user: EndUser,
    ) -> None:
        """Test BlockedFileExtensionError from FileService."""
        from io import BytesIO

        import services.errors.file
        from controllers.service_api.app.file import FileApi

        service_error = services.errors.file.BlockedFileExtensionError("File extension '.exe' is blocked")
        mock_application_services.return_value.files.upload_file.side_effect = service_error

        data = {"file": (BytesIO(b"content"), "blocked.exe", "application/octet-stream")}

        with app.test_request_context(
            "/files/upload",
            method="POST",
            content_type="multipart/form-data",
            data=data,
        ):
            api = FileApi()
            with pytest.raises(BlockedFileExtensionError) as raised:
                unwrap(api.post)(api, app_model=mock_app_model, end_user=mock_end_user)

        assert raised.value.code == 400
        assert raised.value.error_code == "file_extension_blocked"
        assert raised.value.data == {
            "code": "file_extension_blocked",
            "message": "The file extension is blocked for security reasons.",
            "status": 400,
        }
        assert raised.value.__cause__ is service_error
