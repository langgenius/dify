from dataclasses import dataclass

from configs.remote_settings_sources.apollo import ApolloValues


@dataclass(frozen=True)
class FakeApolloClient:
    """Serve values by namespace without starting Apollo's background threads."""

    namespaces: dict[str, ApolloValues]

    def get_all_dicts(self, namespace: str) -> ApolloValues | None:
        """Return the stored namespace or None when the requested namespace is missing."""
        return self.namespaces.get(namespace)


@dataclass(frozen=True)
class FakeNacosClient:
    """Return a properties document for the settings source to parse."""

    properties: str

    def http_request(self, url: str, *, method: str, headers: dict[str, str], params: dict[str, str]) -> str:
        return self.properties
