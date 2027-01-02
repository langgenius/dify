"""Console projections for the agent delegation target catalog."""

from pydantic import BaseModel, Field

from fields.base import ResponseModel
from models.agent_config_entities import AgentCallCandidateKind
from services.agent_call_targets.contracts import TargetState


class CallTargetListQuery(BaseModel):
    kind: AgentCallCandidateKind | None = None
    keyword: str = Field(default="", max_length=100)
    page: int = Field(default=1, ge=1, le=10000)
    limit: int = Field(default=20, ge=1, le=100)


class CallTargetIdentity(ResponseModel):
    kind: AgentCallCandidateKind
    id: str


class CallTargetListItem(ResponseModel):
    target: CallTargetIdentity
    name: str
    version_id: str


class CallTargetListResponse(ResponseModel):
    items: list[CallTargetListItem]
    has_more: bool
    can_connect_external: bool


class CallTargetReferenceStatus(ResponseModel):
    target: CallTargetIdentity
    state: TargetState
    name: str | None = None
    version_id: str | None = None


class CallTargetReferencesResponse(ResponseModel):
    items: list[CallTargetReferenceStatus]


class CallTargetSkillResponse(ResponseModel):
    id: str
    name: str
    description: str
    examples: list[str]
    input_modes: list[str]
    output_modes: list[str]


class CallTargetInputResponse(ResponseModel):
    name: str
    type: str
    required: bool
    label: str


class CallTargetCard(ResponseModel):
    name: str
    description: str
    version_id: str
    version: str | None = None
    input_modes: list[str]
    output_modes: list[str]
    skills: list[CallTargetSkillResponse]
    inputs: list[CallTargetInputResponse]


class CallTargetCardResponse(ResponseModel):
    target: CallTargetIdentity
    card: CallTargetCard
    can_edit: bool
