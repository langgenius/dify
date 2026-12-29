"""Native child mailbox: scoped supplements and questions at existing model/tool boundaries.

The API binds this private configuration to one durable Call and the actual
backend run. No model argument can select authority, run identity or endpoints.
A provisional answer with unread input is reviewed before it can become final.
Reading mail never acknowledges a terminal result.
"""

from __future__ import annotations

import asyncio
from hashlib import sha256
import json
from typing import Literal, cast, override
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, field_validator, model_validator
from pydantic_ai import Agent, RunContext, Tool
from pydantic_ai.capabilities import AbstractCapability, ValidatedToolArgs
from pydantic_ai.capabilities.abstract import AgentNode, NodeResult
from pydantic_ai.exceptions import SkipToolExecution
from pydantic_ai.messages import ToolCallPart, UserPromptPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import FunctionToolset
from pydantic_graph import End

from dify_agent.agent_stub.protocol import is_canonical_dify_file_reference
from dify_agent.layers.agent_call.client import CallArtifact
from dify_agent.layers.agent_call.output import CandidateOutput
from dify_agent.layers.agent_files import upload_call_artifact
from dify_agent.protocol.schemas import AgentCallInputGapReason
from dify_agent.runtime.cancellation import RunScopeClosed
from dify_agent.runtime.context import Deps

# Give a fresh child one recovery tick to confirm an accepted run whose
# create receipt was lost. Subsequent mailbox operations keep a short budget.
_BINDING_SECONDS = 12.0
_MAIL_SECONDS = 2.0
_POLL_SECONDS = 0.1
_MAX_PAGES = 32
_MAX_INPUT_REVIEWS = 8
_PREFIX = "Parent Agent supplement:\n"


class Config(BaseModel):
    """API-issued attempt identity; secrets never enter repr, errors, tool schemas or saved State."""

    call_id: str = Field(repr=False)
    dispatch_token: str = Field(repr=False)

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)

    @field_validator("call_id", "dispatch_token")
    @classmethod
    def canonical_identity(cls, value: str) -> str:
        if str(UUID(value)) != value:
            raise ValueError("Invalid child runtime identity")
        return value


class State(BaseModel):
    """A cursor belongs to this actual run only; continuation runs start a new Call mailbox."""

    run_id: str | None = None
    after_sequence: int = Field(default=0, ge=0)

    model_config = ConfigDict(extra="forbid")


class ChildMailboxError(RuntimeError):
    """A fixed safe error, without peer bodies, URLs or private attempt values."""


class _Material(BaseModel):
    transfer_method: Literal["local_file", "tool_file"]
    reference: str = Field(max_length=512)

    model_config = ConfigDict(extra="forbid")

    @field_validator("reference")
    @classmethod
    def canonical_reference(cls, value: str) -> str:
        if not is_canonical_dify_file_reference(value):
            raise ValueError("Invalid supplement file reference")
        return value


