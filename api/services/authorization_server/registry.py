"""The protected resources one authorization server issues tokens for."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from services.authorization_server.contracts import AccessError, AuthorizationUrls, ResourcePolicy, ResourceSpec
from services.authorization_server.oauth import same_resource
from services.authorization_server.tokens import GrantStore


@dataclass(frozen=True, slots=True)
class ProtectedResource:
    spec: ResourceSpec
    policy: ResourcePolicy
    tokens: GrantStore

    def names(self, resource: object, urls: AuthorizationUrls) -> bool:
        """Whether ``resource`` is the URL of this resource, at its path or at one of its aliases."""
        if not isinstance(resource, str):
            return False
        return any(same_resource(resource, urls.resource_url(path)) for path in self.spec.paths)


class ResourceRegistry:
    """Finds the resource a sign-in is for, or the one a stored grant's path (or alias) belongs to."""

    def __init__(self, resources: Iterable[ProtectedResource], *, default: ProtectedResource) -> None:
        self._resources = tuple(resources)
        self._default = default
        self._by_path: dict[str, ProtectedResource] = {}
        for entry in self._resources:
            for path in entry.spec.paths:
                claimed = self._by_path.setdefault(path, entry)
                if claimed is not entry:
                    raise ValueError(f"{path} is claimed by both {claimed.spec.name} and {entry.spec.name}")

    def requested(self, *, resource: object, scope: object, urls: AuthorizationUrls) -> ProtectedResource:
        """The resource a ``resource`` parameter (RFC 8707) names; without one, the one the scopes belong to.

        A request that names neither is for the default resource.
        """
        if resource not in (None, ""):
            return self._named(resource, urls)
        requested = set(scope.split()) if isinstance(scope, str) else set()
        owners = [entry for entry in self._resources if requested.intersection(entry.spec.scopes)]
        if len(owners) > 1:
            raise AccessError(422, "invalid_scope", "scope must belong to one MCP server; name it with resource")
        return owners[0] if owners else self._default

    def by_path(self, path: str) -> ProtectedResource | None:
        return self._by_path.get(path)

    def enabled(self) -> list[ProtectedResource]:
        """The resources this deployment offers, in the order they were registered."""
        return [entry for entry in self._resources if entry.policy.enabled()]

    def _named(self, resource: object, urls: AuthorizationUrls) -> ProtectedResource:
        named = next((entry for entry in self._resources if entry.names(resource, urls)), None)
        if named is None:
            raise AccessError(422, "invalid_target", "resource must be the URL of an MCP server of this deployment")
        return named
