"""API-prepared delegation declarations and checkpoint-eligible delivery receipts."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AgentCallTargetKind(StrEnum):
    DIFY = "dify"
    EXTERNAL = "external"


class AgentCallOutputFormat(StrEnum):
    TEXT = "text"
    JSON_OBJECT = "json_object"
    JSON_ARRAY = "json_array"
    NUMBER = "number"
    BOOLEAN = "boolean"


class AgentCallInput(BaseModel):
    name: str
    type: str
    required: bool = False
    label: str = ""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentCallSkill(BaseModel):
    id: str
    name: str
    description: str = ""
    examples: tuple[str, ...] = ()
    input_modes: tuple[str, ...] = ()
    output_modes: tuple[str, ...] = ()

    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentCallCandidate(BaseModel):
    target_id: str
    target_kind: AgentCallTargetKind
    name: str
    description: str = ""
    version_id: str
    input_modes: tuple[str, ...] = ()
    output_modes: tuple[str, ...] = ()
    inputs: tuple[AgentCallInput, ...] = ()
    skills: tuple[AgentCallSkill, ...] = ()

    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("target_id")
    @classmethod
    def canonical_target(cls, value: str) -> str:
        return str(UUID(value))


class AgentCallLayerConfig(BaseModel):
    """Private API authority, with no configurable URL, actor, scope or tool names."""

    capability: str = Field(min_length=1, max_length=16384, repr=False)
    candidates: list[AgentCallCandidate] = Field(default_factory=list)
    allow_temporary: bool = False

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @model_validator(mode="after")
    def distinct_targets(self) -> "AgentCallLayerConfig":
        if len({item.target_id for item in self.candidates}) != len(self.candidates):
            raise ValueError("Delegation candidates must have distinct stable IDs")
        return self


class AgentCallReceiptState(BaseModel):
    """A terminal included in a successful actual model request, awaiting API checkpoint ACK."""

    call_id: str
    delivery_token: str

    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentCallState(BaseModel):
    """Only the API's durable snapshot consumer may ACK these receipts.

    Config and capability never enter State. A model request error cannot append
    a receipt; native response success alone does not issue a durable ACK.
    """

    run_id: str | None = None
    receipts: list[AgentCallReceiptState] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")
