from dataclasses import dataclass


@dataclass(frozen=True)
class FakeApolloClient:
    """Serve values by namespace without starting Apollo's background threads."""

    namespaces: dict[str, dict[str, str]]

    def get_all_dicts(self, namespace: str) -> dict[str, str] | None:
        return self.namespaces.get(namespace)


@dataclass(frozen=True)
class FakeNacosClient:
    """Return a properties document for the settings source to parse."""

    properties: str

    def http_request(self, url: str, *, method: str, headers: dict[str, str], params: dict[str, str]) -> str:
        return self.properties
