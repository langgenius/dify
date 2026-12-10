"""The openapi server and a third resource, Notes, beside the knowledge server on one authorization server."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from services.authorization_server.contracts import (
    BearerVerifier,
    ConsentForm,
    ConsentSection,
    Reach,
    ResourcePolicy,
    ResourceSpec,
    utcnow,
)
from services.authorization_server.registry import ProtectedResource
from services.authorization_server.tokens import GrantStore
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy
from tests.helpers.unit.knowledge_agent import (
    SETTINGS,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    issue_tokens,
    knowledge_agent_world,
    token_verifier,
)

NOTES = ResourceSpec(
    path="/mcp/notes",
    aliases=(),
    name="Notes",
    scopes=("notes:read", "notes:write"),
    default_scope="notes:read",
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

    @override
    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[ConsentSection, Mapping[str, object]]:
        return {}

    @override
    def check_consent(self, *, account_id: str, tenant_id: str, section: ConsentSection, answer: object) -> object:
        return None

    @override
    def on_grant_created(self, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _no_bearer_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("libs.oauth_bearer.enforce_bearer_rate_limit", lambda _hash: None)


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
        ProtectedResource(
            spec=OPENAPI_RESOURCE,
            policy=OpenApiResourcePolicy(enabled=lambda: openapi.on),
            tokens=GrantStore(spec=OPENAPI_RESOURCE, settings=SETTINGS, redis_client=redis, clock=utcnow),
        ),
        ProtectedResource(
            spec=NOTES,
            policy=notes,
            tokens=GrantStore(spec=NOTES, settings=SETTINGS, redis_client=redis, clock=utcnow),
        ),
    ]
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=resources) as built:
        yield built


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)


@pytest.fixture
def verifier(world: World) -> BearerVerifier:
    return token_verifier(world)
