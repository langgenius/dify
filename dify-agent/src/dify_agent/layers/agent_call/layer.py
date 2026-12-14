"""Six controlled delegation tools and delivery at natural model-request boundaries."""

from __future__ import annotations

import asyncio
from hashlib import sha256
import json
from typing import cast, override
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from pydantic_ai import RunContext, Tool
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.capabilities.abstract import WrapRunHandler
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolReturnPart, UserPromptPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.run import AgentRunResult
from pydantic_ai.toolsets import FunctionToolset

from dify_agent.layers.agent_call.client import (
    ActionableDelivery,
    AgentCallAction,
    AgentCallClient,
    AgentCallClientError,
    ClosedDelivery,
    Delivery,
    PendingDelivery,
    PendingResults,
    TerminalDelivery,
    parse_delivery,
)
from dify_agent.layers.agent_call.configs import (
    AgentCallLayerConfig,
    AgentCallOutputFormat,
    AgentCallReceiptState,
    AgentCallState,
)
from dify_agent.runtime.cancellation import RunScopeClosed
from dify_agent.runtime.context import Deps

_DELIVERY_PREFIX = "Agent Call update:\n"


class Config(AgentCallLayerConfig):
    pass


class State(AgentCallState):
    pass


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Start(_Arguments):
    selector: str = Field(
        description='Target Agent UUID from configured call_agents, or "temporary" when temporary sub-agents are enabled.'
    )
    input: JsonValue = Field(description="Task prompt or structured JSON input for the sub-agent.")
    task_name: str | None = Field(
        default=None,
        description=(
            'For selector "temporary" only, optionally summarize this assignment in a short display name '
            '(up to 64 characters), e.g. "Quote comparison".'
        ),
    )
    material_ids: list[str] = Field(
        default_factory=list,
        description="Optional list of authorized file references (e.g. dify-file-ref:...) to pass to the sub-agent.",
    )
    output_format: AgentCallOutputFormat | None = Field(
        default=None,
        description="Optional expected output representation: text, json_object, json_array, number, or boolean.",
    )


class _Continue(_Arguments):
    previous_call_id: str = Field(description="UUID of the finished Call whose context you want to continue.")
    target_id: str = Field(description="Target Agent UUID (or temporary context target_id) from the previous Call.")
    input: JsonValue = Field(description="Follow-up prompt or structured JSON input for the continued Call.")
    material_ids: list[str] = Field(
        default_factory=list,
        description="Optional list of authorized file references to pass to this continued Call.",
    )
    temporary: bool = Field(default=False, description="Set true when continuing a temporary sub-agent context.")
    output_format: AgentCallOutputFormat | None = Field(
        default=None,
        description="Optional expected output representation: text, json_object, json_array, number, or boolean.",
    )


class _CallId(_Arguments):
    call_id: str = Field(description="UUID of an owned Agent Call returned by call_agent or continue_agent_call.")


class _Wait(_CallId):
    timeout_seconds: float = Field(
        default=30,
        ge=0,
        le=60,
        allow_inf_nan=False,
        description="Maximum seconds to wait for the Call to produce an actionable update or finish (0-60).",
    )


class _Query(_CallId):
    after_sequence: int = Field(
        default=0,
        ge=0,
        description="Return Call messages with sequence strictly greater than this number.",
    )


class _Supplement(_CallId):
    input: JsonValue = Field(description="Additional answer or information requested by a waiting sub-agent.")
    material_ids: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="Optional authorized file references to include with the supplement.",
    )


_TOOLS: tuple[tuple[str, AgentCallAction, type[BaseModel], str], ...] = (
    ("call_agent", AgentCallAction.START, _Start, "Delegate to a configured target UUID, or temporary when enabled."),
    (
        "continue_agent_call",
        AgentCallAction.CONTINUE,
        _Continue,
        "Continue a finished authorized context as a new Call.",
    ),
    ("query_agent_call", AgentCallAction.QUERY, _Query, "Read an owned Call's status and exchanged history."),
    (
        "wait_agent_call",
        AgentCallAction.WAIT,
        _Wait,
        "Wait for this Call's actionable request or independent terminal. Timeout does not cancel.",
    ),
    (
        "supplement_agent_call",
        AgentCallAction.SUPPLEMENT,
        _Supplement,
        "Append input and authorized material references to the original active Call. Never start a replacement automatically.",
    ),
    (
        "stop_agent_call",
        AgentCallAction.STOP,
        _CallId,
        "Request scoped cancellation. A receipt is not confirmed termination.",
    ),
)