class _Message(BaseModel):
    sequence: int = Field(gt=0, strict=True)
    payload: JsonValue
    unavailable: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    question_sequence: int | None = Field(default=None, gt=0, strict=True, exclude_if=lambda value: value is None)
    material_ids: list[str] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)
    materials: list[_Material] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)
    material_status: Literal["material_unavailable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    model_config = ConfigDict(extra="forbid")


class _Ready(BaseModel):
    kind: Literal["ready"]
    messages: list[_Message]
    next_sequence: int = Field(ge=0, strict=True)
    has_more: bool = Field(strict=True)

    model_config = ConfigDict(extra="forbid")


class _Question(BaseModel):
    question: str = Field(min_length=1, max_length=2048)
    completed_work: str = Field(default="", max_length=4096, description="Summarize only verified work so far.")
    artifacts: list[JsonValue] = Field(
        default_factory=list,
        max_length=100,
        description="Partial results. Deliver files with deliver_agent_call_file first.",
    )
    timeout_seconds: float = Field(default=30, ge=0, le=60, allow_inf_nan=False)

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @field_validator("question")
    @classmethod
    def nonblank_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must not be blank")
        return value


class _ArtifactSelection(BaseModel):
    """Select one child-owned file and optionally identify its position in a named output."""

    path: str | None = Field(default=None, min_length=1, max_length=1024)
    reference: str | None = Field(default=None, min_length=1, max_length=512)
    variable_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Optional output variable name, paired with variable_type.",
    )
    variable_type: Literal["file", "array[file]"] | None = Field(
        default=None, description="Use file for a single file or array[file] for each member of a named array."
    )
    variable_index: int | None = Field(
        default=None, strict=True, ge=0, le=9999, description="Required zero-based position for array[file]."
    )

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @field_validator("variable_name", mode="before")
    @classmethod
    def trim_variable_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_selection(self) -> _ArtifactSelection:
        if (self.path is None) == (self.reference is None):
            raise ValueError("Provide one workspace path or one canonical Dify file reference")
        if self.reference is not None and not is_canonical_dify_file_reference(self.reference):
            raise ValueError("Invalid artifact file reference")
        if self.variable_name is None and self.variable_type is None and self.variable_index is None:
            return self
        if self.variable_name is None or self.variable_type is None:
            raise ValueError("Named file outputs require both variable_name and variable_type")
        if any(ord(char) < 32 or ord(char) == 127 for char in self.variable_name):
            raise ValueError("Invalid output variable name")
        if self.variable_type == "array[file]" and self.variable_index is None:
            raise ValueError("File arrays require an explicit variable_index")
        if self.variable_type == "file" and self.variable_index not in (None, 0):
            raise ValueError("Single file outputs can only have index zero")
        return self


type _ChildAction = Literal["read", "try_finalize", "request_input", "expire_input", "publish_artifact"]


