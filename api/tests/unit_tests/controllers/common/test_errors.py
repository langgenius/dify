import pytest
from flask import Flask
from flask.typing import ResponseReturnValue
from flask_restx import Api, Resource
from werkzeug.exceptions import Forbidden

from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    InternalServerError,
    NoFileUploadedError,
    RemoteFileAccessDeniedError,
    RemoteFileInvalidResponseError,
    RemoteFileInvalidUrlError,
    RemoteFileNotFoundError,
    RemoteFileUnavailableError,
    RemoteFileUploadError,
    RemoteFileUrlBlockedError,
    TooManyFilesError,
    UnsupportedFileTypeError,
    raise_unexpected_error,
)
from controllers.console import api as console_api
from controllers.inner_api import api as inner_api
from controllers.service_api import api as service_api
from controllers.web import api as web_api
from core.app.apps.base_app_generate_response_converter import (
    AppGenerateResponseConverter,
    ModerationRejectedHTTPError,
    ModerationUnavailableHTTPError,
    moderation_http_exception,
)
from libs.exception import BaseHTTPException
from libs.external_api import ExternalApi
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.errors.base import NoPermissionError
from services.errors.workspace import WorkspaceApplicationError
from services.moderation_invocation_errors import (
    ModerationRejectedInvocationError,
    ModerationUnavailableInvocationError,
    PlatformModerationRejectedInvocationError,
)
from services.workflow.variable_contracts import DraftVariableChangedError


@pytest.mark.parametrize(
    ("error", "http_error_type"),
    [
        (ModerationRejectedInvocationError("output", "Rejected"), ModerationRejectedHTTPError),
        (ModerationUnavailableInvocationError(), ModerationUnavailableHTTPError),
    ],
)
def test_moderation_status_belongs_to_the_transport_exception(
    error: ModerationRejectedInvocationError | ModerationUnavailableInvocationError,
    http_error_type: type[ModerationRejectedHTTPError | ModerationUnavailableHTTPError],
) -> None:
    http_error = moderation_http_exception(error)
    assert isinstance(http_error, http_error_type)
    assert http_error.data == {"code": error.error_code, "message": str(error), "status": http_error_type.code}
    assert not isinstance(error, BaseHTTPException)
    assert not hasattr(error, "code")


@pytest.mark.parametrize("source_api", [console_api, service_api], ids=["console", "service_api"])
@pytest.mark.parametrize(
    ("error", "status", "code", "message"),
    [
        (NoPermissionError("Access denied"), 400, "invalid_param", "Access denied"),
        (ValueError("Invalid input"), 400, "invalid_param", "Invalid input"),
        (Forbidden("Access denied"), 403, "forbidden", "Access denied"),
        (WorkspaceApplicationError("unmapped workspace failure"), 500, "unknown", "Internal Server Error"),
        (RuntimeError("backend detail"), 500, "unknown", "Internal Server Error"),
    ],
)
def test_surface_permission_error_mapping_preserves_other_responses(
    source_api: Api, error: Exception, status: int, code: str, message: str
) -> None:
    app = Flask(__name__)
    api = Api(app, doc=False)
    # Use production registration and ordering; do not mutate the shared API instance.
    api.error_handlers = source_api.error_handlers.copy()

    class Endpoint(Resource):
        def get(self) -> ResponseReturnValue:
            raise error

    api.add_resource(Endpoint, "/error")
    response = app.test_client().get("/error")
    assert response.status_code == status
    assert response.json == {"code": code, "message": message, "status": status}


def test_permission_error_mapping_is_not_registered_on_generic_apis() -> None:
    app = Flask(__name__)
    api = ExternalApi(app)

    class Endpoint(Resource):
        def get(self) -> ResponseReturnValue:
            raise NoPermissionError("internal permission detail")

    api.add_resource(Endpoint, "/error")
    response = app.test_client().get("/error")
    assert response.status_code == 500
    assert response.json == {"code": "unknown", "message": "Internal Server Error", "status": 500}


