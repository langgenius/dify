"""Forwarding one granted operation to KnowledgeFS.

Every capability gateway builds its remote request here, so the path template, the space
binding and the transport check of an operation are applied in one place.
"""

from collections.abc import Callable, Mapping
from typing import Protocol

from pydantic import JsonValue, TypeAdapter

from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError, KnowledgeFSProductRequestRejectedError
from services.knowledge_fs.operation_specs import (
    KNOWLEDGE_FS_OPERATION_SPECS,
    KnowledgeFSResourceKind,
    KnowledgeFSTransport,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSRemoteBinaryRequest,
    KnowledgeFSRemoteJSONRequest,
    KnowledgeFSRemoteMultipartFile,
    KnowledgeFSRemoteMultipartRequest,
)
from services.knowledge_fs.space_access.contracts import SpaceGrant

# Resources KnowledgeFS addresses outside a knowledge base path; their requests name the knowledge base in the query.
_SPACE_IN_QUERY_KINDS = frozenset(
    {KnowledgeFSResourceKind.JOB, KnowledgeFSResourceKind.QUERY, KnowledgeFSResourceKind.RESEARCH_TASK}
)
_SPACE_PATH_PREFIX = "/knowledge-spaces/"
IDEMPOTENCY_HEADER = "Idempotency-Key"
_JSON_OBJECT = TypeAdapter(dict[str, object])


def compact_body(*items: tuple[str, JsonValue]) -> dict[str, JsonValue]:
    """A request body of the given fields in order, without the ones left unset; KnowledgeFS refuses explicit nulls."""
    return {name: value for name, value in items if value is not None}


