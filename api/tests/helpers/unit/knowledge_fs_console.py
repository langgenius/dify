"""Recording stand-ins for the two collaborators every console KnowledgeFS route ends at.

A console request authorizes one operation (the capability issuer) and forwards it (the remote
client). Route tests replace exactly these two, so everything between the HTTP request and the
remote call is the code under test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import JsonValue

from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.product_remote import KnowledgeFSRemoteJSONRequest

WORKSPACE_ID = "workspace-1"
ACCOUNT_ID = "account-1"
KNOWLEDGE_SPACE_ID = "ks-1"


@dataclass
class RecordingCapabilityIssuer:
    """Grants every interactive capability unless ``error`` is set, and records what was asked."""

    error: Exception | None = None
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
        if self.error is not None:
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
    """Answers every JSON request with ``reply`` unless ``error`` is set, and records the request."""

    reply: JsonValue = None
    error: Exception | None = None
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
        if self.error is not None:
            raise self.error
        return self.reply
