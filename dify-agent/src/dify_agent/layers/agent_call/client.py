"""Fixed inner-API delegation transport; no caller-selected endpoints or scope."""

from dataclasses import dataclass, field
from enum import StrEnum
import re
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError


class AgentCallAction(StrEnum):
    START = "start"
    CONTINUE = "continue"
    QUERY = "query"
    WAIT = "wait"
    SUPPLEMENT = "supplement"
    STOP = "stop"
    PENDING = "pending"
    TRY_FINALIZE = "try_finalize"
    ACK = "ack"
    CLOSE = "close"


class AgentCallClientError(RuntimeError):
    """Safe transport/protocol failure, never remote bodies, URLs or capability values."""

    def __init__(self, reason: str, *, uncertain: bool = False) -> None:
        self.reason = reason
        self.uncertain = uncertain
        super().__init__(reason)


class CallArtifact(BaseModel):
    """A durable authorized file locator, with no embedded download credential."""

    reference: str = Field(min_length=1, max_length=1024)
    name: str
    mime_type: str
    size: int = Field(ge=0)
    source_url: str | None = None

    model_config = ConfigDict(extra="forbid")


class TerminalPayload(BaseModel):
    key: str
    status: str
    output_data: JsonValue = None
    reason: str | None = None
    files: list[CallArtifact] | None = None

    model_config = ConfigDict(extra="allow")


class TerminalDelivery(BaseModel):
    kind: Literal["terminal"]
    call_id: str
    delivery_token: str
    result: TerminalPayload

    model_config = ConfigDict(extra="forbid")


class ActionableDelivery(BaseModel):
    kind: Literal["actionable"]
    call_id: str
    sequence: int = Field(gt=0)
    payload: JsonValue

    model_config = ConfigDict(extra="forbid")


class PendingDelivery(BaseModel):
    kind: Literal["pending"]
    call_id: str | None = None
    sequence: int = Field(default=0, ge=0)

    model_config = ConfigDict(extra="forbid")


class EndedDelivery(BaseModel):
    """One Call's local wait ended while its execution can still be reconciled."""

    kind: Literal["ended"]
    call_id: str
    status: str
    reason: str
    partial_events: list[JsonValue] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class ClosedDelivery(BaseModel):
    kind: Literal["closed"]
    call_id: str | None = None
    reason: str | None = None

    model_config = ConfigDict(extra="forbid")


Delivery = Annotated[
    TerminalDelivery | ActionableDelivery | PendingDelivery | EndedDelivery | ClosedDelivery,
    Field(discriminator="kind"),
]
DELIVERY_ADAPTER = TypeAdapter(Delivery)


class PendingResults(BaseModel):
    results: list[TerminalDelivery | ActionableDelivery] = Field(default_factory=list)
    next_call_id: str | None = None
    next_question_id: str | None = None
    has_calls: bool = False

    model_config = ConfigDict(extra="forbid")


def parse_delivery(payload: dict[str, JsonValue]) -> Delivery:
    """Validate the API's tagged event; an actionable request can never become a terminal."""
    try:
        return DELIVERY_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        raise AgentCallClientError("agent_call_protocol_error") from exc


@dataclass(slots=True)
class AgentCallClient:
    """Borrow the lifespan client, URL and inner key; bind every operation to the actual run."""

    base_url: str
    api_key: str = field(repr=False)
    capability: str = field(repr=False)
    run_id: str
    http_client: httpx.AsyncClient = field(repr=False)

    async def request(
        self, action: AgentCallAction, arguments: dict[str, JsonValue], *, timeout_seconds: float = 15.0
    ) -> dict[str, JsonValue]:
        """Submit once to the fixed endpoint; uncertain writes are never retried automatically."""
        if {"capability", "run_id", "action"} & arguments.keys():
            raise AgentCallClientError("agent_call_authority_override")
        if (
            not self.base_url
            or not self.api_key
            or not self.capability
            or not self.run_id
            or self.http_client.is_closed
        ):
            raise AgentCallClientError("agent_call_configuration_unavailable")
        try:
            response = await self.http_client.post(
                self.base_url.rstrip("/") + "/inner/api/agent-call/runtime",
                headers={"X-Inner-Api-Key": self.api_key},
                json={**arguments, "capability": self.capability, "run_id": self.run_id, "action": action.value},
                timeout=timeout_seconds,
            )
        except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
            raise AgentCallClientError("agent_call_configuration_unavailable") from exc
        except httpx.RequestError as exc:
            raise AgentCallClientError("agent_call_transport_unavailable", uncertain=True) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise AgentCallClientError("agent_call_protocol_error", uncertain=response.status_code < 400) from exc
        if response.status_code >= 400:
            reason = payload.get("code") if isinstance(payload, dict) else None
            safe = (
                reason
                if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_.-]{1,96}", reason)
                else "agent_call_denied"
            )
            raise AgentCallClientError(safe, uncertain=response.status_code >= 500)
        if not isinstance(payload, dict):
            raise AgentCallClientError("agent_call_protocol_error", uncertain=True)
        try:
            return TypeAdapter(dict[str, JsonValue]).validate_python(payload)
        except ValidationError as exc:
            raise AgentCallClientError("agent_call_protocol_error", uncertain=True) from exc
