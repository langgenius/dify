"""Stand-ins for the access check every KnowledgeFS use case runs before it forwards an operation."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceGrant


def space_grant(operation: KnowledgeFSOperation, *, workspace_id: str = "ws-1") -> SpaceGrant:
    return SpaceGrant(
        operation=operation,
        workspace_id=workspace_id,
        knowledge_space_id="ks-1",
        knowledge_space_revision=9,
        capability_token="capability-token",
        trace_id="trace-1",
        expires_at=datetime(2030, 1, 1, tzinfo=UTC),
    )


@dataclass
class RecordingSpaceAccess:
    """Grants every operation unless ``refusal`` is set, and records what was asked.

    ``expires_at`` replaces the expiry of every grant, so renewal of a short-lived grant can be driven.

    ``refused_operation`` limits the refusal to that operation, so a multi-step use case can be
    refused at any of its steps.
    """

    refusal: Exception | None = None
    refused_operation: KnowledgeFSOperation | None = None
    asked: list[dict[str, object]] = field(default_factory=list)
    expires_at: datetime | None = None

    def authorize(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> SpaceGrant:
        asked: dict[str, object] = {
            "workspace_id": workspace_id,
            "account_id": account_id,
            "control_space_id": control_space_id,
            "operation": operation,
            "resource_id": resource_id,
        }
        # Only a renewal names its trace, so the records of other use cases stay as they were.
        self.asked.append(asked if trace_id is None else {**asked, "trace_id": trace_id})
        if self.refusal is not None and self.refused_operation in (None, operation):
            raise self.refusal
        grant = space_grant(operation, workspace_id=workspace_id)
        return grant if self.expires_at is None else replace(grant, expires_at=self.expires_at)
