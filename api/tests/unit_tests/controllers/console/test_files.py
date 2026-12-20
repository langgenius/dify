import inspect
import io
from collections.abc import Callable, Iterator
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

import controllers.console.files as files_module
import libs.login as login_module
from configs import dify_config
from constants import DOCUMENT_EXTENSIONS
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    NoFileUploadedError,
    TooManyFilesError,
    UnsupportedFileTypeError,
)
from controllers.console.files import (
    FileApi,
    FilePreviewApi,
    FileSupportTypeApi,
    upload_file_from_request,
)
from enums import DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_application_services import ApplicationServices
from extensions.ext_storage import storage
from libs.external_api import ExternalApi
from machinery.context import RequestContext
from models import Account
from models.account import AccountStatus, Tenant, TenantAccountRole
from models.model import UploadFile
from services.entities.feature_entities import FeatureModel
from services.feature_service import FeatureService
from services.file_adapters import build_file_service
from tests.helpers.unit.model_factories import make_upload_file


def _upload_file(*, file_id: str = "file-id-123", size: int = 1024) -> UploadFile:
    return make_upload_file(
        file_id=file_id,
        tenant_id="tenant-123",
        key=f"upload/{file_id}/test.txt",
        size=size,
        created_by="user-123",
    )


def _request_context(*, workspace_id: str = "tenant-1") -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id="trace-1",
        account_id="account-1",
        active_workspace_id=workspace_id,
    )


