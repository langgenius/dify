"""What a protected resource supplies to the authorization server: plain facts and its own consent rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import JsonValue
from sqlalchemy.orm import Session

from models.oauth import OAuthGrant


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """The constants of one protected resource. ``path`` is what ``oauth_grants.resource`` stores."""

    path: str
    name: str
    scopes: tuple[str, ...]
    default_scope: str
    access_token_prefix: str
    refresh_token_prefix: str
    token_row_client_id: str
    audit_grant_created: str
    audit_grant_revoked: str


class ResourcePolicy(Protocol):
    """The resource's say in a connection: whether it is offered, what consent covers, what a grant is limited to."""

    def enabled(self) -> bool:
        """Whether this deployment offers connections to the resource."""
        ...

    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[str, object]:
        """The resource's own fields of the consent page, added to the client, scopes and workspace."""
        ...

    def check_consent(self, *, account_id: str, tenant_id: str, body: Mapping[str, object]) -> JsonValue:
        """The limits the member approved, or ``AccessError``.

        The limits travel in the authorization code and come back to ``on_grant_created``.
        """
        ...

    def on_grant_created(self, session: Session, grant: OAuthGrant, limits: JsonValue) -> None:
        """Store the approved limits of a new grant in the transaction that creates it."""
        ...