class Capability(AbstractCapability[Deps]):
    """Present mail before a model request and seal it before committing a normal answer."""

    def __init__(self, name: str) -> None:
        self.id = name
        self.name = name
        self._run_id: str | None = None
        self._closed = False
        self._assignment_verified = False
        self._reviews = 0
        self.candidate = CandidateOutput()
        self.candidate.has_calls = True
        self._submitted_gap: tuple[str | None, AgentCallInputGapReason] | None = None
        self.input_gap_reason: AgentCallInputGapReason | None = None
        self._toolset = FunctionToolset[Deps](id=name)
        self._toolset.add_tool(
            Tool.from_schema(
                self.request_parent_input,
                name="request_parent_input",
                description=(
                    "Ask the calling Parent Agent for missing input. Include completed work and any partial results. "
                    "A timeout or unavailable answer ends this Call with those results and the open question. "
                    "For a supplement file, use dify-agent file download with its transfer_method and reference."
                ),
                json_schema=_Question.model_json_schema(),
                takes_ctx=True,
                sequential=True,
            )
        )
        self._toolset.add_tool(
            Tool.from_schema(
                self.deliver_file,
                name="deliver_agent_call_file",
                description=(
                    "Deliver a file to the calling Parent. Provide either a relative workspace path "
                    "or the canonical Dify file reference returned by a tool in this run. "
                    "When an output directory is assigned, use it for workspace paths. "
                    "Use this tool for every file you return. Report the filename in your answer, "
                    "never a sandbox path, download URL or transfer credential."
                ),
                json_schema=_ArtifactSelection.model_json_schema(),
                takes_ctx=True,
                sequential=True,
            )
        )

    def _bind(self, deps: Deps) -> State:
        if self._run_id is not None and self._run_id != deps.run_id:
            raise ChildMailboxError("agent_call_child_runtime_reuse")
        self._run_id = deps.run_id
        state = State.model_validate(deps.layers[self.name]["state"])
        if state.run_id != deps.run_id:
            state = State(run_id=deps.run_id)
            deps.layers[self.name]["state"] = state.model_dump(mode="json")
        return state

    def _advance(self, deps: Deps, sequence: int) -> None:
        state = self._bind(deps)
        state.after_sequence = max(state.after_sequence, sequence)
        deps.layers[self.name]["state"] = state.model_dump(mode="json")

    @override
    def get_toolset(self) -> FunctionToolset[Deps]:
        return self._toolset

    @override
    async def before_tool_execute(
        self, ctx: RunContext[Deps], *, call: ToolCallPart, tool_def: ToolDefinition, args: ValidatedToolArgs
    ) -> ValidatedToolArgs:
        """A sequential question can end the run before sibling tools from this model step execute."""
        if self._closed:
            raise SkipToolExecution({"kind": "closed"})
        return args

    async def _post(
        self, deps: Deps, action: _ChildAction, arguments: dict[str, JsonValue], *, timeout: float
    ) -> dict[str, JsonValue]:
        self._bind(deps)
        config = Config.model_validate(deps.layers[self.name]["config"])
        services = deps.services
        if not services.inner_api_url or not services.inner_api_key or services.dify_api_http_client.is_closed:
            raise ChildMailboxError("agent_call_child_configuration_unavailable")
        try:
            async with asyncio.timeout(timeout):
                response = await services.dify_api_http_client.post(
                    services.inner_api_url.rstrip("/") + "/inner/api/agent-call/child-runtime",
                    headers={"X-Inner-Api-Key": services.inner_api_key},
                    json={
                        **arguments,
                        "call_id": config.call_id,
                        "dispatch_token": config.dispatch_token,
                        "run_id": deps.run_id,
                        "action": action,
                    },
                    timeout=timeout,
                )
        except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError):
            raise ChildMailboxError("agent_call_child_transport_unavailable") from None
        if response.status_code >= 400:
            raise ChildMailboxError("agent_call_child_denied")
        try:
            payload = response.json()
        except ValueError:
            raise ChildMailboxError("agent_call_child_protocol_error") from None
        if not isinstance(payload, dict):
            raise ChildMailboxError("agent_call_child_protocol_error")
        return cast(dict[str, JsonValue], payload)

    async def _assigned(
        self, deps: Deps, action: _ChildAction, arguments: dict[str, JsonValue], *, budget: float
    ) -> dict[str, JsonValue]:
        """Retry pending bindings and one lost expiry or seal receipt. Never re-post a question."""
        deadline = asyncio.get_running_loop().time() + budget
        retry_decision = action in ("expire_input", "try_finalize")
        while not self._closed:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise ChildMailboxError("agent_call_child_run_unconfirmed")
            try:
                payload = await self._post(
                    deps, action, arguments, timeout=remaining / 2 if retry_decision else remaining
                )
            except ChildMailboxError as exc:
                if not retry_decision or str(exc) != "agent_call_child_transport_unavailable":
                    raise
                # A replay under the same dispatch observes the decision or the winning mail.
                retry_decision = False
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise
                payload = await self._post(deps, action, arguments, timeout=remaining)
            if payload.get("kind") == "closed":
                self._closed = True
                raise RunScopeClosed("Agent Call child is closed")
            if payload.get("kind") != "pending":
                self._assignment_verified = True
                return payload
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining > 0:
                await asyncio.sleep(min(_POLL_SECONDS, remaining))
        raise RunScopeClosed("Agent Call child is closed")

    async def _drain(
        self, deps: Deps, *, budget: float = _MAIL_SECONDS, first_page: dict[str, JsonValue] | None = None
    ) -> tuple[list[_Message], int]:
        """Validate increasing pages before committing a cursor; malformed pages cannot skip unseen mail."""
        cursor = self._bind(deps).after_sequence
        messages: list[_Message] = []
        deadline = asyncio.get_running_loop().time() + budget
        has_more = True
        pages = 0
        while has_more and pages < _MAX_PAGES:
            if first_page is None:
                payload = await self._assigned(
                    deps,
                    "read",
                    {"after_sequence": cursor},
                    budget=max(0.001, deadline - asyncio.get_running_loop().time()),
                )
            else:
                payload, first_page = first_page, None
            try:
                page = _Ready.model_validate(payload)
            except ValidationError:
                raise ChildMailboxError("agent_call_child_protocol_error") from None
            expected = cursor
            for message in page.messages:
                if message.sequence <= expected:
                    raise ChildMailboxError("agent_call_child_protocol_error")
                expected = message.sequence
                messages.append(message)
            if page.next_sequence != expected or (page.has_more and not page.messages):
                raise ChildMailboxError("agent_call_child_protocol_error")
            cursor, has_more = page.next_sequence, page.has_more
            pages += 1
        return messages, cursor

    @override
    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self.candidate.reset()
        budget = _MAIL_SECONDS if self._assignment_verified else _BINDING_SECONDS
        messages, cursor = await self._drain(ctx.deps, budget=budget)
        if messages:
            items = [message.model_dump(mode="json") for message in messages]
            ctx.enqueue(UserPromptPart(content=_PREFIX + json.dumps(items, ensure_ascii=False)))
            if any(message.materials for message in messages):
                ctx.enqueue(
                    UserPromptPart(
                        content="Open a supplement file with dify-agent file download TRANSFER_METHOD REFERENCE "
                        "using its transfer_method and reference from materials."
                    )
                )
        self._advance(ctx.deps, cursor)
        return request_context

    async def deliver_file(self, ctx: RunContext[Deps], **kwargs: object) -> dict[str, JsonValue]:
        """Offer a stored file only after the API confirms this run produced it."""
        try:
            artifact = _ArtifactSelection.model_validate(kwargs)
        except ValidationError:
            return {"kind": "unavailable", "reason": "agent_call_artifact_selection_invalid"}
        try:
            reference = artifact.reference
            if artifact.path is not None:
                shell_session = ctx.deps.resources.shells.get("shell")
                if shell_session is None:
                    return {"kind": "unavailable", "reason": "agent_call_artifact_workspace_unavailable"}
                mapping = await upload_call_artifact(
                    shell_session,
                    artifact.path,
                    max_size=ctx.deps.services.agent_file_upload_max_bytes,
                )
                reference = mapping.reference
            if reference is None:
                raise ChildMailboxError("agent_call_artifact_reference_unavailable")
            publication = artifact.model_dump(mode="json", exclude={"path"}, exclude_none=True)
            publication["reference"] = reference
            response = await self._assigned(ctx.deps, "publish_artifact", publication, budget=_MAIL_SECONDS)
            reason = response.get("reason")
            if response.get("kind") == "error" and reason in ("file_position_conflict", "file_variable_type_conflict"):
                return {"kind": "unavailable", "reason": reason}
            if response.get("kind") != "published":
                raise ChildMailboxError("agent_call_artifact_receipt_unavailable")
            file = CallArtifact.model_validate(response.get("file"))
            return {"kind": "published", "file": file.model_dump(mode="json", exclude_none=True)}
        except ChildMailboxError as exc:
            return {"kind": "unavailable", "reason": str(exc)}
        except (ValueError, RuntimeError, httpx.HTTPError):
            return {"kind": "unavailable", "reason": "agent_call_artifact_upload_unavailable"}

    async def _finish_with_gap(
        self,
        ctx: RunContext[Deps],
        question: _Question,
        reason: AgentCallInputGapReason,
        *,
        as_array: bool,
    ) -> dict[str, JsonValue]:
        """Finish through the native output pipeline. The tool return also preserves the gap in session history."""
        self._closed = True
        output: dict[str, JsonValue] = {
            "completed_work": question.completed_work.strip() or "No completed work was reported.",
            "missing_input": question.question.strip(),
            "artifacts": question.artifacts,
            "reason": reason,
        }
        # Both native child kinds use a text model output. The worker checks the Parent's declared format.
        response = json.dumps([output] if as_array else output, ensure_ascii=False, allow_nan=False)
        await ctx.submit_output("final_result", {"response": response})
        self._submitted_gap = (ctx.tool_call_id, reason)
        return {"kind": "incomplete", "output": output}

    @override
    async def after_node_run(
        self, ctx: RunContext[Deps], *, node: AgentNode[Deps], result: NodeResult[Deps]
    ) -> NodeResult[Deps]:
        """Withhold stale output when accepted supplements race the final request.

        The question tool arbitrates its own answer. A nested Parent jointly
        seals both directions through its delegation capability. A leaf seals
        its own input here, failing closed if the decision cannot be verified.
        """
        if not isinstance(result, End):
            if self.candidate.events and Agent.is_model_request_node(result):
                self.candidate.discard(ctx.messages, None)
            return result

        gap = self._submitted_gap
        if gap is not None and result.data.tool_name == "request_parent_input" and result.data.tool_call_id == gap[0]:
            self.input_gap_reason = gap[1]
            return result
        if "agent_call" in ctx.deps.layers:
            return result

        sealed = False
        try:
            if ctx.pending_messages:
                return result
            decision = await self._assigned(
                ctx.deps, "try_finalize", {"after_sequence": self._bind(ctx.deps).after_sequence}, budget=_MAIL_SECONDS
            )
            match decision.get("kind"):
                case "sealed":
                    sealed = True
                case "review":
                    if self._reviews >= _MAX_INPUT_REVIEWS:
                        raise ChildMailboxError("agent_call_child_review_limit")
                    self._reviews += 1
                    ctx.enqueue(UserPromptPart(content="Review the latest Parent supplements before answering."))
                case _:
                    raise ChildMailboxError("agent_call_child_protocol_error")
            return result
        finally:
            if not sealed:
                self.candidate.discard(ctx.messages, result.data.tool_name)

    async def request_parent_input(self, ctx: RunContext[Deps], **kwargs: object) -> dict[str, JsonValue]:
        """Only a later matching supplement permits more work. The API arbitrates expiry against a racing answer."""
        try:
            question = _Question.model_validate(kwargs)
        except ValidationError:
            return {"kind": "rejected", "reason": "invalid_parent_input_arguments"}
        as_array = False
        try:
            if not ctx.tool_call_id:
                raise ChildMailboxError("agent_call_child_tool_identity_missing")
            key = sha256(f"{ctx.deps.run_id}:{ctx.tool_call_id}:request_parent_input".encode()).hexdigest()
            request: dict[str, JsonValue] = {
                "message_key": key,
                "question": question.question,
                "artifacts": question.artifacts,
            }
            if question.completed_work:
                request["completed_work"] = question.completed_work
            payload = await self._assigned(ctx.deps, "request_input", request, budget=_MAIL_SECONDS)
            sequence = payload.get("sequence")
            if payload.get("kind") != "accepted" or type(sequence) is not int or sequence <= 0:
                raise ChildMailboxError("agent_call_child_protocol_error")
            as_array = payload.get("output_format") == "json_array"
            deadline = asyncio.get_running_loop().time() + question.timeout_seconds
            messages: list[_Message] = []
            expiry_page = None
            while not self._closed:
                received, cursor = await self._drain(ctx.deps, first_page=expiry_page)
                messages.extend(received)
                self._advance(ctx.deps, cursor)
                answers = [
                    message
                    for message in received
                    if message.sequence > sequence and message.question_sequence == sequence
                ]
                if any(message.unavailable for message in answers):
                    return await self._finish_with_gap(ctx, question, "parent_input_unavailable", as_array=as_array)
                if answers:
                    return {
                        "kind": "ready",
                        "messages": [item.model_dump(mode="json") for item in messages],
                        "next_sequence": cursor,
                    }
                if expiry_page is not None:
                    raise ChildMailboxError("agent_call_child_protocol_error")
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    expiry_page = await self._assigned(
                        ctx.deps,
                        "expire_input",
                        {"question_sequence": sequence, "after_sequence": cursor},
                        budget=_MAIL_SECONDS,
                    )
                    if expiry_page.get("kind") == "expired":
                        return await self._finish_with_gap(ctx, question, "parent_input_timeout", as_array=as_array)
                else:
                    await asyncio.sleep(min(_POLL_SECONDS, remaining))
            raise RunScopeClosed("Agent Call child is closed")
        except ChildMailboxError:
            return await self._finish_with_gap(ctx, question, "parent_input_unconfirmed", as_array=as_array)
