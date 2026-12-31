"""The protected resources one authorization server issues tokens for."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from services.authorization_server.contracts import (
    AuthorizationUrls,
    ResourcePolicy,
    ResourceSpec,
    RevocationReason,
)
from services.authorization_server.errors import InvalidAuthorizationRequestError, OAuthErrorCode
from services.authorization_server.oauth import same_resource
from services.authorization_server.ports import GrantRepository


@dataclass(frozen=True, slots=True)
class ProtectedResource:
    spec: ResourceSpec
    policy: ResourcePolicy

    def names(self, resource: object, urls: AuthorizationUrls) -> bool:
        """Whether ``resource`` is the URL of this resource, at its path or at one of its aliases."""
        if not isinstance(resource, str):
            return False
        return any(same_resource(resource, urls.resource_url(path)) for path in self.spec.paths)

    def store_limits(self, grants: GrantRepository, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        """Hand a committed grant's limits to the resource; if it cannot store them, end the grant and re-raise."""
        try:
            self.policy.on_grant_created(grant_id=grant_id, tenant_id=tenant_id, limits=limits)
        except Exception:
            grants.revoke((grant_id,), resources=(self.spec,), reason=RevocationReason.GRANT_LIMITS_NOT_STORED)
            raise


class ResourceRegistry:
    """Finds the resource a sign-in is for, or the one a stored grant's path (or alias) belongs to."""

    def __init__(
        self, resources: Iterable[ProtectedResource], *, default: ProtectedResource, root_path: str | None = None
    ) -> None:
        """``root_path`` is the path whose RFC 9728 document is also served at the root; None serves none there."""
        self._resources = tuple(resources)
        self._default = default
        self._by_path: dict[str, ProtectedResource] = {}
        for entry in self._resources:
            for path in entry.spec.paths:
                claimed = self._by_path.setdefault(path, entry)
                if claimed is not entry:
                    raise ValueError(f"{path} is claimed by both {claimed.spec.name} and {entry.spec.name}")
        if root_path is not None and root_path not in self._by_path:
            raise ValueError(f"{root_path} is not the path of a registered resource")
        self.root_path = root_path

    def requested(self, *, resource: object, scope: object, urls: AuthorizationUrls) -> ProtectedResource:
        """The resource a ``resource`` parameter (RFC 8707) names; without one, the one the scopes belong to.

        A request that names neither is for the default resource.
        """
        if resource not in (None, ""):
            return self._named(resource, urls)
        asked = set(scope.split()) if isinstance(scope, str) else set()
        owners = [entry for entry in self._resources if asked.intersection(entry.spec.scopes)]
        if len(owners) > 1:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_SCOPE, "scope must belong to one MCP server; name it with resource"
            )
        return owners[0] if owners else self._default

    def by_path(self, path: str) -> ProtectedResource | None:
        return self._by_path.get(path)

    def served(self, path: str) -> ProtectedResource:
        """The resource at ``path``, which the caller knows is registered."""
        served = self._by_path.get(path)
        if served is None:
            raise ValueError(f"{path} is not the path of a registered resource")
        return served

    def specs(self) -> tuple[ResourceSpec, ...]:
        """Every registered resource, enabled or not."""
        return tuple(entry.spec for entry in self._resources)

    def enabled(self) -> list[ProtectedResource]:
        """The resources this deployment offers, in the order they were registered."""
        return [entry for entry in self._resources if entry.policy.enabled()]

    def _named(self, resource: object, urls: AuthorizationUrls) -> ProtectedResource:
        named = next((entry for entry in self._resources if entry.names(resource, urls)), None)
        if named is None:
            raise InvalidAuthorizationRequestError(
                OAuthErrorCode.INVALID_TARGET, "resource must be the URL of an MCP server of this deployment"
            )
        return named
