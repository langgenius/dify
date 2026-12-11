"""The MCP sign-in and knowledge-agent composition: one registry, one access policy, no KnowledgeFS needed to start."""

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.authorization_server import (
    AuthorizationServerServices,
    build_authorization_server_services,
)
from extensions.application_services.knowledge_agent import (
    KnowledgeAgentServices,
    build_knowledge_agent_connections,
    build_knowledge_agent_policy,
    build_knowledge_agent_services,
)
from extensions.application_services.knowledge_fs import build_knowledge_fs_services
from extensions.ext_redis import redis_client
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import KNOWLEDGE_FS_FEATURES, knowledge_fs_features
from tests.helpers.unit.knowledge_fs_console import RecordingStorage
from tests.unit_tests.controllers.console.knowledge_fs.uploads_cases import RecordingFileCreator


def _build(sessions: sessionmaker[Session]) -> tuple[AuthorizationServerServices, KnowledgeAgentServices]:
    connections = build_knowledge_agent_connections(database_client=sessions)
    policy = build_knowledge_agent_policy(database_client=sessions, connections=connections)
    authorization_server = build_authorization_server_services(
        database_client=sessions,
        redis=redis_client,
        knowledge_policy=policy,
        knowledge_connections=connections,
        workspaces=WorkspaceRepository(session_factory=sessions),
    )
    knowledge_fs = build_knowledge_fs_services(
        database_client=sessions, files=RecordingFileCreator(session_maker=sessions, storage=RecordingStorage())
    )
    knowledge_agent = build_knowledge_agent_services(
        database_client=sessions,
        policy=policy,
        connections=connections,
        accounts=SQLAlchemyAccountRepository(session_factory=sessions),
        roles=WorkspaceRepository(session_factory=sessions),
        authorization_server=authorization_server,
        document_detail=knowledge_fs.document_detail,
        documents=knowledge_fs.documents,
        tidy=knowledge_fs.tidy,
    )
    return authorization_server, knowledge_agent


def test_the_mcp_server_needs_knowledge_fs_only_when_a_request_reaches_it(
    config_overrides: Callable[..., None], sqlite_session_factory: sessionmaker[Session]
) -> None:
    config_overrides(KNOWLEDGE_FS_BASE_URL=None)

    _, knowledge_agent = _build(sqlite_session_factory)

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        knowledge_agent.create_mcp_server("https://dify.test/")


def test_the_knowledge_server_and_its_console_share_one_switch(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=True))
    config_overrides(KNOWLEDGE_AGENT_ACCESS_ENABLED=True)
    authorization_server, knowledge_agent = _build(sqlite_session_factory)
    knowledge = authorization_server.resources.served(KNOWLEDGE_RESOURCE.path).policy

    def offered() -> tuple[bool, bool]:
        return knowledge.enabled(), knowledge_agent.policy.deployment_enabled()

    assert offered() == (True, True)
    config_overrides(KNOWLEDGE_AGENT_ACCESS_ENABLED=False)
    assert offered() == (False, False)
    config_overrides(KNOWLEDGE_AGENT_ACCESS_ENABLED=True)
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=False))
    assert offered() == (False, False)


@pytest.mark.parametrize("switch", ["OPENAPI_ENABLED", "ENABLE_OAUTH_BEARER", "OPENAPI_MCP_ENABLED"])
def test_the_openapi_server_is_offered_while_every_switch_is_on(
    config_overrides: Callable[..., None], sqlite_session_factory: sessionmaker[Session], switch: str
) -> None:
    config_overrides(OPENAPI_ENABLED=True, ENABLE_OAUTH_BEARER=True, OPENAPI_MCP_ENABLED=True)
    authorization_server, _ = _build(sqlite_session_factory)
    openapi = authorization_server.resources.served(OPENAPI_RESOURCE.path).policy

    def offered() -> tuple[bool, bool]:
        return openapi.enabled(), authorization_server.openapi_mcp.describe("https://dify.test/").available

    assert offered() == (True, True)
    config_overrides(**{switch: False})
    assert offered() == (False, False)


@pytest.mark.parametrize(
    ("api_url", "web_url", "configured", "authorize"),
    [
        ("https://api.dify.test", "https://cloud.dify.test", True, "https://cloud.dify.test/account/mcp/authorize"),
        ("https://api.dify.test", "", False, "http://localhost:5001/account/mcp/authorize"),
        ("", "", False, "http://localhost:5001/account/mcp/authorize"),
    ],
)
def test_public_urls_come_from_configuration_and_fall_back_to_the_request_host(
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    api_url: str,
    web_url: str,
    configured: bool,
    authorize: str,
) -> None:
    config_overrides(SERVICE_API_URL=api_url, CONSOLE_WEB_URL=web_url)

    urls = _build(sqlite_session_factory)[0].urls

    assert urls.configured is configured
    assert urls.for_request("http://localhost:5001/").authorize == authorize