def test_console_maps_draft_variable_concurrency_error() -> None:
    app = Flask(__name__)
    api = Api(app, doc=False)
    api.error_handlers = console_api.error_handlers.copy()

    class Endpoint(Resource):
        def put(self) -> ResponseReturnValue:
            raise DraftVariableChangedError("internal-variable-id")

    api.add_resource(Endpoint, "/variable")
    response = app.test_client().put("/variable")

    assert response.status_code == 409
    assert response.json == {
        "code": "draft_variable_changed",
        "message": "Variable changed; refresh and retry with the current value.",
        "status": 409,
    }


@pytest.mark.parametrize("source_api", [console_api, inner_api], ids=["console", "inner_api"])
def test_refresh_unavailability_has_one_documented_response(source_api: ExternalApi) -> None:
    error = CredentialRefreshUnavailableError()
    app = Flask(__name__)
    api = Api(app, doc=False)
    api.error_handlers = source_api.error_handlers.copy()

    class Endpoint(Resource):
        def get(self) -> ResponseReturnValue:
            raise error

    api.add_resource(Endpoint, "/error")
    response = app.test_client().get("/error")

    assert response.status_code == 503
    assert response.json == {"code": "service_unavailable", "message": str(error), "status": 503}
    assert source_api.resolve_error(CredentialRefreshUnavailableError) == (503, "service_unavailable")


@pytest.mark.parametrize("source_api", [console_api, service_api, web_api], ids=["console", "service_api", "web"])
@pytest.mark.parametrize(
    ("error", "status", "code", "message"),
    [
        (
            ModerationRejectedInvocationError("input", "Model input was rejected by moderation."),
            400,
            "moderation_rejected",
            "Model input was rejected by moderation.",
        ),
        (
            ModerationRejectedInvocationError("output", "Model output was rejected by moderation."),
            400,
            "moderation_rejected",
            "Model output was rejected by moderation.",
        ),
        (
            ModerationUnavailableInvocationError(),
            503,
            "moderation_unavailable",
            "This message can’t be processed right now. Please try again later.",
        ),
        (
            PlatformModerationRejectedInvocationError("input", "Input rejected"),
            400,
            "moderation_rejected",
            "Input rejected",
        ),
        (
            PlatformModerationRejectedInvocationError("output", "Output rejected"),
            400,
            "moderation_rejected",
            "Output rejected",
        ),
    ],
)
def test_moderation_errors_have_matching_http_and_stream_contracts(
    source_api: ExternalApi, error: Exception, status: int, code: str, message: str
) -> None:
    app = Flask(__name__)
    api = Api(app, doc=False)
    api.error_handlers = source_api.error_handlers.copy()

    class Endpoint(Resource):
        def get(self) -> ResponseReturnValue:
            raise error

    api.add_resource(Endpoint, "/error")
    response = app.test_client().get("/error")

    assert response.status_code == status
    assert response.json == {"code": code, "message": message, "status": status}
    assert AppGenerateResponseConverter._error_to_stream_response(error) == response.json
    assert source_api.resolve_error(type(error)) == (status, code)
    assert code in source_api.implicit_error_codes(status)


class TestFilenameNotExistsError:
    def test_defaults(self) -> None:
        error = FilenameNotExistsError()

        assert error.code == 400
        assert error.error_code == "filename_not_exists_error"
        assert error.description == "The specified filename does not exist."
        assert error.data == {
            "code": "filename_not_exists_error",
            "message": "The specified filename does not exist.",
            "status": 400,
        }


class TestRemoteFileUploadError:
    def test_defaults(self) -> None:
        error = RemoteFileUploadError()

        assert error.code == 400
        assert error.error_code == "remote_file_upload_error"
        assert error.description == "Error uploading remote file."
        assert error.data == {
            "code": "remote_file_upload_error",
            "message": "Error uploading remote file.",
            "status": 400,
        }


