"""Unit tests for controllers.web.feature endpoints."""

import pytest
from flask import Flask

from controllers.console import bp as console_bp
from controllers.web import bp as web_bp
from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from tests.helpers.unit.config_override import apply_config_overrides

_FEATURE_APP: Flask | None = None


def _get_feature_app() -> Flask:
    global _FEATURE_APP
    if _FEATURE_APP is None:
        app = Flask(__name__)
        app.register_blueprint(web_bp)
        app.register_blueprint(console_bp)
        _FEATURE_APP = app
    return _FEATURE_APP


@pytest.mark.parametrize("login_enabled", [True, False])
@pytest.mark.parametrize("console_url", ["https://console.example.com", "https://console.example.com/base///", ""])
def test_public_system_features_exposes_web_console_url(
    monkeypatch: pytest.MonkeyPatch,
    account_application_services: ApplicationServices,
    login_enabled: bool,
    console_url: str,
) -> None:
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=login_enabled,
        CONSOLE_WEB_URL=console_url,
        LOGIN_DISABLED=False,
    )
    app = _get_feature_app()
    monkeypatch.setitem(app.extensions, "application_services", account_application_services)
    client = app.test_client()

    response = client.get("/api/system-features")
    console_response = client.get("/console/api/system-features")

    assert response.status_code == console_response.status_code == 200
    payload = response.get_json()
    console_payload = console_response.get_json()
    console_payload.pop("webapp_url")
    assert payload == {
        **console_payload,
        "console_web_url": console_url.rstrip("/"),
    }
    assert "account_login_url" not in payload
    assert "account_login_url" not in console_response.get_json()
    assert "console_web_url" not in console_response.get_json()
    assert "webapp_url" not in payload
    assert "Set-Cookie" not in response.headers
    assert client.get("/api/account/profile").status_code == 401
