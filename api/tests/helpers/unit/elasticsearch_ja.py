"""Offline Elasticsearch and collection cache for the Japanese vector provider tests."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock
from typing import override

from dify_vdb_elasticsearch.elasticsearch_vector import ElasticSearchConfig
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig, Transport, TransportApiResponse
from elasticsearch import Elasticsearch
from pydantic import AliasPath, BaseModel, Field, JsonValue


class IndexDefinition(BaseModel):
    """Extract the dimension from the dense vector mapping sent by the SDK."""

    dimensions: int = Field(validation_alias=AliasPath("mappings", "properties", "vector", "dims"), strict=True)


class InMemoryElasticsearch(Transport):
    """Serve version and index operations through the real SDK without network access."""

    def __init__(self) -> None:
        self.node: NodeConfig = NodeConfig("http", "localhost", 9200)
        super().__init__([self.node])
        self.dimensions: dict[str, int] = {}
        self.available: bool = True

    def __call__(self, config: ElasticSearchConfig) -> Elasticsearch:
        """Return a client bound to this transport for the supplied local endpoint."""
        if (config.host, config.port) != (self.node.host, self.node.port):
            raise ConnectionError("Unknown Elasticsearch endpoint")
        return Elasticsearch(_transport=self)

    @override
    def perform_request(
        self, method: str, target: str, *, body: JsonValue = None, **_kwargs: object
    ) -> TransportApiResponse:
        """Read or create an index, preserving the original mapping on duplicate creation."""
        index = target.partition("?")[0].removeprefix("/")
        if not self.available:
            raise ConnectionError("Elasticsearch is offline")
        if method == "GET" and not index:
            return self._response(200, {"version": {"number": "8.12.0"}})
        if method == "HEAD":
            return self._response(200 if index in self.dimensions else 404, None)
        if method == "PUT":
            if index in self.dimensions:
                return self._response(400, {"error": "resource_already_exists_exception"})
            self.dimensions[index] = IndexDefinition.model_validate(body).dimensions
            return self._response(200, {"acknowledged": True})
        raise AssertionError(f"Unsupported Elasticsearch operation: {method} {target}")

    def _response(self, status: int, body: JsonValue) -> TransportApiResponse:
        """Wrap the response in the metadata required by the Elasticsearch SDK."""
        meta = ApiResponseMeta(
            status=status,
            http_version="1.1",
            headers=HttpHeaders({"x-elastic-product": "Elasticsearch"}),
            duration=0,
            node=self.node,
        )
        return TransportApiResponse(meta, body)


@dataclass
class CollectionCacheFake:
    """Store markers and their deadlines using a clock advanced only by the test."""

    now: int = 0
    _entries: dict[str, tuple[int, int]] = field(default_factory=dict)
    _locks: dict[str, Lock] = field(default_factory=dict)

    @contextmanager
    def lock(self, name: str, *, timeout: int) -> Generator[None]:
        """Serialize operations on the same collection within this process."""
        with self._locks.setdefault(name, Lock()):
            yield

    def get(self, name: str) -> int | None:
        """Return a live marker or None if the key is absent or expired."""
        entry = self._entries.get(name)
        return entry[0] if entry is not None and self.now < entry[1] else None

    def set(self, name: str, value: int, *, ex: int) -> bool:
        """Replace the marker and return the success flag for an unconditional Redis SET."""
        self._entries[name] = (value, self.now + ex)
        return True
