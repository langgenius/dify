"""Root-level OAuth discovery over the authorization server as the deployment registers it."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from controllers import well_known
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import (
    KNOWLEDGE_FS_FEATURES,
    deployment_application_services,
    knowledge_fs_features,
)


@pytest.fixture
def client(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> FlaskClient:
    """Discovery over the deployment's own composition, rebuilt per request so a test can reconfigure it."""
    monkeypatch.setattr(
        well_known, "application_services", lambda: deployment_application_services(sqlite_session_factory)
    )
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=True))
    config_overrides(
        KNOWLEDGE_AGENT_ACCESS_ENABLED=True,
        SERVICE_API_URL="https://dify.test",
        CONSOLE_WEB_URL="https://cloud.dify.test",
    )
    root = Flask(__name__)
    root.register_blueprint(well_known.bp)
    return root.test_client()


@pytest.mark.parametrize(
    ("document", "resource"),
    [
        ("/.well-known/oauth-protected-resource", "https://dify.test/mcp/knowledge"),
        ("/.well-known/oauth-protected-resource/mcp/knowledge", "https://dify.test/mcp/knowledge"),
        (
            "/.well-known/oauth-protected-resource/openapi/v1/mcp/knowledge",
            "https://dify.test/openapi/v1/mcp/knowledge",
        ),
        ("/.well-known/oauth-protected-resource/openapi/v1/mcp", "https://dify.test/openapi/v1/mcp"),
    ],
)
def test_every_path_and_alias_has_its_own_discovery_document(client: FlaskClient, document: str, resource: str) -> None:
    body = client.get(document).get_json()
    assert body["resource"] == resource
    assert body["authorization_servers"] == ["https://dify.test"]


def test_server_metadata_keeps_the_issuer_and_names_the_canonical_endpoints(client: FlaskClient) -> None:
    body = client.get("/.well-known/oauth-authorization-server").get_json()
    assert body["issuer"] == "https://dify.test"
    assert body["token_endpoint"] == "https://dify.test/openapi/v1/oauth/token"
    assert body["scopes_supported"] == ["knowledge:read", "openapi:read", "openapi:write"]


def test_discovery_documents(client: FlaskClient, config_overrides: Callable[..., None]) -> None:
    resource = json.loads(client.get("/.well-known/oauth-protected-resource/mcp/knowledge").get_data())
    server = json.loads(client.get("/.well-known/oauth-authorization-server").get_data())
    assert server["authorization_endpoint"] == "https://cloud.dify.test/account/mcp/authorize"
    assert json.loads(client.get("/.well-known/oauth-protected-resource").get_data()) == resource
    assert client.get("/.well-known/oauth-protected-resource/mcp/other").status_code == 404
    config_overrides(KNOWLEDGE_AGENT_ACCESS_ENABLED=False)
    for path in ("oauth-protected-resource", "oauth-protected-resource/mcp/knowledge"):
        assert client.get(f"/.well-known/{path}").status_code == 404
    # The openapi server still signs in through the same authorization server.
    assert client.get("/.well-known/oauth-authorization-server").status_code == 200
    config_overrides(OPENAPI_MCP_ENABLED=False)
    assert client.get("/.well-known/oauth-authorization-server").status_code == 404


def test_knowledge_discovery_is_a_404_while_agent_knowledge_base_is_off(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: with KnowledgeFS off, clients were sent to a consent page with no knowledge bases to list."""
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=False))
    for path in ("oauth-protected-resource/mcp/knowledge", "oauth-protected-resource/openapi/v1/mcp/knowledge"):
        assert client.get(f"/.well-known/{path}").status_code == 404
    assert client.get("/.well-known/oauth-authorization-server").status_code == 200


def test_discovery_built_from_the_host_header_is_not_cacheable(
    client: FlaskClient, config_overrides: Callable[..., None]
) -> None:
    """Regression: a Host-derived document was served `Cache-Control: public` for an hour."""

    def discover() -> tuple[TestResponse, TestResponse]:
        base_url = "http://localhost:5001"
        return (
            client.get("/.well-known/oauth-protected-resource/mcp/knowledge", base_url=base_url),
            client.get("/.well-known/oauth-authorization-server", base_url=base_url),
        )

    for api_url, web_url, cacheable in (
        ("", "", False),
        ("https://dify.test", "", False),
        ("", "https://cloud.dify.test", False),
        ("https://dify.test", "https://cloud.dify.test", True),
    ):
        config_overrides(SERVICE_API_URL=api_url, CONSOLE_WEB_URL=web_url)
        for response in discover():
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == ("public, max-age=3600" if cacheable else "no-store")
    # Unconfigured deployments still answer for the host that asked.
    config_overrides(SERVICE_API_URL="", CONSOLE_WEB_URL="")
    resource, server = discover()
    assert json.loads(resource.get_data())["resource"] == "http://localhost:5001/mcp/knowledge"
    assert json.loads(server.get_data())["issuer"] == "http://localhost:5001"


def test_the_documents_keep_their_fields_in_order(client: FlaskClient) -> None:
    resource = client.get("/.well-known/oauth-protected-resource/openapi/v1/mcp")
    assert resource.get_data(as_text=True) == json.dumps(
        {
            "resource": "https://dify.test/openapi/v1/mcp",
            "authorization_servers": ["https://dify.test"],
            "bearer_methods_supported": ["header"],
            "resource_name": OPENAPI_RESOURCE.name,
            "scopes_supported": ["openapi:read", "openapi:write"],
        }
    )
    server = client.get("/.well-known/oauth-authorization-server")
    assert server.get_data(as_text=True) == json.dumps(
        {
            "issuer": "https://dify.test",
            "authorization_endpoint": "https://cloud.dify.test/account/mcp/authorize",
            "token_endpoint": "https://dify.test/openapi/v1/oauth/token",
            "registration_endpoint": "https://dify.test/openapi/v1/oauth/register",
            "revocation_endpoint": "https://dify.test/openapi/v1/oauth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": ["knowledge:read", "openapi:read", "openapi:write"],
            "client_id_metadata_document_supported": True,
            "authorization_response_iss_parameter_supported": True,
        }
    )
