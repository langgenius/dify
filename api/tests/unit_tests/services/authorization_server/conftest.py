"""The openapi server and a third resource, Notes, beside the knowledge server on one authorization server."""

from __future__ import annotations

from collections.abc import Iterator
from typing import override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from services.authorization_server.contracts import (
    BearerVerifier,
    ConsentForm,
    Reach,
    ResourcePolicy,
    ResourceSpec,
)
from services.authorization_server.registry import ProtectedResource
from tests.helpers.unit.knowledge_agent import (
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    issue_tokens,
    knowledge_agent_world,
    openapi_server,
)

NOTES = ResourceSpec(
    path="/mcp/notes",
    aliases=(),
    name="Notes",
    scopes=("notes:read", "notes:write"),
    consent=ConsentForm(reaches=(Reach.WORKSPACE, Reach.ALL)),
    token_row_client_id="notes",
    audit_grant_created="notes.created",
    audit_grant_revoked="notes.revoked",
)
NOTES_URL = URLS.resource_url(NOTES.path)


class NotesPolicy(ResourcePolicy):
    def __init__(self) -> None:
        self.switch = DeploymentSwitch()

    @override
    def enabled(self) -> bool:
        return self.switch.on


@pytest.fixture
def notes() -> NotesPolicy:
    return NotesPolicy()


@pytest.fixture
def openapi() -> DeploymentSwitch:
    return DeploymentSwitch()


@pytest.fixture
def world(
    sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy, openapi: DeploymentSwitch
) -> Iterator[World]:
    redis = FakeRedis()
    resources = [
        openapi_server(switch=openapi),
        ProtectedResource(spec=NOTES, policy=notes),
    ]
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=resources) as built:
        yield built


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)


@pytest.fixture
def verifier(world: World) -> BearerVerifier:
    return world.verifier