def compact_query(*items: tuple[str, str | int | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters in the given order, without the ones the caller left unset."""
    return tuple((name, str(value)) for name, value in items if value is not None)


def filled_query(*items: tuple[str, str | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters in the given order, without the ones the caller left unset or empty."""
    return tuple((name, value) for name, value in items if value)


def json_object(value: Mapping[str, object] | None) -> JsonValue | None:
    """A mapping as a JSON object body field, or ``None`` when there is none."""
    return None if value is None else _JSON_OBJECT.dump_python(dict(value), mode="json")


class KnowledgeFSJSONRemote(Protocol):
    def execute_json(self, request: KnowledgeFSRemoteJSONRequest) -> JsonValue: ...


class KnowledgeFSRemoteCalls:
    def __init__(self, *, load_remote: Callable[[], KnowledgeFSJSONRemote]) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_remote = load_remote

    def json(
        self,
        *,
        grant: SpaceGrant,
        payload: JsonValue | None = None,
        query: tuple[tuple[str, str], ...] = (),
        path_parameters: tuple[tuple[str, str], ...] = (),
        idempotency_key: str | None = None,
        resource_id: str | None = None,
    ) -> JsonValue:
        """Run the granted operation as one buffered JSON request and return the decoded reply.

        ``resource_id`` fills the ``{id}`` of an operation addressed outside a knowledge base
        path, such as ``/jobs/{id}``; operations under the knowledge base path name their
        resources with ``path_parameters``.

        An operation on a job, a query or a research task whose path does not name the knowledge
        base carries the knowledge base as the last ``knowledgeSpaceId`` query parameter.
        ``idempotency_key`` is sent as the ``Idempotency-Key`` header.
        """
        operation = grant.operation
        spec = KNOWLEDGE_FS_OPERATION_SPECS[operation]
        if spec.transport is not KnowledgeFSTransport.JSON:
            raise KnowledgeFSOperationUnavailableError(
                f"KnowledgeFS operation does not allow the buffered JSON BFF: {operation}"
            )
        if spec.kfs_path is None:
            raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation}")
        return self._load_remote().execute_json(
            json_request(
                operation_id=operation,
                method=spec.method,
                path_template=spec.kfs_path,
                resource_resolver=spec.resource_resolver,
                namespace_id=grant.workspace_id,
                knowledge_space_id=grant.knowledge_space_id,
                capability_token=grant.capability_token,
                trace_id=grant.trace_id,
                payload=payload,
                query=query,
                headers=() if idempotency_key is None else ((IDEMPOTENCY_HEADER, idempotency_key),),
                resource_id=resource_id,
                path_parameters=path_parameters,
            )
        )


def json_request(
    *,
    operation_id: str,
    method: str,
    path_template: str,
    resource_resolver: KnowledgeFSResourceKind,
    namespace_id: str,
    knowledge_space_id: str,
    capability_token: str,
    trace_id: str,
    payload: JsonValue | None,
    query: tuple[tuple[str, str], ...],
    headers: tuple[tuple[str, str], ...],
    resource_id: str | None,
    path_parameters: tuple[tuple[str, str], ...],
) -> KnowledgeFSRemoteJSONRequest:
    """The remote JSON request of one operation whose caller already authorized it and serialized its body.

    Shared by ``KnowledgeFSRemoteCalls.json`` and the data facade that other transports still use, so
    both resolve the product path and bind the knowledge base the same way. A job, query or research
    task whose path does not name the knowledge base carries it as the last ``knowledgeSpaceId``
    query parameter. Raises what ``resolve_product_path`` raises for a path it cannot fill.
    """
    path = resolve_product_path(
        template=path_template,
        knowledge_space_id=knowledge_space_id,
        resource_id=resource_id,
        resource_resolver=resource_resolver,
        path_parameters=path_parameters,
    )
    if resource_resolver in _SPACE_IN_QUERY_KINDS and not path.startswith(_SPACE_PATH_PREFIX):
        query = (*query, ("knowledgeSpaceId", knowledge_space_id))
    return KnowledgeFSRemoteJSONRequest(
        operation_id=operation_id,
        method=method,
        path=path,
        namespace_id=namespace_id,
        knowledge_space_id=knowledge_space_id,
        capability_token=capability_token,
        trace_id=trace_id,
        payload=payload,
        query=query,
        headers=headers,
    )


class KnowledgeFSFileRemote(Protocol):
    def execute_multipart(self, request: KnowledgeFSRemoteMultipartRequest) -> JsonValue: ...

    def execute_binary(self, request: KnowledgeFSRemoteBinaryRequest) -> JsonValue: ...


class KnowledgeFSFileRemoteCalls:
    """Forwarding one granted operation whose request body is a file rather than JSON."""

    def __init__(self, *, load_remote: Callable[[], KnowledgeFSFileRemote]) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_remote = load_remote

    def multipart(self, *, grant: SpaceGrant, file: KnowledgeFSRemoteMultipartFile) -> JsonValue:
        """Send ``file`` as the one part of a multipart request to an operation on the knowledge base."""
        path = _file_operation_path(grant, KnowledgeFSTransport.MULTIPART, resource_id=None)
        return self._load_remote().execute_multipart(
            KnowledgeFSRemoteMultipartRequest(
                operation_id=grant.operation,
                method=KNOWLEDGE_FS_OPERATION_SPECS[grant.operation].method,
                path=path,
                namespace_id=grant.workspace_id,
                knowledge_space_id=grant.knowledge_space_id,
                capability_token=grant.capability_token,
                trace_id=grant.trace_id,
                file=file,
            )
        )

    def binary(self, *, grant: SpaceGrant, resource_id: str, body: bytes) -> JsonValue:
        """Send ``body`` as the raw request body to the resource; the knowledge base goes in the query."""
        path = _file_operation_path(grant, KnowledgeFSTransport.BINARY, resource_id=resource_id)
        return self._load_remote().execute_binary(
            KnowledgeFSRemoteBinaryRequest(
                operation_id=grant.operation,
                method=KNOWLEDGE_FS_OPERATION_SPECS[grant.operation].method,
                path=path,
                namespace_id=grant.workspace_id,
                knowledge_space_id=grant.knowledge_space_id,
                capability_token=grant.capability_token,
                trace_id=grant.trace_id,
                body=body,
                query=(("knowledgeSpaceId", grant.knowledge_space_id),),
            )
        )


def _file_operation_path(grant: SpaceGrant, transport: KnowledgeFSTransport, *, resource_id: str | None) -> str:
    spec = KNOWLEDGE_FS_OPERATION_SPECS[grant.operation]
    if spec.transport is not transport:
        raise KnowledgeFSOperationUnavailableError(
            f"KnowledgeFS operation does not allow the {transport} BFF: {grant.operation}"
        )
    if spec.kfs_path is None:
        raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {grant.operation}")
    return resolve_product_path(
        template=spec.kfs_path,
        knowledge_space_id=grant.knowledge_space_id,
        resource_id=resource_id,
        resource_resolver=spec.resource_resolver,
        path_parameters=(),
    )


def resolve_product_path(
    *,
    template: str,
    knowledge_space_id: str,
    resource_id: str | None,
    resource_resolver: KnowledgeFSResourceKind,
    path_parameters: tuple[tuple[str, str], ...],
) -> str:
    bindings = {name: path_segment(value) for name, value in path_parameters}
    if template.startswith("/knowledge-spaces/{id}") or resource_resolver in {
        KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
        KnowledgeFSResourceKind.NAMESPACE,
    }:
        bindings["id"] = path_segment(knowledge_space_id)
    elif "{id}" in template:
        if resource_id is None:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS child resource is required")
        bindings["id"] = path_segment(resource_id)
    path = template
    for name, value in bindings.items():
        path = path.replace(f"{{{name}}}", value)
    if "{" in path or "}" in path:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS product path resolver is not registered")
    return path


def path_segment(value: str) -> str:
    normalized = value.strip()
    if (
        not normalized
        or normalized != value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        or len(normalized) > 1_000
        or normalized in {".", ".."}
        or any(character in normalized for character in ("/", "%", "?", "#", "\\"))
    ):
        raise KnowledgeFSProductRequestRejectedError(status_code=400)
    return normalized