def _json(value: BaseModel) -> dict[str, JsonValue]:
    return value.model_dump(mode="json", exclude_none=True)


def _model_view(value: JsonValue) -> JsonValue:
    """Remove private envelope fields without rewriting nested user or child data."""
    if isinstance(value, dict):
        return {key: item for key, item in value.items() if key not in {"delivery_token", "capability"}}
    return value


def _delivery_key(value: object) -> tuple[str, str] | None:
    if isinstance(value, str) and value.startswith(_DELIVERY_PREFIX):
        try:
            value = json.loads(value.removeprefix(_DELIVERY_PREFIX))
        except ValueError:
            return None
    if isinstance(value, dict) and value.get("kind") == "terminal":
        call_id, result = value.get("call_id"), value.get("result")
        key = result.get("key") if isinstance(result, dict) else None
        if isinstance(call_id, str) and isinstance(key, str):
            return call_id, key
    return None


def _request_key(ctx: RunContext[Deps], action: AgentCallAction) -> str:
    if not ctx.tool_call_id:
        raise AgentCallClientError("agent_call_native_tool_identity_missing")
    return sha256(f"{ctx.deps.run_id}:{ctx.tool_call_id}:{action.value}".encode()).hexdigest()


class Capability(AbstractCapability[Deps]):
    """Offer once per run; only successful actual requests yield checkpoint-eligible receipts.

    Explicit wait and automatic delivery share this run-local ledger. It never
    drives a new model turn. The API alone acknowledges the durable saved State.
    Failure/cancellation closes the API Parent best-effort; normal completion
    leaves persistence, ACK and close ordering to the API lifecycle owner.
    """

    def __init__(self, name: str) -> None:
        self.id = name
        self.name = name
        self._run_id: str | None = None
        self._closed = False
        self._offered: dict[tuple[str, str], TerminalDelivery] = {}
        self._auto_parts: list[tuple[UserPromptPart, tuple[str, str]]] = []
        self._tool_deliveries: dict[str, tuple[str, str]] = {}
        self._sequences: dict[str, int] = {}
        self._toolset = _DelegationTools(self)

    def _bind(self, deps: Deps) -> None:
        if self._run_id is None:
            self._run_id = deps.run_id
            deps.layers[self.name]["state"] = State(run_id=deps.run_id).model_dump(mode="json")
        elif self._run_id != deps.run_id:
            raise AgentCallClientError("agent_call_runtime_reuse")

    def _config(self, deps: Deps) -> Config:
        self._bind(deps)
        return Config.model_validate(deps.layers[self.name]["config"])

    def _client(self, deps: Deps) -> AgentCallClient:
        config = self._config(deps)
        return AgentCallClient(
            base_url=deps.services.inner_api_url,
            api_key=deps.services.inner_api_key,
            capability=config.capability,
            run_id=deps.run_id,
            http_client=deps.services.dify_api_http_client,
        )

    @override
    def get_toolset(self) -> FunctionToolset[Deps]:
        return self._toolset

    def _claim(self, event: Delivery, *, tool_call_id: str | None = None) -> dict[str, JsonValue]:
        """Atomically mark one ready delivery on the native event loop, without yielding."""
        if self._closed:
            return {"kind": "closed"}
        if isinstance(event, TerminalDelivery):
            key = (event.call_id, event.result.key)
            if key in self._offered:
                return {"kind": "already_in_context", "call_id": event.call_id}
            self._offered[key] = event
            if tool_call_id is not None:
                self._tool_deliveries[tool_call_id] = key
        elif isinstance(event, ActionableDelivery):
            if event.sequence <= self._sequences.get(event.call_id, 0):
                return {"kind": "already_in_context", "call_id": event.call_id}
            self._sequences[event.call_id] = event.sequence
        return cast(dict[str, JsonValue], _model_view(_json(event)))

    @override
    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self._bind(ctx.deps)
        if not self._closed:
            try:
                await self._pending(ctx.deps, request_context)
            except (AgentCallClientError, ValidationError):
                # A read failure must not claim receipt, terminal consumption or a new model turn.
                pass
        return request_context

    async def _pending(self, deps: Deps, request_context: ModelRequestContext) -> None:
        """Drain strictly advancing pending pages within this existing model request only."""
        cursor: str | None = None
        seen: set[str] = set()
        while not self._closed:
            arguments: dict[str, JsonValue] = {} if cursor is None else {"after_call_id": cursor}
            payload = await self._client(deps).request(AgentCallAction.PENDING, arguments)
            if payload.get("kind") == "closed":
                self._closed = True
                raise RunScopeClosed("Agent Call Parent is closed")
            pending = PendingResults.model_validate(payload)
            for event in pending.results:
                if isinstance(event, TerminalDelivery):
                    claimed = self._claim(event)
                    if claimed["kind"] != "already_in_context":
                        part = UserPromptPart(content=_DELIVERY_PREFIX + json.dumps(claimed, ensure_ascii=False))
                        self._auto_parts.append((part, (event.call_id, event.result.key)))
                        request_context.messages.append(ModelRequest(parts=[part]))
            following = pending.next_call_id
            if following is None:
                return
            try:
                following = str(UUID(following))
            except ValueError as exc:
                raise AgentCallClientError("agent_call_protocol_error") from exc
            if following in seen:
                raise AgentCallClientError("agent_call_protocol_error")
            seen.add(following)
            cursor = following

    @override
    async def after_model_request(
        self, ctx: RunContext[Deps], *, request_context: ModelRequestContext, response: ModelResponse
    ) -> ModelResponse:
        """Record only API deliveries present in the successful provider request, not an HTTP ACK."""
        self._bind(ctx.deps)
        included: set[tuple[str, str]] = set()
        for message in request_context.messages:
            if isinstance(message, ModelRequest):
                for part in message.parts:
                    if isinstance(part, UserPromptPart):
                        included.update(
                            key
                            for trusted_part, key in self._auto_parts
                            if part is trusted_part and _delivery_key(part.content) == key
                        )
                    elif isinstance(part, ToolReturnPart):
                        expected = self._tool_deliveries.get(part.tool_call_id)
                        if expected is not None and _delivery_key(part.content) == expected:
                            included.add(expected)
        state = State.model_validate(ctx.deps.layers[self.name]["state"])
        known = {receipt.delivery_token for receipt in state.receipts}
        state.receipts.extend(
            AgentCallReceiptState(call_id=key[0], delivery_token=self._offered[key].delivery_token)
            for key in sorted(included)
            if self._offered[key].delivery_token not in known
        )
        ctx.deps.layers[self.name]["state"] = state.model_dump(mode="json")
        return response

    @override
    async def wrap_run(self, ctx: RunContext[Deps], *, handler: WrapRunHandler) -> AgentRunResult:
        self._bind(ctx.deps)
        try:
            return await handler()
        except BaseException:
            self._closed = True
            try:
                await asyncio.shield(asyncio.wait_for(self._client(ctx.deps).request(AgentCallAction.CLOSE, {}), 2.0))
            except (Exception, asyncio.CancelledError):
                pass
            raise

    async def invoke(
        self, ctx: RunContext[Deps], action: AgentCallAction, arguments: BaseModel
    ) -> dict[str, JsonValue]:
        """Translate only admitted model arguments; all authority and mutation keys are runtime-owned."""
        if self._closed:
            return {"kind": "closed"}
        config = self._config(ctx.deps)
        body = _json(arguments)
        candidates = {candidate.target_id: candidate for candidate in config.candidates}
        if isinstance(arguments, _Start):
            body.pop("selector")
            body.pop("task_name", None)
            if arguments.selector == "temporary":
                if not config.allow_temporary:
                    return {"kind": "rejected", "reason": "temporary_agents_disabled"}
                # The API needs the complete label to redact credentials before applying the display limit.
                task_name = (arguments.task_name or "").replace("\x00", "").strip()
                if task_name:
                    body["task_name"] = task_name
                body["target_kind"] = "temporary"
                body["target_id"] = str(uuid5(NAMESPACE_URL, _request_key(ctx, action)))
            else:
                candidate = candidates.get(arguments.selector)
                if candidate is None:
                    return {"kind": "rejected", "reason": "target_not_configured"}
                body.update(target_id=candidate.target_id, target_kind=candidate.target_kind.value)
        elif isinstance(arguments, _Continue):
            body.pop("temporary")
            target_id = str(UUID(arguments.target_id))
            if arguments.temporary:
                if not config.allow_temporary:
                    return {"kind": "rejected", "reason": "temporary_agents_disabled"}
                body.update(target_id=target_id, target_kind="temporary")
            else:
                candidate = candidates.get(target_id)
                if candidate is None:
                    return {"kind": "rejected", "reason": "target_not_configured"}
                body.update(target_id=target_id, target_kind=candidate.target_kind.value)
        elif isinstance(arguments, _Wait):
            return await self._wait(ctx, arguments)
        if action in {AgentCallAction.START, AgentCallAction.CONTINUE, AgentCallAction.SUPPLEMENT}:
            body["idempotency_key"] = _request_key(ctx, action)
        return cast(dict[str, JsonValue], _model_view(await self._client(ctx.deps).request(action, body)))

    async def _wait(self, ctx: RunContext[Deps], arguments: _Wait) -> dict[str, JsonValue]:
        deadline = asyncio.get_running_loop().time() + arguments.timeout_seconds
        while not self._closed:
            remaining = deadline - asyncio.get_running_loop().time()
            budget = min(15.0, remaining) if remaining > 0 else 0.25
            try:
                payload = await asyncio.wait_for(
                    self._client(ctx.deps).request(
                        AgentCallAction.WAIT,
                        {"call_id": arguments.call_id, "after_sequence": self._sequences.get(arguments.call_id, 0)},
                        timeout_seconds=budget,
                    ),
                    timeout=budget,
                )
            except TimeoutError:
                return {"kind": "timeout", "call_id": arguments.call_id}
            except AgentCallClientError as exc:
                if exc.reason == "agent_call_transport_unavailable" and asyncio.get_running_loop().time() >= deadline:
                    return {"kind": "timeout", "call_id": arguments.call_id}
                raise
            if payload.get("kind") in {"error", "already_in_context"}:
                observed_call = payload.get("call_id")
                if observed_call is not None and observed_call != arguments.call_id:
                    raise AgentCallClientError("agent_call_protocol_error")
                return cast(dict[str, JsonValue], _model_view(payload))
            event = parse_delivery(payload)
            if event.call_id is not None and event.call_id != arguments.call_id:
                raise AgentCallClientError("agent_call_protocol_error")
            if isinstance(event, ClosedDelivery):
                self._closed = True
                raise RunScopeClosed("Agent Call Parent is closed")
            if not isinstance(event, PendingDelivery):
                return self._claim(event, tool_call_id=ctx.tool_call_id)
            self._sequences[arguments.call_id] = max(self._sequences.get(arguments.call_id, 0), event.sequence)
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return {"kind": "timeout", "call_id": arguments.call_id}
            await asyncio.sleep(min(0.2, remaining))
        return {"kind": "closed", "call_id": arguments.call_id}


