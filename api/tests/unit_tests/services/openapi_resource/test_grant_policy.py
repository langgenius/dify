"""What a grant-bound bearer may do on openapi: the scopes it holds and the workspaces it reaches."""

from __future__ import annotations

import uuid

import pytest

from constants.oauth_bearer import GrantScope, Scope
from machinery.scope import UNRESTRICTED
from services.openapi_resource.grant_policy import (
    GRANT_BOUND_SCOPES,
    GrantLimits,
    GrantScopeInsufficientError,
    GrantWorkspaceNotReachedError,
    authorize_grant,
)

READ = frozenset({Scope.OPENAPI_READ})
WRITE = frozenset({Scope.OPENAPI_READ, Scope.OPENAPI_WRITE})
GRANTED = "workspace-granted"
OTHER = "workspace-other"


def _grant(*scopes: Scope, tenant_ids: set[str] | None = None) -> GrantLimits:
    return GrantLimits(
        grant_id=uuid.uuid4(),
        scopes=frozenset(scopes),
        tenant_ids=None if tenant_ids is None else frozenset(tenant_ids),
    )


def _not_asked() -> str | None:
    raise AssertionError("the addressed workspace was looked up")


@pytest.mark.parametrize(
    ("held", "needed", "allowed"),
    [
        ((Scope.OPENAPI_READ,), READ, True),
        ((Scope.OPENAPI_READ,), WRITE, False),
        ((Scope.OPENAPI_READ, Scope.OPENAPI_WRITE), WRITE, True),
        # Write access includes read.
        ((Scope.OPENAPI_WRITE,), READ, True),
        ((Scope.OPENAPI_WRITE,), WRITE, True),
        ((), READ, False),
        ((Scope.KNOWLEDGE_READ,), READ, False),
        ((Scope.OPENAPI_READ,), frozenset(), True),
    ],
)
def test_a_grant_holds_the_scopes_it_consented_to_and_write_includes_read(
    held: tuple[Scope, ...], needed: frozenset[Scope], allowed: bool
) -> None:
    grant = _grant(*held)
    if allowed:
        assert authorize_grant(grant, needed=needed, addressed_workspace_id=_not_asked) is UNRESTRICTED
        return
    with pytest.raises(GrantScopeInsufficientError):
        authorize_grant(grant, needed=needed, addressed_workspace_id=_not_asked)


def test_the_scopes_are_checked_before_the_addressed_workspace_is_looked_up() -> None:
    with pytest.raises(GrantScopeInsufficientError):
        authorize_grant(
            _grant(Scope.OPENAPI_READ, tenant_ids={GRANTED}), needed=WRITE, addressed_workspace_id=_not_asked
        )


@pytest.mark.parametrize("addressed", [GRANTED, None])
def test_a_grant_that_names_its_workspaces_narrows_the_request_to_them(addressed: str | None) -> None:
    grant = _grant(Scope.OPENAPI_READ, tenant_ids={GRANTED})
    assert authorize_grant(grant, needed=READ, addressed_workspace_id=lambda: addressed) == frozenset({GRANTED})


def test_a_grant_refuses_a_workspace_it_does_not_reach() -> None:
    with pytest.raises(GrantWorkspaceNotReachedError):
        authorize_grant(
            _grant(Scope.OPENAPI_READ, tenant_ids={GRANTED}), needed=READ, addressed_workspace_id=lambda: OTHER
        )


def test_grant_bound_scopes_are_every_route_scope_and_never_the_umbrella_or_a_grant_scope() -> None:
    assert Scope.FULL not in GRANT_BOUND_SCOPES
    assert GRANT_BOUND_SCOPES.isdisjoint(Scope(scope) for scope in GrantScope)
