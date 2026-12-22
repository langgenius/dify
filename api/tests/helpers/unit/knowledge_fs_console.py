"""Recording stand-ins for the two collaborators every console KnowledgeFS route ends at.

A console request authorizes one operation (the capability issuer) and forwards it (the remote
client). Route tests replace exactly these two, so everything between the HTTP request and the
remote call is the code under test.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from flask.testing import FlaskClient
from pydantic import JsonValue

from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.errors import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
)
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_remote import KnowledgeFSRemoteJSONRequest
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse
from services.knowledge_fs_capability import KnowledgeFSCapabilityConfigurationError

WORKSPACE_ID = "workspace-1"
ACCOUNT_ID = "account-1"
KNOWLEDGE_SPACE_ID = "ks-1"


@dataclass
class RecordingCapabilityIssuer:
    """Grants every interactive capability unless ``error`` is set, and records what was asked.

    ``error_at`` limits the failure to the call with that index, so a multi-step use case can be
    failed at any of its steps.
    """

    error: Exception | None = None
    error_at: int | None = None
    calls: list[dict[str, str | None]] = field(default_factory=list)

    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self.calls.append(
            {
                "tenant_id": tenant_id,
                "account_id": account_id,
                "control_space_id": control_space_id,
                "operation_id": operation_id,
                "resource_id": resource_id,
            }
        )
        if self.error is not None and self.error_at in (None, len(self.calls) - 1):
            raise self.error
        return KnowledgeFSIssuedProductCapability(
            token="capability-token",
            expires_at=datetime(2030, 1, 1, tzinfo=UTC),
            operation_id=operation_id,
            knowledge_space_id=KNOWLEDGE_SPACE_ID,
            knowledge_space_revision=7,
            trace_id=trace_id or "trace-1",
        )


@dataclass
class RecordingRemote:
    """Answers every JSON request with ``reply`` unless ``error`` is set, and records the request.

    ``replies`` answers the requests of a multi-step use case in order, and ``error_at`` limits the
    failure to the request with that index.
    """

    reply: JsonValue = None
    replies: list[JsonValue] = field(default_factory=list)
    error: Exception | None = None
    error_at: int | None = None
    requests: list[dict[str, object]] = field(default_factory=list)

    def execute_json(self, request: KnowledgeFSRemoteJSONRequest) -> JsonValue:
        self.requests.append(
            {
                "operation_id": request.operation_id,
                "method": request.method,
                "path": request.path,
                "namespace_id": request.namespace_id,
                "knowledge_space_id": request.knowledge_space_id,
                "capability_token": request.capability_token,
                "trace_id": request.trace_id,
                "payload": request.payload,
                "query": [list(pair) for pair in request.query],
                "headers": [list(pair) for pair in request.headers],
            }
        )
        index = len(self.requests) - 1
        if self.error is not None and self.error_at in (None, index):
            raise self.error
        return self.replies[index] if index < len(self.replies) else self.reply


@dataclass
class RecordingStorage:
    """Dify's file storage held in memory: the backend KnowledgeFS objects are read from.

    Reads fail with ``error`` when it is set, and every read is recorded.
    """

    files: dict[str, bytes] = field(default_factory=dict)
    error: Exception | None = None
    reads: list[list[str]] = field(default_factory=list)

    def save(self, filename: str, data: bytes) -> None:
        self.files[filename] = data

    def load_once(self, filename: str) -> bytes:
        self._read("load_once", filename)
        if filename not in self.files:
            raise FileNotFoundError(filename)
        return self.files[filename]

    def load_stream(self, filename: str) -> Generator[bytes]:
        self._read("load_stream", filename)
        data = self.files[filename]
        yield data[: len(data) // 2]
        yield data[len(data) // 2 :]

    def exists(self, filename: str) -> bool:
        self._read("exists", filename)
        return filename in self.files

    def delete(self, filename: str) -> None:
        self.files.pop(filename, None)

    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        return sorted(name for name in self.files if name.startswith(path))

    def _read(self, operation: str, filename: str) -> None:
        self.reads.append([operation, filename])
        if self.error is not None:
            raise self.error


# The response headers a file download is judged by.
DOWNLOAD_HEADERS = (
    "Cache-Control",
    "Content-Disposition",
    "Content-Length",
    "Content-Security-Policy",
    "Content-Type",
    "ETag",
    "X-Content-Type-Options",
)

FAILURE: dict[str, JsonValue] = {
    "code": "KNOWLEDGE_SPACE_SETTINGS_COMPILATION_IN_PROGRESS",
    "category": "configuration",
    "message": "Upstream says no.",
    "retryPolicy": "after_configuration",
    "action": "configure_model",
}
REJECTED_STATUSES = (400, 403, 409, 413, 422, 429, 503, 504)


def _rejected(status: int, *, with_failure: bool) -> Callable[[], Exception]:
    return lambda: KnowledgeFSProductRequestRejectedError(
        status_code=status,  # type: ignore[arg-type]
        failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE).as_failure() if with_failure else None,
    )


# Every way the capability issuer refuses a console request.
ISSUER_ERRORS: dict[str, Callable[[], Exception]] = {
    "space_not_found": lambda: KnowledgeFSProductNotFoundError("missing"),
    "permission": lambda: PermissionError("KnowledgeFS operation is not allowed"),
    "unavailable": lambda: KnowledgeFSOperationUnavailableError("KnowledgeFS control-space is not registered"),
    "capability_config": lambda: KnowledgeFSCapabilityConfigurationError("no key"),
    "rejected_403": _rejected(403, with_failure=False),
}
# Every way the remote KnowledgeFS service fails a forwarded request.
REMOTE_ERRORS: dict[str, Callable[[], Exception]] = {
    "remote_error": lambda: KnowledgeFSProductRemoteError("down"),
    "remote_error_failure": lambda: KnowledgeFSProductRemoteError(
        "down", failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE).as_failure()
    ),
    "resource_not_found": lambda: KnowledgeFSProductResourceNotFoundError("gone"),
    "resource_not_found_failure": lambda: KnowledgeFSProductResourceNotFoundError(
        "gone", failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE).as_failure()
    ),
    "unavailable": lambda: KnowledgeFSOperationUnavailableError("KnowledgeFS product remote is not configured"),
    **{f"rejected_{status}": _rejected(status, with_failure=False) for status in REJECTED_STATUSES},
    **{f"rejected_{status}_failure": _rejected(status, with_failure=True) for status in REJECTED_STATUSES},
}


@dataclass(frozen=True)
class ConsoleCase:
    """One console request with the answers its two collaborators give."""

    method: str
    path: str
    body: JsonValue = None
    # Remote replies in request order; a use case that asks more often gets ``None``.
    replies: tuple[JsonValue, ...] = ()
    issuer_error: Callable[[], Exception] | None = None
    issuer_error_at: int | None = None
    remote_error: Callable[[], Exception] | None = None
    remote_error_at: int | None = None
    enabled: bool = True
    rate_limited: bool = False
    # Send the body with this content type instead of JSON.
    content_type: str | None = None
    headers: tuple[tuple[str, str], ...] = ()
    # What Dify's file storage holds before the request, and how its reads fail.
    stored_files: tuple[tuple[str, bytes], ...] = ()
    storage_error: Callable[[], Exception] | None = None


def run_console_case(
    client: FlaskClient,
    issuer: RecordingCapabilityIssuer,
    remote: RecordingRemote,
    case: ConsoleCase,
    *,
    preview_requests: list[dict[str, object]] | None = None,
    storage: RecordingStorage | None = None,
) -> dict[str, object]:
    """Send the case and return everything observable about how the route behaved.

    ``preview_requests`` is the log of a query-image preview stand-in; routes that show query
    images pass it so that what they asked previews for is part of the result. Routes that serve
    stored files pass ``storage``, so the storage reads, the download headers and the bytes of a
    response that is not JSON are part of the result.
    """
    if preview_requests is not None:
        preview_requests.clear()
    if storage is not None:
        storage.files = dict(case.stored_files)
        storage.error = case.storage_error() if case.storage_error else None
        storage.reads.clear()
    issuer.calls.clear()
    remote.requests.clear()
    issuer.error = case.issuer_error() if case.issuer_error else None
    issuer.error_at = case.issuer_error_at
    remote.error = case.remote_error() if case.remote_error else None
    remote.error_at = case.remote_error_at
    remote.reply = None
    remote.replies = list(case.replies)
    if case.content_type is not None:
        response = client.open(
            case.path, method=case.method, data="{}", content_type=case.content_type, headers=dict(case.headers)
        )
    else:
        response = client.open(case.path, method=case.method, json=case.body, headers=dict(case.headers))
    result: dict[str, object] = {
        "status": response.status_code,
        "body": response.get_json(silent=True),
        "issued": list(issuer.calls),
        "forwarded": list(remote.requests),
    }
    if preview_requests is not None:
        result["preview_requests"] = list(preview_requests)
    if storage is not None:
        result["storage_reads"] = list(storage.reads)
        result["headers"] = {name: response.headers.get(name) for name in DOWNLOAD_HEADERS}
        result["content_hex"] = None if response.is_json else response.get_data().hex()
    return result
