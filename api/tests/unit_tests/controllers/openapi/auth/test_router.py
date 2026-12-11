from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import NoReturn

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden, NotFound, ServiceUnavailable, Unauthorized

from constants.oauth_bearer import TokenType
from controllers.openapi._catalog import CATALOG_HEADER, catalog_for
from controllers.openapi.auth import router as router_module
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import Requirement
from controllers.openapi.auth.router import INVALID_BEARER, subject_router
from controllers.openapi.auth.spec import CatalogMeta, EndpointSpec, Kind
from controllers.openapi.auth.subjects import AccountSubject
from enums import DeploymentEdition
from models import Account
from models.oauth import OAuthAccessToken
from services.entities.feature_entities import (
    LicenseStatus,
)
from tests.helpers.unit.controllers.openapi.auth._world import (
    ACCOUNT_ID,
    GRANT_ACCESS_SERVICES,
    MOUNT,
    PROBE,
    admit_for_real,
    make_account,
    make_auth,
    mount_probe,
    openapi_verifier,
    persist,
    seed_token,
    system_features,
    unlimited_bearers,
    verifying_with,
)

ROUTER = "controllers.openapi.auth.router"
FEATURES = "controllers.openapi.auth.requirements.SystemFeatureService.get_public_system_features"
ENTERPRISE_ONLY = frozenset({DeploymentEdition.ENTERPRISE})


def never_reached(*_args: object, **_kwargs: object) -> NoReturn:
    raise AssertionError("reached a step the router should have answered before")


def _verifies_for_real(monkeypatch: pytest.MonkeyPatch, sessions: sessionmaker[Session]) -> None:
    unlimited_bearers(monkeypatch)
    monkeypatch.setattr(GRANT_ACCESS_SERVICES, lambda: verifying_with(openapi_verifier(sessions)))


def _guard(
    view: Callable[..., object],
    *,
    requirements: tuple[Requirement, ...] = (),
    edition: frozenset[DeploymentEdition] | None = None,
) -> Callable[..., object]:
    return subject_router.guard(
        EndpointSpec(
            requirements=requirements,
            edition=edition,
            catalog=CatalogMeta(op="test.op", kind=Kind.OBJECT, summary="test"),
        )
    )(view)


def _nothing(**_kwargs: object) -> None:
    return None


def _admitted(app: Flask, monkeypatch: pytest.MonkeyPatch, sessions: sessionmaker[Session]) -> dict[str, str]:
    """Headers presenting a real device token of the account `persist(make_account())` wrote."""
    token = admit_for_real(monkeypatch, sessions, make_auth(TokenType.OAUTH_ACCOUNT))
    return {"Authorization": f"Bearer {token}", CATALOG_HEADER: catalog_for(app)[1]}


