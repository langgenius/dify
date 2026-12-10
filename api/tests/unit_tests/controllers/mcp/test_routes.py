"""The canonical MCP sign-in and knowledge URLs, and the old URLs kept as aliases on the same handlers."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

import controllers.mcp.knowledge_agent as knowledge_route
from dify_app import DifyApp
from extensions import ext_blueprints
from tests.helpers.unit.blueprints import BLUEPRINT_MODULES, replace_blueprints
from tests.helpers.unit.knowledge_agent import (
    INITIALIZE,
    URLS,
    DeploymentSwitch,
    FakeKnowledgeFacade,
    FakeKnowledgeRuntime,
    FakeRedis,
    World,
    bearer,
    issue_tokens,
    knowledge_agent_world,
    knowledge_application_services,
    knowledge_fs_features,
    openapi_server,
)

# The knowledge route answers RFC 6750 bodies (`error`, `error_description`), not the surface's error model.
OAUTH_ERROR_BODY = pytest.mark.allow_error_contract_violations


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    redis = FakeRedis()
    openapi = openapi_server(redis, switch=DeploymentSwitch())
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=[openapi]) as built:
        yield built


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)


@pytest.fixture
def app(world: World, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> Flask:
    """The deployment's blueprints with openapi off; the knowledge route runs over the world's service."""
    config_overrides(OPENAPI_ENABLED=False, KNOWLEDGE_AGENT_ACCESS_ENABLED=True, SERVICE_API_URL=URLS.issuer)
    replace_blueprints(monkeypatch, (module for module in BLUEPRINT_MODULES if module != "controllers.mcp"))
    monkeypatch.setattr("services.knowledge_agent.authentication.enforce_bearer_rate_limit", lambda _hash: None)
    facade = FakeKnowledgeFacade()
    monkeypatch.setattr(knowledge_route, "knowledge_agent_access_service", lambda: world.service)
    monkeypatch.setattr(knowledge_route, "get_knowledge_fs_features", lambda: knowledge_fs_features(enabled=True))
    monkeypatch.setattr(knowledge_route, "get_knowledge_fs_runtime", lambda _maker: FakeKnowledgeRuntime(facade=facade))
    monkeypatch.setattr(knowledge_route, "application_services", lambda: knowledge_application_services(facade))
    built = DifyApp(__name__)
    built.config["TESTING"] = True
    ext_blueprints.init_app(built)
    return built


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.mark.parametrize(
    ("canonical", "alias"),
    [
        ("/openapi/v1/oauth/register", "/mcp/knowledge/oauth/register"),
        ("/openapi/v1/oauth/token", "/mcp/knowledge/oauth/token"),
        ("/openapi/v1/oauth/revoke", "/mcp/knowledge/oauth/revoke"),
        ("/openapi/v1/mcp/knowledge", "/mcp/knowledge"),
    ],
)
def test_an_old_url_is_the_same_handler_and_both_exist_with_openapi_off(app: Flask, canonical: str, alias: str) -> None:
    handlers = {
        rule.rule: vars(app.view_functions[rule.endpoint]).get("view_class") for rule in app.url_map.iter_rules()
    }
    assert handlers[canonical] is not None
    assert handlers[canonical] is handlers[alias]
    assert "/openapi/v1/mcp" not in handlers


@OAUTH_ERROR_BODY
@pytest.mark.parametrize("path", ["/mcp/knowledge", "/openapi/v1/mcp/knowledge"])
def test_the_knowledge_401_points_at_the_document_of_the_path_that_was_called(client: FlaskClient, path: str) -> None:
    header = client.post(path, json=INITIALIZE).headers["WWW-Authenticate"]
    assert f'resource_metadata="https://dify.test/.well-known/oauth-protected-resource{path}"' in header
    assert 'scope="knowledge:read"' in header


def test_one_grant_works_on_both_knowledge_urls(client: FlaskClient, tokens: dict[str, str]) -> None:
    for path in ("/mcp/knowledge", "/openapi/v1/mcp/knowledge"):
        assert client.post(path, json=INITIALIZE, headers=bearer(tokens["knowledge_dfoa"])).status_code == 200