@pytest.mark.parametrize(
    ("error_type", "error_code", "description", "status"),
    [
        (RemoteFileInvalidUrlError, "remote_file_invalid_url", "The remote file URL is invalid.", 400),
        (RemoteFileUrlBlockedError, "remote_file_url_blocked", "The remote file URL is not allowed.", 400),
        (RemoteFileNotFoundError, "remote_file_not_found", "The remote file could not be found.", 404),
        (
            RemoteFileAccessDeniedError,
            "remote_file_access_denied",
            "The remote file cannot be accessed without authorization.",
            400,
        ),
        (
            RemoteFileUnavailableError,
            "remote_file_unavailable",
            "The remote file is temporarily unavailable.",
            502,
        ),
        (
            RemoteFileInvalidResponseError,
            "remote_file_invalid_response",
            "The remote file server returned an invalid response.",
            502,
        ),
    ],
)
def test_remote_file_errors(
    error_type: type[BaseHTTPException],
    error_code: str,
    description: str,
    status: int,
) -> None:
    error = error_type()

    assert error.code == status
    assert error.error_code == error_code
    assert error.description == description
    assert error.data == {"code": error_code, "message": description, "status": status}


class TestFileTooLargeError:
    def test_defaults(self) -> None:
        error = FileTooLargeError()

        assert error.code == 413
        assert error.error_code == "file_too_large"
        assert error.description == "File size exceeded. {message}"


class TestUnsupportedFileTypeError:
    def test_defaults(self) -> None:
        error = UnsupportedFileTypeError()

        assert error.code == 415
        assert error.error_code == "unsupported_file_type"
        assert error.description == "File type not allowed."


class TestBlockedFileExtensionError:
    def test_defaults(self) -> None:
        error = BlockedFileExtensionError()

        assert error.code == 400
        assert error.error_code == "file_extension_blocked"
        assert error.description == "The file extension is blocked for security reasons."


class TestTooManyFilesError:
    def test_defaults(self) -> None:
        error = TooManyFilesError()

        assert error.code == 400
        assert error.error_code == "too_many_files"
        assert error.description == "Only one file is allowed."


class TestNoFileUploadedError:
    def test_defaults(self) -> None:
        error = NoFileUploadedError()

        assert error.code == 400
        assert error.error_code == "no_file_uploaded"
        assert error.description == "Please upload your file."


@pytest.mark.parametrize("surface", ["console", "service_api"])
@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        ("annotation", 404, "not_found"),
        ("dataset", 404, "not_found"),
        ("document", 404, "not_found"),
        ("source", 404, "not_found"),
        ("permission", 403, "forbidden"),
    ],
)
def test_resource_domain_failures_keep_http_contract(surface: str, kind: str, status: int, code: str) -> None:
    """Both API surfaces preserve the declared status and code for domain failures."""
    from importlib import import_module

    from flask import Flask
    from flask_restx import Resource

    from libs.external_api import ExternalApi
    from services.annotation.errors import AnnotationResourceNotFoundError
    from services.errors.dataset import DatasetNotFoundError
    from services.errors.document import DocumentAccessDeniedError, DocumentNotFoundError, DocumentSourceNotFoundError

    failures = {
        "annotation": AnnotationResourceNotFoundError,
        "dataset": DatasetNotFoundError,
        "document": DocumentNotFoundError,
        "source": DocumentSourceNotFoundError,
        "permission": DocumentAccessDeniedError,
    }
    domain_error = failures[kind]("resource unavailable")
    app = Flask(__name__)
    app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
    api = ExternalApi(app)
    # Exercise the production surface's handlers and ordering, including the generic catch-all.
    api.error_handlers = import_module(f"controllers.{surface}").api.error_handlers.copy()

    class Failure(Resource):
        def get(self) -> ResponseReturnValue:
            raise domain_error

    api.add_resource(Failure, "/failure")
    response = app.test_client().get("/failure")
    assert response.status_code == status
    assert response.json == {"code": code, "status": status, "message": "resource unavailable"}


@pytest.mark.parametrize("error", [Forbidden("Access denied"), NoFileUploadedError()])
def test_unexpected_error_preserves_http_exception(error: Exception) -> None:
    with pytest.raises(type(error)) as raised:
        raise_unexpected_error(error, message="Request failed")

    assert raised.value is error


def test_unexpected_error_sanitizes_internal_details_and_keeps_cause() -> None:
    error = RuntimeError("private backend detail")
    with pytest.raises(InternalServerError) as raised:
        raise_unexpected_error(error, message="Request failed")

    assert raised.value.__cause__ is error
    assert raised.value.code == 500
    assert raised.value.description is not None
    assert str(error) not in raised.value.description
