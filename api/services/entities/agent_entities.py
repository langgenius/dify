from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from models.agent import AgentIconType
from models.agent_config_entities import AgentCallCandidateKind, AgentSoulConfig, WorkflowNodeJobConfig


class ComposerVariant(StrEnum):
    WORKFLOW = "workflow"
    AGENT_APP = "agent_app"


class ComposerSaveStrategy(StrEnum):
    NODE_JOB_ONLY = "node_job_only"
    SAVE_TO_CURRENT_VERSION = "save_to_current_version"
    SAVE_AS_NEW_VERSION = "save_as_new_version"
    SAVE_AS_NEW_AGENT = "save_as_new_agent"
    SAVE_TO_ROSTER = "save_to_roster"
    ADD_CALL_AGENT = "add_call_agent"


class ComposerCandidateReceipt(BaseModel):
    """Original outcome of one candidate addition, separate from current draft state."""

    idempotency_key: str
    candidate_agent_id: str
    candidate_kind: AgentCallCandidateKind = Field(default_factory=lambda: AgentCallCandidateKind.EXTERNAL)
    applied: bool
    config_revision: str


class ComposerBindingPayload(BaseModel):
    binding_type: Literal["roster_agent", "inline_agent"]
    agent_id: str | None = None
    current_snapshot_id: str | None = None


class ComposerSoulLockPayload(BaseModel):
    locked: bool = True
    unlocked_from_version_id: str | None = None


class WorkflowAgentComposerQuery(BaseModel):
    snapshot_id: str | None = Field(default=None, max_length=255)


class ComposerSavePayload(BaseModel):
    variant: ComposerVariant
    binding: ComposerBindingPayload | None = None
    soul_lock: ComposerSoulLockPayload = Field(default_factory=ComposerSoulLockPayload)
    agent_soul: AgentSoulConfig | None = Field(
        default=None,
        description=(
            "For Agent draft saves and workflow node_job_only updates, omit config_files to preserve the latest "
            "server-managed files. An explicit list replaces the files, including an empty list to clear them."
        ),
    )
    node_job: WorkflowNodeJobConfig | None = None
    save_strategy: ComposerSaveStrategy
    version_note: str | None = None
    idempotency_key: str | None = None
    client_revision_id: str | None = None
    expected_config_revision: str | None = Field(default=None, min_length=1, max_length=36)
    candidate_agent_id: UUID | None = None
    candidate_kind: AgentCallCandidateKind = Field(default_factory=lambda: AgentCallCandidateKind.EXTERNAL)
    new_agent_name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    role: str | None = Field(default=None, max_length=255)
    icon_type: AgentIconType | None = None
    icon: str | None = Field(default=None, max_length=255)
    icon_background: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_variant_sections(self) -> "ComposerSavePayload":
        if self.save_strategy == ComposerSaveStrategy.ADD_CALL_AGENT:
            key = self.idempotency_key
            if self.candidate_agent_id is None or self.expected_config_revision is None:
                raise ValueError("Adding a Call agent requires a candidate ID and expected config revision.")
            if key is None or not key.strip() or len(key) > 128:
                raise ValueError("Adding a Call agent requires an idempotency key of at most 128 characters.")
            if self.agent_soul is not None or self.node_job is not None or self.binding is not None:
                raise ValueError("Adding a Call agent cannot include a full Composer save.")
        elif self.candidate_agent_id is not None or self.candidate_kind != AgentCallCandidateKind.EXTERNAL:
            raise ValueError("A candidate target can only be supplied when adding a Call agent.")
        if self.variant == ComposerVariant.AGENT_APP and self.node_job is not None:
            raise ValueError("Agent App Variant must not include workflow node job config")
        if self.variant == ComposerVariant.AGENT_APP and self.agent_soul is not None:
            if self.agent_soul.app_variables and self.save_strategy == ComposerSaveStrategy.NODE_JOB_ONLY:
                raise ValueError("Agent App Variant cannot use node_job_only save strategy")
        if self.variant == ComposerVariant.WORKFLOW and self.agent_soul is not None:
            if self.agent_soul.app_variables:
                raise ValueError("Workflow Variant must not include app variables")
            if self.agent_soul.app_features:
                raise ValueError("Workflow Variant must not include app features")
        return self


class WorkflowComposerCopyFromRosterPayload(BaseModel):
    source_agent_id: str = Field(min_length=1, max_length=255)
    source_snapshot_id: str | None = Field(default=None, max_length=255)
    idempotency_key: str | None = Field(default=None, max_length=255)


class RosterAgentCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    mode: Literal["agent"] = "agent"
    description: str = ""
    role: str = Field(default="", max_length=255)
    icon_type: AgentIconType | None = None
    icon: str | None = Field(default=None, max_length=255)
    icon_background: str | None = Field(default=None, max_length=255)
    agent_soul: AgentSoulConfig = Field(default_factory=AgentSoulConfig)
    version_note: str | None = None


class RosterAgentUpdatePayload(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    role: str | None = Field(default=None, max_length=255)
    icon_type: AgentIconType | None = None
    icon: str | None = Field(default=None, max_length=255)
    icon_background: str | None = Field(default=None, max_length=255)


class RosterListQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
    keyword: str | None = None


class ComposerCandidateCapabilities(BaseModel):
    human_roster_available: bool = False


class ComposerCandidatesResponse(BaseModel):
    variant: ComposerVariant
    allowed_node_job_candidates: dict[str, Any] = Field(default_factory=dict)
    allowed_soul_candidates: dict[str, Any] = Field(default_factory=dict)
    capabilities: ComposerCandidateCapabilities = Field(default_factory=ComposerCandidateCapabilities)
    # True when any candidate list was clipped to the per-list cap (ENG-615 §3.3).
    truncated: bool = False
