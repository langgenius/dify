import pytest
from flask import Blueprint, Flask
from pytest_mock import MockerFixture
from werkzeug.exceptions import Forbidden, ServiceUnavailable

from controllers.common.app_access_error import register_app_access_error_metadata
from controllers.web import site as site_module
from extensions.ext_application_services import ApplicationServices
from libs.external_api import ExternalApi
from models.enums import EndUserType
from models.model import App, EndUser
from services.web_app_runtime_query_service import WebAppRuntimeUnavailableError
from tests.helpers.unit.config_override import apply_config_overrides

_SITE_APP: Flask | None = None


def _get_site_app() -> Flask:
    global _SITE_APP
    if _SITE_APP is None:
        app = Flask(__name__)
        app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
        bp = Blueprint("site_fixture", __name__, url_prefix="/api")
        register_app_access_error_metadata(bp, surface="web")
        api = ExternalApi(bp)
        api.add_resource(site_module.AppSiteApi, "/site")
        app.register_blueprint(bp)
        _SITE_APP = app
    return _SITE_APP


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (WebAppRuntimeUnavailableError("Site not found"), 404),
        (ServiceUnavailable("dependency unavailable"), 503),
        (Forbidden("business permission denied"), 403),
        (RuntimeError("programming bug"), 500),
    ],
)
def test_site_final_response_only_reclassifies_terminal_runtime_failure(
    failure: Exception,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    account_application_services: ApplicationServices,
) -> None:
    from controllers.web import wraps

    app = _get_site_app()
    mocker.patch.object(account_application_services.web_app_runtime, "get_bootstrap", side_effect=failure)
    monkeypatch.setattr(site_module, "application_services", lambda: account_application_services)
    monkeypatch.setattr(
        wraps,
        "decode_jwt_token",
        lambda: (
            App(id="fixture-app"),
            EndUser(id="fixture-user", tenant_id="fixture-tenant", type=EndUserType.BROWSER),
        ),
    )
    apply_config_overrides(monkeypatch, NETWORK_ACCESS_TRUSTED_PROXY_CIDRS="172.18.0.0/16")
    response = app.test_client().get("/api/site", environ_overrides={"REMOTE_ADDR": "203.0.113.42"})
    assert response.status_code == status
    if status == 404:
        assert (
            response.data
            == b'{"client_ip":"203.0.113.42","code":"app_not_found","message":"App not found.","status":404}'
        )
        assert response.headers["Content-Type"] == "application/json"
        assert response.headers["Cache-Control"] == "no-store"
    else:
        assert response.get_json()["code"] != "app_not_found"
        assert "client_ip" not in response.get_json()
