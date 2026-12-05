"""A browser returning from a pre-upgrade Console authorization can safely start a new attempt."""

from collections.abc import Callable

import pytest
from flask import Flask
from flask_restx import Api
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.datasets.rag_pipeline.datasource_auth import DatasourceOAuthCallback
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from services.plugin.oauth_service import OAuthProxyService
from tests.helpers.unit.oauth_proxy import ProxyCache


@pytest.mark.parametrize("state_query", ["", "&state=provider-state"])
def test_older_cookie_cannot_write_a_grant_and_offers_a_fresh_start(
    state_query: str,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    console = "https://console.example.test/dify"
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, CONSOLE_WEB_URL=console)
    app = Flask(__name__)
    api = Api(app)
    root = "/console/api/oauth/plugin/"
    api.add_resource(DatasourceOAuthCallback, root + "<path:provider_id>/datasource/callback")
    app.extensions["application_services"] = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_transport[0],
    )
    cache = ProxyCache()
    monkeypatch.setattr("services.plugin.oauth_service.redis_client", cache)
    monkeypatch.setattr("services.end_user_connection_oauth_adapters.redis_client", cache)
    nonce = OAuthProxyService.create_proxy_context("actor", "workspace", "org/example", "source")
    prior = cache.values.copy()
    client = app.test_client()
    client.set_cookie("context_id", nonce)
    response = client.get(
        f"{root}org/example/source/datasource/callback?code=unused-code{state_query}",
        headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
    )

    assert response.status_code == 403
    assert response.mimetype == "text/html"
    page = response.get_data(as_text=True)
    assert f'href="{console}/integrations/data-source"' in page
    assert "unused-code" not in page
    assert nonce not in page
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.cache_control.no_store
    assert cache.values == prior
