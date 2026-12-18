"""What a grant-bound bearer may do on openapi: the scopes it holds and the workspaces it reaches."""

from __future__ import annotations

import uuid

import pytest

from constants.oauth_bearer import Scope
from machinery.scope import UNRESTRICTED
from services.authorization_server.contracts import StoredGrant
from services.openapi_resource.grant_policy import (
    GrantScopeInsufficientError,
    GrantWorkspaceNotReachedError,
    check_grant_scopes,
    grant_workspaces,
)
from services.openapi_resource.profile import OPENAPI_RESOURCE

READ = frozenset({Scope.OPENAPI_READ})
WRITE = frozenset({Scope.OPENAPI_READ, Scope.OPENAPI_WRITE})
GRANTED = "workspace-granted"
OTHER = "workspace-other"


def _grant(*scopes: Scope, tenant_id: str | None = None) -> StoredGrant:
    return StoredGrant(
        grant_id=str(uuid.uuid4()), resource=OPENAPI_RESOURCE.path, scopes=frozenset(scopes), tenant_id=tenant_id
    )


def _not_asked() -> str | None:
    raise AssertionError("the addressed workspace was looked up")


@pytest.mark.parametrize(
    ("held", "needed", "allowed"),
    [
        ((Scope.OPENAPI_READ,), READ, True),
        ((Scope.OPENAPI_READ,), WRITE, False),
        # Write access includes read.
        ((Scope.OPENAPI_WRITE,), READ, True),
        ((Scope.KNOWLEDGE_READ,), READ, False),
    ],
)
def test_a_grant_holds_the_scopes_it_consented_to_and_write_includes_read(
    held: tuple[Scope, ...], needed: frozenset[Scope], allowed: bool
) -> None:
    grant = _grant(*held)
    if allowed:
        check_grant_scopes(grant, needed=needed)
        return
    with pytest.raises(GrantScopeInsufficientError):
        check_grant_scopes(grant, needed=needed)


def test_a_grant_that_reaches_every_workspace_never_looks_up_the_addressed_one() -> None:
    assert grant_workspaces(_grant(Scope.OPENAPI_READ), addressed_workspace_id=_not_asked) is UNRESTRICTED


@pytest.mark.parametrize("addressed", [GRANTED, None])
def test_a_grant_that_names_its_workspaces_narrows_the_request_to_them(addressed: str | None) -> None:
    grant = _grant(Scope.OPENAPI_READ, tenant_id=GRANTED)
    assert grant_workspaces(grant, addressed_workspace_id=lambda: addressed) == frozenset({GRANTED})


def test_a_grant_refuses_a_workspace_it_does_not_reach() -> None:
    with pytest.raises(GrantWorkspaceNotReachedError):
        grant_workspaces(_grant(Scope.OPENAPI_READ, tenant_id=GRANTED), addressed_workspace_id=lambda: OTHER)
