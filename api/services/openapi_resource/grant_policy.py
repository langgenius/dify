"""What a bearer bound to an OAuth grant may do on openapi: its grant's scopes and workspaces."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from constants.oauth_bearer import GrantScope, Scope
from machinery.scope import UNRESTRICTED, IdScope

# What a token bound to an OAuth grant carries on openapi: every per-route scope, never the `FULL`
# umbrella, and not the grant scopes themselves, which `authorize_grant` reads off the grant. A new
# `Scope` member joins it unless it is a `GrantScope`.
GRANT_BOUND_SCOPES: Final[frozenset[Scope]] = frozenset(Scope) - {Scope.FULL, *(Scope(scope) for scope in GrantScope)}


@dataclass(frozen=True, slots=True)
class GrantLimits:
    """The OAuth grant a bearer is bound to: its consented scopes and the workspaces it reaches."""

    grant_id: uuid.UUID
    scopes: frozenset[str]
    # None means every workspace the account belongs to.
    tenant_ids: frozenset[str] | None


class OpenApiGrantError(Exception):
    """A grant-bound bearer asked for more than its grant allows."""


class GrantScopeInsufficientError(OpenApiGrantError):
    """The request needs a scope the grant does not hold."""


class GrantWorkspaceNotReachedError(OpenApiGrantError):
    """The request addresses a workspace the grant does not reach."""


def authorize_grant(
    grant: GrantLimits, *, needed: frozenset[Scope], addressed_workspace_id: Callable[[], str | None]
) -> IdScope:
    """The workspaces the request may list, or the refusal for what the grant does not allow.

    Write access includes read. ``addressed_workspace_id`` is called only for a grant that names
    its workspaces, after the scopes passed. A grant that names its workspaces narrows workspace
    listings to them; one that reaches every workspace leaves the account's memberships as they are.
    """
    if not all(_allows(grant, scope) for scope in needed):
        raise GrantScopeInsufficientError()
    if grant.tenant_ids is None:
        return UNRESTRICTED
    workspace_id = addressed_workspace_id()
    if workspace_id is None:
        return grant.tenant_ids
    if workspace_id not in grant.tenant_ids:
        raise GrantWorkspaceNotReachedError()
    return grant.tenant_ids


def _allows(grant: GrantLimits, scope: Scope) -> bool:
    if scope in grant.scopes:
        return True
    return Scope.OPENAPI_WRITE in grant.scopes
