"""Stable OAuth bearer vocabulary shared across application layers."""

from __future__ import annotations

from enum import StrEnum
from typing import Final


# The scopes an MCP connection (a grant) can hold; the console's consent page labels each one.
class GrantScope(StrEnum):
    OPENAPI_READ = "openapi:read"
    OPENAPI_WRITE = "openapi:write"
    # Read chosen Agent Knowledge Bases over MCP, nothing else.
    KNOWLEDGE_READ = "knowledge:read"


class Scope(StrEnum):
    """Catalog of bearer scopes recognised by the openapi surface.

    `FULL` is the catch-all carried by `dfoa_` account tokens with no grant — it
    satisfies any per-route scope requirement. `dfoe_` tokens carry the
    per-feature scopes (`APPS_RUN`, `APPS_READ_PERMITTED_EXTERNAL`). A
    grant-bound token carries `GRANT_BOUND_SCOPES`; its grant scopes are read
    off the grant.
    """

    FULL = "full"
    APPS_READ = "apps:read"
    APPS_READ_PERMITTED_EXTERNAL = "apps:read:permitted-external"
    APPS_RUN = "apps:run"
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_WRITE = "workspace:write"
    OPENAPI_READ = GrantScope.OPENAPI_READ.value
    OPENAPI_WRITE = GrantScope.OPENAPI_WRITE.value
    KNOWLEDGE_READ = GrantScope.KNOWLEDGE_READ.value


# What a token bound to an OAuth grant carries on openapi: every per-route scope, never the `FULL`
# umbrella, and not the grant scopes themselves, which `CheckGrant` reads off the grant. A new
# `Scope` member joins it unless it is a `GrantScope`.
GRANT_BOUND_SCOPES: Final[frozenset[Scope]] = frozenset(Scope) - {Scope.FULL, *(Scope(scope) for scope in GrantScope)}


class SubjectType(StrEnum):
    # Annotation-only names are not members; they declare what `__new__` attaches.
    scopes: frozenset[Scope]
    # Whether the subject's token rows carry an `account_id`. A subject that does
    # not is keyed by its external issuer instead.
    bound_to_account: bool

    RESOURCE_ACCESS = ("resource_access", frozenset({Scope.WORKSPACE_READ, Scope.APPS_READ, Scope.APPS_RUN}), False)
    ACCOUNT = ("account", frozenset({Scope.FULL}), True)
    EXTERNAL_SSO = (
        "external_sso",
        frozenset({Scope.APPS_RUN, Scope.APPS_READ_PERMITTED_EXTERNAL, Scope.APPS_READ}),
        False,
    )

    def __new__(cls, value: str, scopes: frozenset[Scope], bound_to_account: bool) -> SubjectType:
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.scopes = scopes
        obj.bound_to_account = bound_to_account
        return obj


class TokenType(StrEnum):
    """Many token types may serve one subject; the prefix is the only thing a
    bearer string reveals, so it lives here and nowhere else.
    """

    prefix: str
    subject: SubjectType
    # Whether the type's rows live in `oauth_access_tokens`.
    oauth_stored: bool
    # Older prefixes still accepted for this type but never issued again.
    aliases: tuple[str, ...]

    RESOURCE_ACCESS = ("resource_access", "sk-", SubjectType.RESOURCE_ACCESS, False)
    PERSONAL_ACCESS = ("personal_access", "dpat_", SubjectType.ACCOUNT, False)
    # Device-flow and MCP sign-in tokens alike; the row's grant_id says whether an OAuth grant applies.
    OAUTH_ACCOUNT = ("oauth_account", "dfoa_", SubjectType.ACCOUNT, True, ("dfok_",))
    OAUTH_EXTERNAL_SSO = ("oauth_external_sso", "dfoe_", SubjectType.EXTERNAL_SSO, True)

    def __new__(
        cls, value: str, prefix: str, subject: SubjectType, oauth_stored: bool, aliases: tuple[str, ...] = ()
    ) -> TokenType:
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.prefix = prefix
        obj.subject = subject
        obj.oauth_stored = oauth_stored
        obj.aliases = aliases
        return obj

    @property
    def prefixes(self) -> tuple[str, ...]:
        return (self.prefix, *self.aliases)

    @classmethod
    def for_token(cls, token: str) -> TokenType | None:
        """The type whose prefixes the token starts with; None means no known type."""
        return next((token_type for token_type in cls if token.startswith(token_type.prefixes)), None)


# Refresh tokens of MCP OAuth grants; never a bearer, so no TokenType has it. Rows are found by
# hash, so refresh tokens issued under the old `dfokr_` prefix still redeem.
REFRESH_TOKEN_PREFIX: Final = "dfor_"

# PostgreSQL partial unique indexes treat NULLs as distinct. Account tokens use
# a non-null issuer so the active-token uniqueness key remains stable.
ACCOUNT_ISSUER_SENTINEL: Final = "dify:account"
