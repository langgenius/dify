"""Detached observed usage and trace links for a delegated execution."""

from decimal import Decimal

from pydantic import BaseModel, Field

from .contracts import TargetKind


class AgentCallUsageView(BaseModel):
    """Use opaque identity to deduplicate one actual execution across permitted views."""

    usage_id: str
    source: TargetKind
    total_tokens: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost: Decimal | None = None
    currency: str | None = None


class AgentCallTraceLink(BaseModel):
    url: str
    span_id: str


class AgentCallUsageSummary(BaseModel):
    """Count distinct executions visible from the admitted branch."""

    reported_executions: int
    unknown_executions: int
    unconfirmed_calls: int
    native_tokens: int | None = None
    external_reported_tokens: int | None = None
    native_cost_by_currency: dict[str, Decimal] = Field(default_factory=dict)
