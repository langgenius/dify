import httpx
import pytest

from configs import dify_config
from core.helper import ssrf_proxy
from dify_app import DifyApp
from extensions import ext_fastopenapi
from extensions.ext_application_services import ApplicationServices
from tests.helpers.unit.config_override import config_overrides_context


@pytest.fixture
def app() -> DifyApp:
    """Register the FastOpenAPI routes with no account or workspace."""
    app = DifyApp(__name__)
    app.config["TESTING"] = True
    ext_fastopenapi.init_app(app)
    return app


def test_console_ping_fastopenapi_returns_pong(app: DifyApp) -> None:
    """Ping must remain independent of application services."""
    response = app.test_client().get("/console/api/ping")

    assert response.status_code == 200
    assert response.get_json() == {"result": "pong"}


def test_console_version_disabled(app: DifyApp, account_application_services: ApplicationServices) -> None:
    """Anonymous callers receive the installed version when checking is disabled."""
    with config_overrides_context(CHECK_UPDATE_URL=""):
        app.extensions["application_services"] = account_application_services
        response = app.test_client().get("/console/api/version", query_string={"current_version": "0.0.0"})

    assert response.status_code == 200
    assert response.get_json() == {"version": dify_config.project.version, "release_notes": ""}


def test_console_version_update(
    app: DifyApp, account_application_services: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A configured URL must receive one protected request with the original timeout and query."""
    calls: list[tuple[str, dict[str, object]]] = []

    def get(url: str, **kwargs: object) -> httpx.Response:
        calls.append((url, kwargs))
        return httpx.Response(200, json={"version": "3.0", "releaseNotes": "News"})

    monkeypatch.setattr(ssrf_proxy, "get", get)
    with config_overrides_context(CHECK_UPDATE_URL="https://example.org"):
        app.extensions["application_services"] = account_application_services
        response = app.test_client().get("/console/api/version?current_version=1.0")

    assert response.status_code == 200
    assert response.get_json() == {"version": "3.0", "release_notes": "News"}
    assert calls == [
        (
            "https://example.org",
            {
                "params": {"current_version": "1.0"},
                "timeout": httpx.Timeout(10, connect=3),
                "max_retries": 0,
                "ssl_verify": True,
            },
        )
    ]