class TestFilesCases:
    @staticmethod
    @pytest.fixture
    def app() -> Flask:
        app = Flask(__name__)
        app.testing = True
        return app

    @staticmethod
    @pytest.fixture(autouse=True)
    def mock_decorators() -> Iterator[None]:
        """
        Make decorators no-ops so logic is directly testable
        """
        with (
            patch("controllers.console.files.setup_required", new=lambda f: f),
            patch("controllers.console.files.login_required", new=lambda f: f),
            patch("controllers.console.files.account_initialization_required", new=lambda f: f),
            patch("controllers.console.files.cloud_edition_billing_resource_check", return_value=lambda f: f),
        ):
            yield

    @staticmethod
    @pytest.fixture
    def mock_current_user() -> Account:
        user = Account(name="Test User", email="user-1@example.com", status=AccountStatus.ACTIVE)
        user.id = "user-1"
        user.role = TenantAccountRole.OWNER
        tenant = Tenant(name="Test Workspace")
        tenant.id = "tenant-1"
        user._current_tenant = tenant
        return user

    @staticmethod
    @pytest.fixture
    def mock_account_context(mock_current_user: Account) -> Account:
        return mock_current_user

    @staticmethod
    @pytest.fixture
    def mock_file_service() -> Iterator[MagicMock]:
        with patch("controllers.console.files.application_services") as services:
            yield services.return_value.files

    class TestFileApiGet:
        def test_get_upload_config(self, app: Flask) -> None:
            api = FileApi()
            get_method = inspect.unwrap(api.get)

            with (
                app.test_request_context(),
                patch(
                    "controllers.console.files.FeatureService.get_knowledge_file_size_limit",
                    return_value=50,
                ) as get_knowledge_file_size_limit,
            ):
                data, status = get_method(api, _request_context())

            assert status == 200
            assert "file_size_limit" in data
            assert data["knowledge_file_size_limit"] == 50
            assert "batch_count_limit" in data
            get_knowledge_file_size_limit.assert_called_once_with("tenant-1")
            assert data["skill_file_size_limit"] == dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT

    class TestFileApiPost:
        @pytest.fixture
        @staticmethod
        def cloud_upload(
            app: Flask,
            mock_current_user: Account,
            config_overrides: Callable[..., None],
            monkeypatch: pytest.MonkeyPatch,
            application_service_graph: ApplicationServices,
            sqlite_session_factory: sessionmaker[Session],
        ) -> tuple[FeatureModel, dict[str, bytes]]:
            config_overrides(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
                LOGIN_DISABLED=True,
                RBAC_ENABLED=False,
                UPLOAD_FILE_SIZE_LIMIT=1,
                UPLOAD_IMAGE_FILE_SIZE_LIMIT=8,
                inner_upload_file_extension_blacklist="exe",
            )
            features = FeatureModel()
            features.documents_upload_quota.limit = 1
            saved: dict[str, bytes] = {}

            def get_features(tenant_id: str, *, exclude_vector_space: bool) -> FeatureModel:
                assert tenant_id == mock_current_user.current_tenant_id
                assert exclude_vector_space
                return features

            def get_size_limit(tenant_id: str | None) -> int:
                assert tenant_id == mock_current_user.current_tenant_id
                return 2

            monkeypatch.setattr(storage, "save", saved.__setitem__)
            services = replace(
                application_service_graph, files=build_file_service(session_factory=sqlite_session_factory)
            )
            monkeypatch.setattr(files_module, "application_services", lambda: services)
            monkeypatch.setattr(login_module, "current_user", mock_current_user)
            monkeypatch.setattr(FeatureService, "get_features", get_features)
            monkeypatch.setattr(FeatureService, "get_knowledge_file_size_limit", get_size_limit)
            ExternalApi(app).add_resource(FileApi, "/files/upload")
            return features, saved

        @pytest.mark.parametrize(
            ("source", "extension", "status", "error_code"),
            [
                ("knowledge_pipeline", "jpg", 201, None),
                ("knowledge_pipeline", "png", 201, None),
                ("knowledge_pipeline", "pptx", 201, None),
                ("knowledge_pipeline", "hwpx", 201, None),
                ("knowledge_pipeline", "pdf", 201, None),
                ("knowledge_pipeline", "EXE", 400, "file_extension_blocked"),
                ("datasets", "jpg", 415, "unsupported_file_type"),
                pytest.param(
                    "datasets",
                    "pptx",
                    415,
                    "unsupported_file_type",
                    marks=pytest.mark.skipif("pptx" in DOCUMENT_EXTENSIONS, reason="Unstructured supports PPTX"),
                ),
                ("datasets", "hwpx", 415, "unsupported_file_type"),
                ("datasets", "pdf", 201, None),
            ],
        )
        def test_upload_extension_policy(
            self,
            app: Flask,
            cloud_upload: tuple[FeatureModel, dict[str, bytes]],
            source: str,
            extension: str,
            status: int,
            error_code: str | None,
        ) -> None:
            _, saved = cloud_upload
            response = app.test_client().post(
                f"/files/upload?source={source}",
                data={"file": (io.BytesIO(b"example"), f"test.{extension}")},
            )

            assert response.status_code == status
            if error_code is None:
                assert response.get_json()["extension"] == extension
                assert list(saved.values()) == [b"example"]
            else:
                assert response.get_json()["code"] == error_code
                assert not saved

        @pytest.mark.parametrize("extension", ["hwpx", "png"])
        def test_pipeline_enforces_knowledge_size_limit(
            self,
            app: Flask,
            cloud_upload: tuple[FeatureModel, dict[str, bytes]],
            extension: str,
        ) -> None:
            _, saved = cloud_upload
            at_limit = b"x" * (2 * 1024 * 1024)
            for content, status in [(at_limit, 201), (at_limit + b"x", 413)]:
                response = app.test_client().post(
                    "/files/upload",
                    data={"file": (io.BytesIO(content), f"test.{extension}"), "source": "knowledge_pipeline"},
                )
                assert response.status_code == status
            assert response.get_json()["code"] == "file_too_large"
            assert list(saved.values()) == [at_limit]

        @pytest.mark.parametrize("query", ["?source=knowledge_pipeline", ""])
        def test_pipeline_upload_counts_against_cloud_document_quota(
            self,
            app: Flask,
            cloud_upload: tuple[FeatureModel, dict[str, bytes]],
            query: str,
        ) -> None:
            features, saved = cloud_upload
            features.documents_upload_quota.size = features.documents_upload_quota.limit

            data = {"file": (io.BytesIO(b"example"), "test.hwpx")}
            response = app.test_client().post(
                f"/files/upload{query}",
                data=data if query else {**data, "source": "knowledge_pipeline"},
            )

            assert response.status_code == 403
            assert "number of documents" in response.get_json()["message"]
            assert not saved

        def test_pipeline_upload_requires_dataset_editor(
            self, app: Flask, cloud_upload: tuple[FeatureModel, dict[str, bytes]], mock_current_user: Account
        ) -> None:
            _, saved = cloud_upload
            mock_current_user.role = TenantAccountRole.NORMAL

            response = app.test_client().post(
                "/files/upload?source=knowledge_pipeline",
                data={"file": (io.BytesIO(b"example"), "test.hwpx")},
            )

            assert response.status_code == 403
            assert not saved

        def test_no_file_uploaded(self, app: Flask, mock_account_context: Account) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            with app.test_request_context(method="POST", data={}):
                with pytest.raises(NoFileUploadedError):
                    post_method(api, mock_account_context)

        def test_too_many_files(self, app: Flask, mock_account_context: Account) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            data = {
                "file": (io.BytesIO(b"first"), "first.txt"),
                "second": (io.BytesIO(b"second"), "second.txt"),
            }
            with app.test_request_context(method="POST", data=data, content_type="multipart/form-data"):
                with pytest.raises(TooManyFilesError):
                    post_method(api, mock_account_context)

        def test_filename_missing(self, app: Flask, mock_account_context: Account) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            data = {
                "file": (io.BytesIO(b"abc"), ""),
            }

            with app.test_request_context(method="POST", data=data):
                with pytest.raises(FilenameNotExistsError):
                    post_method(api, mock_account_context)

        @pytest.mark.parametrize("source", ["datasets", "knowledge_pipeline"])
        def test_knowledge_upload_without_permission(self, app: Flask, mock_current_user: Account, source: str) -> None:
            mock_current_user.role = TenantAccountRole.NORMAL

            api = FileApi()
            post_method = inspect.unwrap(api.post)

            data = {
                "file": (io.BytesIO(b"abc"), "test.txt"),
                "source": source,
            }

            with app.test_request_context(method="POST", data=data):
                with pytest.raises(Forbidden):
                    post_method(api, mock_current_user)

        def test_successful_upload(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            mock_file_service.upload_file.return_value = _upload_file()

            data = {
                "file": (io.BytesIO(b"hello"), "test.txt"),
            }

            with app.test_request_context(method="POST", data=data):
                response, status = post_method(api, mock_account_context)

            assert status == 201
            assert response["id"] == "file-id-123"
            assert response["name"] == "test.txt"
            mock_file_service.upload_file.assert_called_once()
            kwargs = mock_file_service.upload_file.call_args.kwargs
            assert kwargs["filename"] == "test.txt"
            assert kwargs["content"] == b"hello"
            assert kwargs["mimetype"] == "text/plain"
            assert kwargs["actor"].id == mock_account_context.id
            assert kwargs["actor"].creator_role == CreatorUserRole.ACCOUNT
            assert kwargs["tenant_id"] == "tenant-1"
            assert kwargs["allowed_extensions"] is None
            assert kwargs["default_file_size_limit"] is None

        def test_upload_with_resource_tenant(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            upload_file = _upload_file()
            mock_file_service.upload_file.return_value = upload_file

            with app.test_request_context(
                method="POST",
                data={"file": (io.BytesIO(b"hello"), "test.txt")},
            ):
                result = upload_file_from_request(
                    current_user=mock_account_context,
                    resource_tenant_id="app-tenant-id",
                )

            assert result is upload_file
            assert mock_file_service.upload_file.call_args.kwargs["tenant_id"] == "app-tenant-id"

        def test_dataset_source_from_query_uses_knowledge_limit(
            self,
            app: Flask,
            mock_account_context: Account,
            mock_file_service: MagicMock,
        ) -> None:
            upload_file = _upload_file()
            mock_file_service.upload_file.return_value = upload_file

            with (
                app.test_request_context(
                    "/?source=datasets",
                    method="POST",
                    data={"file": (io.BytesIO(b"hello"), "test.txt")},
                ),
                patch(
                    "controllers.console.files.FeatureService.get_knowledge_file_size_limit",
                    return_value=50,
                ) as get_knowledge_file_size_limit,
            ):
                result = upload_file_from_request(current_user=mock_account_context)

            assert result is upload_file
            assert mock_file_service.upload_file.call_args.kwargs["allowed_extensions"] == frozenset(
                DOCUMENT_EXTENSIONS
            )
            assert mock_file_service.upload_file.call_args.kwargs["default_file_size_limit"] == 50
            get_knowledge_file_size_limit.assert_called_once_with(mock_account_context.current_tenant_id)

        def test_upload_with_invalid_source(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            """Test that invalid source parameter gets normalized to None"""
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            mock_file_service.upload_file.return_value = _upload_file(file_id="file-id-456", size=512)

            data = {
                "file": (io.BytesIO(b"content"), "test.txt"),
                "source": "invalid_source",  # Should be normalized to None
            }

            with app.test_request_context(method="POST", data=data):
                response, status = post_method(api, mock_account_context)

            assert status == 201
            assert response["id"] == "file-id-456"
            # An invalid source follows the ordinary upload policy.
            mock_file_service.upload_file.assert_called_once()
            call_kwargs = mock_file_service.upload_file.call_args[1]
            assert call_kwargs["allowed_extensions"] is None
            assert call_kwargs["default_file_size_limit"] is None

        def test_upload_exceeding_limit_rejects_before_service_call(
            self,
            app: Flask,
            mock_account_context: Account,
            mock_file_service: MagicMock,
            config_overrides: Callable[..., None],
        ) -> None:
            config_overrides(UPLOAD_FILE_SIZE_LIMIT=1)
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            data = {"file": (io.BytesIO(b"x" * (1024 * 1024 + 1)), "big.txt")}
            with app.test_request_context(method="POST", data=data):
                with pytest.raises(FileTooLargeError) as error_info:
                    post_method(api, mock_account_context)

            assert error_info.value.code == 413
            mock_file_service.upload_file.assert_not_called()

        def test_file_too_large_error(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            from services.errors.file import FileTooLargeError as ServiceFileTooLargeError

            error = ServiceFileTooLargeError("File is too large")
            mock_file_service.upload_file.side_effect = error

            data = {
                "file": (io.BytesIO(b"x" * 1000000), "big.txt"),
            }

            with app.test_request_context(method="POST", data=data):
                with pytest.raises(FileTooLargeError) as error_info:
                    post_method(api, mock_account_context)

            assert error_info.value.__cause__ is error

        def test_unsupported_file_type(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            from services.errors.file import UnsupportedFileTypeError as ServiceUnsupportedFileTypeError

            error = ServiceUnsupportedFileTypeError()
            mock_file_service.upload_file.side_effect = error

            data = {
                "file": (io.BytesIO(b"x"), "bad.exe"),
            }

            with app.test_request_context(method="POST", data=data):
                with pytest.raises(UnsupportedFileTypeError) as error_info:
                    post_method(api, mock_account_context)

            assert error_info.value.__cause__ is error

        def test_blocked_extension(
            self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock
        ) -> None:
            api = FileApi()
            post_method = inspect.unwrap(api.post)

            from services.errors.file import BlockedFileExtensionError as ServiceBlockedFileExtensionError

            error = ServiceBlockedFileExtensionError("File extension is blocked")
            mock_file_service.upload_file.side_effect = error

            data = {
                "file": (io.BytesIO(b"x"), "blocked.txt"),
            }

            with app.test_request_context(method="POST", data=data):
                with pytest.raises(BlockedFileExtensionError) as error_info:
                    post_method(api, mock_account_context)

            assert error_info.value.description == error.description
            assert error_info.value.__cause__ is error

    class TestFilePreviewApi:
        def test_get_preview(self, app: Flask, mock_account_context: Account, mock_file_service: MagicMock) -> None:
            api = FilePreviewApi()
            get_method = inspect.unwrap(api.get)
            mock_file_service.get_file_preview.return_value = "preview text"

            with app.test_request_context():
                result = get_method(api, _request_context(workspace_id="tenant-123"), "1234")

            assert result == {"content": "preview text"}
            mock_file_service.get_file_preview.assert_called_once_with(file_id="1234", tenant_id="tenant-123")

    class TestFileSupportTypeApi:
        def test_get_supported_types(self, app: Flask) -> None:
            api = FileSupportTypeApi()
            get_method = inspect.unwrap(api.get)

            with app.test_request_context():
                result = get_method(api, _request_context())

            assert result == {"allowed_extensions": list(DOCUMENT_EXTENSIONS)}
