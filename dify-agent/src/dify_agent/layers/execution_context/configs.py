"""Client-safe DTOs for the Dify execution-context layer.

This layer carries both Dify product execution context (tenant, user, workflow,
invoke source) and Agent backend runtime mode. The product-facing fields are
used by trusted server-side boundaries such as the Agent Stub when they
need to reconstruct Dify API file-access scope without granting the sandbox any
direct inner-API credentials. Knowledge-base layers also read ``user_from`` from
this shared config so the inner Dify API can distinguish platform-user and
end-user searches without making that caller identity model-controlled.
Server-only plugin-daemon settings are injected by the runtime runtime services
and therefore do not appear in this public schema.
"""

from typing import Annotated, ClassVar, Literal, TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DifyExecutionContextAgentMode: TypeAlias = Literal[
    "workflow_run",
    "single_step",
    "agent_app",
    "babysit",
    "fasten",
]
DifyExecutionContextAgentConfigVersionKind: TypeAlias = Literal["snapshot", "draft", "build_draft"]
DifyExecutionContextUserFrom: TypeAlias = Literal["account", "end-user"]
DifyExecutionContextInvokeFrom: TypeAlias = Literal[
    "service-api",
    "mcp",
    "openapi",
    "web-app",
    "trigger",
    "explore",
    "debugger",
    "published",
    "validation",
]


class ApplicationTracingContext(BaseModel):
    """API-issued application tracing policy; never contains exporter credentials.

    ``run_id`` refers to the API's durable tracing run, not the Agent backend's
    execution id. The parent identifies the owning message or workflow node.
    """

    version: Literal[1] = 1
    run_id: UUID
    invocation_id: UUID
    trace_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    parent_span_id: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
    session_id: str
    capture_content: bool
    sampled: bool = True

    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("trace_id", "parent_span_id")
    @classmethod
    def validate_nonzero_id(cls, value: str) -> str:
        if int(value, 16) == 0:
            raise ValueError("OpenTelemetry ids must be nonzero")
        return value


class TemporaryCallCapability(BaseModel):
    """Private attempt authority, bound to the actual run before Stub token signing."""

    call_id: UUID = Field(repr=False)
    dispatch_token: UUID = Field(repr=False)
    run_id: UUID | None = Field(default=None, repr=False)

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class AgentCallFileAuthority(BaseModel):
    """Internal attempt credentials carried by the signed file control plane."""

    run_id: str = Field(min_length=1, max_length=64, repr=False)
    capability: str | None = Field(default=None, min_length=1, max_length=4096, repr=False)
    call_id: str | None = Field(default=None, min_length=1, max_length=64, repr=False)
    dispatch_token: str | None = Field(default=None, min_length=1, max_length=64, repr=False)

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @model_validator(mode="after")
    def validate_scope(self) -> "AgentCallFileAuthority":
        if (self.call_id is None) != (self.dispatch_token is None) or (
            self.capability is None and self.call_id is None
        ):
            raise ValueError("Invalid file control-plane authority")
        return self


class DifyExecutionContextLayerConfig(BaseModel):
    """Public config for Dify execution identity and daemon transport context."""

    tenant_id: str
    user_id: str | None = None
    user_from: DifyExecutionContextUserFrom | None = None
    app_id: str | None = None
    workflow_id: str | None = None
    workflow_run_id: str | None = None
    node_id: str | None = None
    node_execution_id: str | None = None
    conversation_id: str | None = None
    agent_id: str | None = None
    agent_config_version_id: str | None = None
    agent_config_version_kind: DifyExecutionContextAgentConfigVersionKind | None = None
    agent_mode: DifyExecutionContextAgentMode
    invoke_from: DifyExecutionContextInvokeFrom
    trace_id: str | None = None
    tracing: ApplicationTracingContext | None = None
    temporary_call: TemporaryCallCapability | None = Field(
        default=None, repr=False, exclude_if=lambda value: value is None
    )
    agent_call_authority: AgentCallFileAuthority | None = Field(
        default=None, repr=False, exclude_if=lambda value: value is None
    )

    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid", arbitrary_types_allowed=True, hide_input_in_errors=True
    )

    @model_validator(mode="after")
    def restrict_temporary_config_scope(self) -> "DifyExecutionContextLayerConfig":
        if self.temporary_call is not None and (
            self.agent_config_version_id is not None or self.agent_config_version_kind is not None
        ):
            raise ValueError("Temporary execution must not expose an Agent configuration version")
        return self


__all__ = [
    "AgentCallFileAuthority",
    "ApplicationTracingContext",
    "DifyExecutionContextAgentConfigVersionKind",
    "DifyExecutionContextAgentMode",
    "DifyExecutionContextInvokeFrom",
    "DifyExecutionContextLayerConfig",
    "DifyExecutionContextUserFrom",
    "TemporaryCallCapability",
]
