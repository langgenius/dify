import pytest
from flask import Flask
from flask.typing import ResponseReturnValue
from flask_restx import Api, Resource
from werkzeug.exceptions import Forbidden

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
