"""Refresh at the token endpoint: what the server checks before the grant store, and what it answers with."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import utc_now
from libs.hashing import sha256_hex
from models.oauth import OAuthRefreshToken
from repositories.oauth.client_repository import SQLAlchemyOAuthClientRepository
from services.authorization_server.adapters import RedisAuthorizationCodeStore, RedisRegistrationRateLimit
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import Connection, ResourceSpec, RevocationReason
from services.authorization_server.errors import CONNECTIONS_UNAVAILABLE, OAuthError
from services.authorization_server.ports import (
    GrantRepository,
    NewGrant,
    OAuthConnection,
    RefreshRefusal,
    RefreshRotation,
    RotatedGrant,
    StoredSecret,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import (
    SETTINGS,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    authorize,
    exchange,
    http_status,
    openapi_server,
    register,
)
from tests.unit_tests.services.authorization_server.conftest import NOTES, NOTES_URL, NotesPolicy

CLIENT_ID = "dcr_client"


def _unexpected(operation: str, *arguments: object) -> AssertionError:
    return AssertionError(f"a refresh does not {operation}: {arguments!r}")


class RefreshOnlyGrants(GrantRepository):
    """A grant store whose refresh tokens all belong to ``path``; rotating answers ``outcome``."""

    def __init__(self, *, path: str | None, outcome: RotatedGrant | RefreshRefusal) -> None:
        self.path = path
        self.outcome = outcome
        self.looked_up: list[str] = []
        self.rotations: list[RefreshRotation] = []

    def refresh_token_resource(self, token_hash: str) -> str | None:
        self.looked_up.append(token_hash)
        return self.path

    def rotate_refresh(self, rotation: RefreshRotation) -> RotatedGrant | RefreshRefusal:
        self.rotations.append(rotation)
        return self.outcome

    def connect(self, connection: OAuthConnection) -> tuple[str, ...]:
        raise _unexpected("store a grant", connection)

    def issue_personal(self, spec: ResourceSpec, grant: NewGrant, access: StoredSecret) -> None:
        raise _unexpected("store a grant", spec, grant, access)

    def revoke(self, grant_ids: Sequence[str], *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        raise _unexpected("end a grant itself", grant_ids, resources, reason)

    def revoke_by_token(self, token_hash: str, *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        raise _unexpected("revoke by token", token_hash, resources, reason)

    def revoke_owned(
        self, *, account_id: str, grant_id: str, resources: Sequence[ResourceSpec], reason: RevocationReason
    ) -> bool:
        raise _unexpected("disconnect", account_id, grant_id, resources, reason)

    def account_connections(
        self, *, account_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        raise _unexpected("list", account_id, resources, now)

    def workspace_connections(
        self, *, tenant_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        raise _unexpected("list", tenant_id, resources, now)


class NoWorkspaces:
    def names_by_ids(self, workspace_ids: Sequence[str]) -> dict[str, str]:
        raise _unexpected("name workspaces", workspace_ids)


def _server(sessions: sessionmaker[Session], grants: GrantRepository, notes: NotesPolicy) -> AuthorizationServer:
    """Notes beside an enabled openapi server, so the endpoint is open while Notes alone may be off."""
    openapi = openapi_server(switch=DeploymentSwitch())
    redis = FakeRedis()
    return AuthorizationServer(
        settings=SETTINGS,
        resources=ResourceRegistry([ProtectedResource(spec=NOTES, policy=notes), openapi], default=openapi),
        grants=grants,
        codes=RedisAuthorizationCodeStore(redis),
        clients=ClientRegistry(
            settings=SETTINGS,
            clients=SQLAlchemyOAuthClientRepository(session_factory=sessions),
            rate_limit=RedisRegistrationRateLimit(redis),
            fetch_client_metadata=None,
            clock=utc_now,
        ),
        workspaces=NoWorkspaces(),
        clock=utc_now,
    )


def _refresh(server: AuthorizationServer, **form: str) -> dict[str, object]:
    return server.exchange_token({"grant_type": "refresh_token", "refresh_token": "dfor_x", **form}, URLS)


def test_a_refresh_token_of_no_registered_server_is_invalid_without_locking(
    sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy
) -> None:
    grants = RefreshOnlyGrants(path=None, outcome=RotatedGrant(scope="notes:read"))
    with pytest.raises(OAuthError) as refused:
        _refresh(_server(sqlite_session_factory, grants, notes), client_id=CLIENT_ID)
    assert (refused.value.code, refused.value.message) == ("invalid_grant", "The refresh token is invalid")
    assert grants.rotations == []


def test_a_refresh_for_a_server_that_is_off_is_unavailable_before_the_grant_is_read(
    sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy
) -> None:
    notes.switch.on = False
    grants = RefreshOnlyGrants(path=NOTES.path, outcome=RefreshRefusal.INVALID)
    with pytest.raises(OAuthError) as refused:
        _refresh(_server(sqlite_session_factory, grants, notes), client_id=CLIENT_ID)
    assert (refused.value.code, refused.value.message) == ("invalid_request", CONNECTIONS_UNAVAILABLE)
    assert grants.rotations == []


@pytest.mark.parametrize("refusal", list(RefreshRefusal))
def test_each_refusal_of_the_store_is_answered_with_its_oauth_error(
    sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy, refusal: RefreshRefusal
) -> None:
    grants = RefreshOnlyGrants(path=NOTES.path, outcome=refusal)
    with pytest.raises(OAuthError) as refused:
        _refresh(_server(sqlite_session_factory, grants, notes), client_id=CLIENT_ID)
    assert (refused.value.code, refused.value.message, http_status(refused.value)) == (
        refusal.code,
        refusal.message,
        400,
    )


@pytest.mark.parametrize(
    ("resource", "names_resource"),
    [(None, True), (NOTES_URL, True), (URLS.resource_url(OPENAPI_RESOURCE.path), False)],
)
def test_a_rotation_hands_the_store_the_new_pair_and_whether_the_request_names_the_server(
    sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy, resource: str | None, names_resource: bool
) -> None:
    grants = RefreshOnlyGrants(path=NOTES.path, outcome=RotatedGrant(scope="notes:read"))
    form = {"client_id": CLIENT_ID} | ({"resource": resource} if resource else {})
    reply = _refresh(_server(sqlite_session_factory, grants, notes), **form)
    (rotation,) = grants.rotations
    assert (rotation.spec, rotation.token_hash, rotation.client_id, rotation.names_resource) == (
        NOTES,
        sha256_hex("dfor_x"),
        CLIENT_ID,
        names_resource,
    )
    assert reply["scope"] == "notes:read"
    assert rotation.access.token_hash == sha256_hex(str(reply["access_token"]))
    assert rotation.refresh.token_hash == sha256_hex(str(reply["refresh_token"]))


def test_a_legacy_refresh_token_is_upgraded_to_the_new_pair(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    legacy = "dfokr_" + secrets.token_urlsafe(32)
    with world.sessions.begin() as session:
        row = session.scalars(select(OAuthRefreshToken)).one()
        row.token_hash = sha256_hex(legacy)
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": legacy, "client_id": client_id}, URLS
    )
    assert rotated["access_token"].startswith("dfoa_")
    assert rotated["refresh_token"].startswith("dfor_")
    assert issued["access_token"].startswith("dfoa_")
