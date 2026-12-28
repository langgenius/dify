"""Console transport schemas for Workflow Checklist and publication error details."""

from fields.base import ResponseModel
from models.agent_config_entities import AgentCallCandidateKind
from services.agent_call_publication import CallAgentFindingReason, PublicationCheckStatus
from services.agent_call_publication_presentation import CallAgentFixKind


class PublicationReferenceResponse(ResponseModel):
    id: str
    kind: AgentCallCandidateKind | None = None
    name: str | None = None


class PublicationFixResponse(ResponseModel):
    kind: CallAgentFixKind
    node_id: str | None = None
    agent_id: str | None = None
    maintainer_id: str | None = None


class PublicationFindingResponse(ResponseModel):
    node_id: str | None = None
    node_title: str | None = None
    source_agent_id: str | None = None
    source_agent_name: str | None = None
    source_snapshot_id: str | None = None
    reference: PublicationReferenceResponse | None = None
    reason: CallAgentFindingReason
    can_edit: bool
    fix: PublicationFixResponse


class CallAgentChecklistResponse(ResponseModel):
    status: PublicationCheckStatus
    findings: list[PublicationFindingResponse]
