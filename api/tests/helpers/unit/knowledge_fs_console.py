"""Recording stand-ins for the two collaborators every console KnowledgeFS route ends at.

A console request authorizes one operation (the capability issuer) and forwards it (the remote
client). Route tests replace exactly these two, so everything between the HTTP request and the
remote call is the code under test.
"""

from __future__ import annotations

from collections.abc import Callable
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
                "operation_id": str(operation_id),
                "resource_id": resource_id,
            }
        )
        if self.error is not None and self.error_at in (None, len(self.calls) - 1):
            raise self.error
        return KnowledgeFSIssuedProductCapability(
            token="capability-token",
            expires_at=datetime(2030, 1, 1, tzinfo=UTC),
            operation_id=str(operation_id),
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
                "operation_id": str(request.operation_id),
                "method": str(request.method),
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
        failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE) if with_failure else None,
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
        "down", failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE)
    ),
    "resource_not_found": lambda: KnowledgeFSProductResourceNotFoundError("gone"),
    "resource_not_found_failure": lambda: KnowledgeFSProductResourceNotFoundError(
        "gone", failure=KnowledgeFSPublicFailureResponse.model_validate(FAILURE)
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


def run_console_case(
    client: FlaskClient,
    issuer: RecordingCapabilityIssuer,
    remote: RecordingRemote,
    case: ConsoleCase,
    *,
    preview_requests: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Send the case and return everything observable about how the route behaved.

    ``preview_requests`` is the log of a query-image preview stand-in; routes that show query
    images pass it so that what they asked previews for is part of the result.
    """
    if preview_requests is not None:
        preview_requests.clear()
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
    return result