class _DelegationTools(FunctionToolset[Deps]):
    def __init__(self, owner: Capability) -> None:
        self._owner = owner
        self._loaded = False
        super().__init__(id=owner.name, instructions=self._render_instructions)

    def _render_instructions(self, ctx: RunContext[Deps]) -> str:
        config = self._owner._config(ctx.deps)
        candidates = [candidate.model_dump(mode="json") for candidate in config.candidates]
        return (
            "Delegate only to these stable target IDs; names are display labels. Do not reissue uncertain submissions "
            "or treat progress, wait timeout or cancellation receipt as a terminal. Output format checks do not prove "
            "a business conclusion; interpret the result, errors and artifacts. Temporary creation is "
            + ("enabled. " if config.allow_temporary else "disabled. ")
            + json.dumps(candidates, ensure_ascii=False)
        )

    @override
    async def get_tools(self, ctx: RunContext[Deps]):
        if not self._loaded:
            config = self._owner._config(ctx.deps)
            for name, action, argument_type, description in _TOOLS:
                schema = argument_type.model_json_schema()
                if argument_type is _Start:
                    choices = [candidate.target_id for candidate in config.candidates]
                    if config.allow_temporary:
                        choices.append("temporary")
                    if choices:
                        schema["properties"]["selector"]["enum"] = choices
                self.add_tool(self._build(name, action, argument_type, description, schema))
            self._loaded = True
        return await super().get_tools(ctx)

    def _build(
        self, name: str, action: AgentCallAction, argument_type: type[BaseModel], description: str, schema: dict
    ) -> Tool[Deps]:
        async def invoke(ctx: RunContext[Deps], **kwargs: object) -> dict[str, JsonValue]:
            try:
                return await self._owner.invoke(ctx, action, argument_type.model_validate(kwargs))
            except (ValidationError, ValueError):
                return {"kind": "rejected", "reason": "invalid_call_arguments"}
            except AgentCallClientError as exc:
                return {"kind": "unavailable", "reason": exc.reason, "outcome_uncertain": exc.uncertain}

        return Tool.from_schema(invoke, name=name, description=description, json_schema=schema, takes_ctx=True)