def test_endpoint_edition_gate_404s_before_the_bearer_is_read(
    app: Flask,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    monkeypatch.setattr(f"{ROUTER}.extract_bearer_token", never_reached)
    view = _guard(_nothing, edition=ENTERPRISE_ONLY)

    with app.test_request_context("/openapi/v1/permitted-external-apps"):
        with pytest.raises(NotFound):
            view()


def test_a_dead_licence_403s_an_unauthenticated_caller_on_every_route_in_enterprise(
    app: Flask,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The licence is a fact about the deployment, so the router checks it once,
    for every route, before `extract_bearer_token` - a caller with no bearer at all
    sees 403, not 401.
    """
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    monkeypatch.setattr(FEATURES, lambda: system_features(license_status=LicenseStatus.EXPIRED))
    monkeypatch.setattr(f"{ROUTER}.extract_bearer_token", never_reached)
    view = _guard(_nothing)

    with app.test_request_context("/openapi/v1/account"):
        with pytest.raises(Forbidden, match="license_invalid"):
            view()


def test_a_disabled_bearer_feature_503s_before_the_bearer_is_read(
    app: Flask,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Off means no authenticator is bound, so the router answers the same 503
    the device endpoints do instead of a 500 from the unbound authenticator.
    """
    config_overrides(ENABLE_OAUTH_BEARER=False)
    monkeypatch.setattr(f"{ROUTER}.extract_bearer_token", never_reached)
    view = _guard(_nothing)

    with app.test_request_context("/openapi/v1/account"):
        with pytest.raises(ServiceUnavailable, match="bearer_auth_disabled"):
            view()


def _unknown_prefix(_sessions: sessionmaker[Session]) -> str:
    return "zzz_notatokenkind"


def _never_issued(_sessions: sessionmaker[Session]) -> str:
    return f"{TokenType.OAUTH_ACCOUNT.prefix}revoked"


def _expired(sessions: sessionmaker[Session]) -> str:
    """Live in every respect but its expiry, so expiry is the only refusal."""
    return seed_token(sessions, make_auth(TokenType.OAUTH_ACCOUNT, expires_at=datetime.now(UTC) - timedelta(seconds=1)))


def _revoked_rows(sessions: sessionmaker[Session]) -> int:
    with sessions() as session:
        return len(session.scalars(select(OAuthAccessToken).where(OAuthAccessToken.revoked_at.is_not(None))).all())


def _refuse(app: Flask, token: str) -> Unauthorized:
    view = _guard(_nothing)
    with app.test_request_context("/openapi/v1/account", headers={"Authorization": f"Bearer {token}"}):
        with pytest.raises(Unauthorized) as raised:
            view()
    return raised.value


@pytest.mark.parametrize(
    ("token_of", "rows_expired"),
    [(_unknown_prefix, 0), (_never_issued, 0), (_expired, 1)],
    ids=["unknown prefix", "no live row", "expired"],
)
def test_every_way_admission_rejects_a_bearer_answers_the_same_401(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    token_of: Callable[[sessionmaker[Session]], str],
    rows_expired: int,
) -> None:
    """One answer for every rejection reason, so a caller cannot probe which tokens ever existed.

    `rows_expired` pins that the expired row really took the expiry branch, rather than reaching
    the same answer as a token that was never minted.
    """
    _verifies_for_real(monkeypatch, sqlite_session_factory)

    refusal = _refuse(app, token_of(sqlite_session_factory))

    assert (refusal.code, refusal.description) == (401, INVALID_BEARER)
    assert _revoked_rows(sqlite_session_factory) == rows_expired


def test_an_unresolvable_external_bearer_on_community_is_refused_as_a_bearer_not_an_edition(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_RequiresEnterprise` runs after admission. A `dfoe_` string with no
    live row must hear the same 401 as any bad bearer; a 403
    `external_sso_requires_ee` first would let an unauthenticated caller
    learn the deployment edition.
    """
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    _verifies_for_real(monkeypatch, sqlite_session_factory)

    refusal = _refuse(app, f"{TokenType.OAUTH_EXTERNAL_SSO.prefix}garbage")

    assert (refusal.code, refusal.description) == (401, INVALID_BEARER)


def test_every_token_type_has_an_authenticator() -> None:
    assert set(router_module._AUTHENTICATORS) == set(TokenType)


def test_an_account_token_reaches_the_view_with_a_resolved_context(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist(sqlite_session, make_account())
    mounted: list[object] = []
    monkeypatch.setattr(MOUNT, mounted.append)
    seen: dict[str, object] = {}

    def handler(resource: str, *, ctx: Context) -> str:
        seen.update(resource=resource, ctx=ctx)
        return "answered"

    view = _guard(handler)

    with app.test_request_context("/openapi/v1/account", headers=_admitted(app, monkeypatch, sqlite_session_factory)):
        result = view("self")

    assert result == "answered"
    assert isinstance(seen["ctx"], Context)
    assert isinstance(seen["ctx"].subject, AccountSubject)
    assert seen["resource"] == "self"
    assert [type(user) for user in mounted] == [Account]


def test_a_head_request_gets_the_get_answer(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Flask serves HEAD through the GET view, so the router must treat it as a read."""
    persist(sqlite_session, make_account())
    monkeypatch.setattr(MOUNT, lambda _user: None)
    mount_probe(app)
    headers = _admitted(app, monkeypatch, sqlite_session_factory)
    client = app.test_client()

    got = client.get(PROBE, headers=headers)
    head = client.head(PROBE, headers=headers)

    assert got.status_code == 200
    assert head.status_code == got.status_code


def _rename_handler(*, ctx: Context) -> str:
    account = ctx.session.get(Account, ctx.caller.id)
    assert account is not None
    account.name = "renamed"
    return "ok"


def test_a_mutation_is_committed_when_the_view_returns(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist(sqlite_session, make_account())
    monkeypatch.setattr(MOUNT, lambda _user: None)
    view = _guard(_rename_handler)

    with app.test_request_context("/openapi/v1/account", headers=_admitted(app, monkeypatch, sqlite_session_factory)):
        view()

    with sqlite_session_factory() as verify:
        renamed = verify.get(Account, ACCOUNT_ID)
        assert renamed is not None
        assert renamed.name == "renamed"


def _rename_then_fail(*, ctx: Context) -> str:
    _rename_handler(ctx=ctx)
    raise RuntimeError("after the write")


def test_a_mutation_is_rolled_back_when_the_view_raises(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist(sqlite_session, make_account())
    monkeypatch.setattr(MOUNT, lambda _user: None)
    view = _guard(_rename_then_fail)

    with app.test_request_context("/openapi/v1/account", headers=_admitted(app, monkeypatch, sqlite_session_factory)):
        with pytest.raises(RuntimeError, match="after the write"):
            view()

    with sqlite_session_factory() as verify:
        unchanged = verify.get(Account, ACCOUNT_ID)
        assert unchanged is not None
        assert unchanged.name == "OpenAPI account"
