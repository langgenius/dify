"""The protected resources one authorization server issues tokens for."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from services.authorization_server.contracts import AuthorizationUrls
from services.authorization_server.oauth import same_resource
from services.authorization_server.profile import ResourcePolicy, ResourceSpec
from services.authorization_server.tokens import GrantStore


@dataclass(frozen=True, slots=True)
class ProtectedResource:
    spec: ResourceSpec
    policy: ResourcePolicy
    tokens: GrantStore


class ResourceRegistry:
    """Finds a resource by the URL a client names or by the path its grants store."""

    def __init__(self, resources: Iterable[ProtectedResource]) -> None:
        self._by_path = {resource.spec.path: resource for resource in resources}

    def requested(self, resource: object, urls: AuthorizationUrls) -> ProtectedResource | None:
        """The resource a ``resource`` parameter (RFC 8707) names; without one, the only resource there is."""
        if resource in (None, ""):
            return next(iter(self._by_path.values())) if len(self._by_path) == 1 else None
        if not isinstance(resource, str):
            return None
        return next(
            (entry for path, entry in self._by_path.items() if same_resource(resource, urls.resource_url(path))), None
        )

    def by_path(self, path: str) -> ProtectedResource | None:
        return self._by_path.get(path)

    def enabled(self) -> list[ProtectedResource]:
        """The resources this deployment offers, in the order they were registered."""
        return [entry for entry in self._by_path.values() if entry.policy.enabled()]
