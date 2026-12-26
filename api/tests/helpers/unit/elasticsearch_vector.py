"""Offline Elasticsearch and collection cache for the vector provider tests."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock
from typing import override

from dify_vdb_elasticsearch.elasticsearch_vector import ElasticSearchConfig
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig, Transport, TransportApiResponse
from elasticsearch import Elasticsearch
from pydantic import AliasPath, BaseModel, Field, JsonValue


class ContentMapping(BaseModel):
    """Text field options stored on an index."""

    type: str
    analyzer: str | None = None
    search_analyzer: str | None = None


class Analyzer(BaseModel):
    """Analysis chain configured for the Japanese text field."""

    type: str
    char_filter: list[str]
    tokenizer: str
    filter: list[str]


class IndexDefinition(BaseModel):
    """Store the searchable fields and optional analysis settings for a created index."""

    content: ContentMapping = Field(validation_alias=AliasPath("mappings", "properties", "page_content"))
    dimensions: int = Field(validation_alias=AliasPath("mappings", "properties", "vector", "dims"), strict=True)
    similarity: str = Field(validation_alias=AliasPath("mappings", "properties", "vector", "similarity"))
    doc_id_type: str = Field(
        validation_alias=AliasPath("mappings", "properties", "metadata", "properties", "doc_id", "type")
    )
    document_id_type: str = Field(
        validation_alias=AliasPath("mappings", "properties", "metadata", "properties", "document_id", "type")
    )
    analyzers: dict[str, Analyzer] = Field(
        default_factory=dict, validation_alias=AliasPath("settings", "analysis", "analyzer")
    )


class InMemoryElasticsearch(Transport):
    """Serve version and index operations through the real SDK without network access."""

    def __init__(self) -> None:
        self.node: NodeConfig = NodeConfig("http", "localhost", 9200)
        super().__init__([self.node])
        self.indices: dict[str, IndexDefinition] = {}
        self.documents: dict[tuple[str, str], JsonValue] = {}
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
        """Serve index and document requests, rejecting duplicate index creation."""
        index, _, path = target.partition("?")[0].removeprefix("/").partition("/")
        if not self.available:
            raise ConnectionError("Elasticsearch is offline")
        if method == "GET" and not index:
            return self._response(200, {"version": {"number": "8.12.0"}})
        if method == "PUT" and path.startswith("_doc/") and index in self.indices:
            self.documents[index, path.removeprefix("_doc/")] = body
            return self._response(201, {"result": "created"})
        if method == "POST" and path == "_refresh" and index in self.indices:
            return self._response(200, {"_shards": {"failed": 0}})
        if method == "HEAD":
            return self._response(200 if index in self.indices else 404, None)
        if method == "PUT":
            if index in self.indices:
                return self._response(400, {"error": "resource_already_exists_exception"})
            self.indices[index] = IndexDefinition.model_validate(body)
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
