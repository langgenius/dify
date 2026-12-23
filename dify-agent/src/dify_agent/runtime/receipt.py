"""Feed the model a per-turn status receipt (小票) on every model request.

The receipt is STATUS ONLY, never advice (仅报状态、不给建议): it reports the
turn number, context occupancy, cumulative token counts, and elapsed wall-clock
time so a weak model can see how much of its budget it has already spent. It
reports tokens only, never money.

Injection mechanism
-------------------

The receipt is appended to ``ModelRequestContext.model_request_parameters``'
``instruction_parts`` from the ``prepare_model_request`` hook, so the daemon
adapter's ``_get_instruction_parts`` reads it and
``_map_messages_to_prompt_messages`` renders it as a leading
``SystemPromptMessage``. ``_order_system_messages_first`` then merges it into the
single leading system message, which is what the vLLM/Qwen chat templates
require: exactly one system message, first.

Two properties make ``prepare_model_request`` the right hook rather than
``before_model_request``:

* Its ``request_context`` changes shape only the request going on the wire for
  this attempt and are *not* persisted to the agent's message history. The
  receipt therefore reflects the current turn and never stacks up across turns
  or across runs that reload a saved history. A ``before_model_request`` rewrite
  is re-rendered into every historical ``ModelRequest.instructions`` instead, so
  a reloaded history would replay stale receipts.
* It runs once per attempt with the serving model known and after compaction, so
  the occupancy reading matches the request that actually goes out.

Reconciliation with ``AgentRunUsage``
------------------------------------

The receipt reports cumulative token counts, never money. ``tokens_in`` /
``tokens_out`` are read from the model's ``accumulated_usage`` — the same
``LLMUsage`` the runner serializes into the terminal ``AgentRunUsage``
(``runner._serialize_agent_usage``) — so the two agree exactly: the receipt's
cumulative tokens are a prefix of the run's final ``prompt_tokens`` /
``completion_tokens``. Price is deliberately NOT reported: the daemon adapter
maps gateway usage into a ``RequestUsage`` carrying token counts only
(``_map_usage``), so no reliable price is available and the receipt stays
token-only.

``轮次`` is ``ctx.usage.requests + 1``: the 1-based index of the request about to
be sent. Deriving it from the run's own counter rather than a private tally makes
it immune to ``RetryModelRequest`` attempts (a retried turn keeps its number,
correctly) and reconciles exactly with ``RunUsage.requests``, whose final value
is the number of committed responses.

The receipt is measured *before* its request goes out, so it always reports the
state leading up to this turn and never includes the response it is attached to.
The cumulative token counts therefore lag the terminal ``AgentRunUsage`` by
exactly one turn: the last receipt omits the final response's tokens, and each
earlier receipt matches the run's cumulative total as of that turn.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from graphon.model_runtime.entities.llm_entities import LLMUsage
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import InstructionPart
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RunUsage
from pydantic_ai_harness.compaction import (
    DEFAULT_CONTEXT_WINDOW,
    ContextUsageMeasuredEvent,
    estimate_context_tokens,
    resolve_context_window,
)
from typing_extensions import override

from dify_agent.runtime.context import Deps

if TYPE_CHECKING:
    from pydantic_ai.models import ModelRequestContext


_RECEIPT_PREFIX = "[receipt]"
_RECEIPT_TURN_PREFIX = f"{_RECEIPT_PREFIX} turn="


def _is_receipt_instruction(part: InstructionPart) -> bool:
    """Return whether an instruction part is a previously injected receipt line."""
    return part.content.startswith(_RECEIPT_TURN_PREFIX)


@runtime_checkable
class _HasAccumulatedUsage(Protocol):
    """A model exposing the complete gateway usage it accumulated for one run."""

    @property
    def accumulated_usage(self) -> LLMUsage | None: ...


@dataclass
class ReceiptCapability(AbstractCapability[Deps]):
    """Report one status line to the model before every model request.

    Register this after the compaction capability so the occupancy reading
    reflects the history the model actually receives. It also emits the per-turn
    ``ContextUsageMeasuredEvent`` from the same estimate, so a minimal run does a
    single history tokenization per request instead of also running
    ``ReportContextUsage``.

    The receipt is request-scoped: it is rendered into the outgoing request only
    and never enters the persisted message history, so each turn sees exactly one
    receipt and a reloaded history never replays a stale one.
    """

    context_window_tokens: int | None = None
    """Effective model window in tokens, or ``None`` to resolve it from the model.

    Mirrors ``ReportContextUsage``'s window resolution so the receipt's occupancy
    reconciles with Task 7's ``ContextUsageMeasuredEvent``.
    """

    tokenizer: Callable[[str], int] | None = field(default=None, repr=False)
    """Optional tokenizer for the harness estimator, matching the compaction strategy's."""

    _started_at: float | None = field(default=None, init=False, repr=False)

    @override
    async def before_run(self, ctx: RunContext[Deps]) -> None:
        """Start the elapsed clock once per run, before any model request."""
        self._started_at = time.monotonic()

    @override
    async def prepare_model_request(
        self,
        ctx: RunContext[Deps],
        request_context: ModelRequestContext,
    ) -> ModelRequestContext:
        """Append this turn's receipt to the request's instruction parts.

        ``prepare_model_request`` changes are not persisted, so the line stays
        request-scoped and never accumulates in the agent's message history.
        Occupancy is estimated once here (post-compaction, per attempt) and
        reused for the emitted ``ContextUsageMeasuredEvent``.

        A context-overflow retry re-runs this hook from the already-prepared
        request, so a receipt may already be present. Any earlier receipt is
        dropped before appending this turn's line, and the usage event is only
        emitted when no receipt was there, keeping one line and one event per
        prepared request.
        """
        model = request_context.model
        parameters = request_context.model_request_parameters
        existing_parts = parameters.instruction_parts or []
        non_receipt_parts = [part for part in existing_parts if not _is_receipt_instruction(part)]
        already_prepared = len(non_receipt_parts) != len(existing_parts)
        used_tokens = estimate_context_tokens(
            list(request_context.messages),
            self.tokenizer,
            model_request_parameters=parameters,
        )
        window_tokens = self._resolve_window(request_context)
        if not already_prepared:
            # On a retry the first preparation already emitted this request's
            # event; skip re-emitting so consumers see one event per request.
            await self._emit_context_usage(ctx, used_tokens=used_tokens, window_tokens=window_tokens)
        prompt_tokens, completion_tokens = _reported_tokens(model, ctx.usage)
        receipt = render_receipt(
            turn=ctx.usage.requests + 1,
            used_tokens=used_tokens,
            window_tokens=window_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            elapsed_seconds=None if self._started_at is None else time.monotonic() - self._started_at,
        )
        parts = [
            *non_receipt_parts,
            InstructionPart(content=receipt, dynamic=True, on_change="rewrite"),
        ]
        return replace(request_context, model_request_parameters=replace(parameters, instruction_parts=parts))

    async def _emit_context_usage(self, ctx: RunContext[Deps], *, used_tokens: int, window_tokens: int | None) -> None:
        """Emit the per-turn context-usage event from the receipt's single estimate.

        Mirrors ``ReportContextUsage``: an unknown window falls back to the
        harness default and is marked ``resolved=False``. ``fraction`` can exceed
        1.0 when the request overflows before truncation, matching the harness.
        Capability events are filtered out of the serialized run-event stream, so
        this is purely an in-process signal for ``on_event`` subscribers.
        """
        resolved = window_tokens is not None and window_tokens > 0
        event_window = window_tokens if resolved else DEFAULT_CONTEXT_WINDOW
        await ctx.emit(
            ContextUsageMeasuredEvent(
                used_tokens=used_tokens,
                window_tokens=event_window,
                resolved=resolved,
                fraction=used_tokens / event_window,
            )
        )

    def _resolve_window(self, request_context: ModelRequestContext) -> int | None:
        """Return the configured window, falling back to the model's real one."""
        if self.context_window_tokens is not None:
            return self.context_window_tokens
        return resolve_context_window(request_context.model)


def render_receipt(
    *,
    turn: int,
    used_tokens: int,
    window_tokens: int | None,
    prompt_tokens: int,
    completion_tokens: int,
    elapsed_seconds: float | None,
) -> str:
    """Render the single status line for one turn.

    Status only: every field is an observed token/time figure. No field reports
    money, advises, warns, or tells the model what to do next.
    """
    fields = [
        _occupancy(used_tokens, window_tokens),
        f"tokens_in={prompt_tokens}",
        f"tokens_out={completion_tokens}",
    ]
    if elapsed_seconds is not None:
        fields.append(f"elapsed={elapsed_seconds:.1f}s")
    return f"{_RECEIPT_TURN_PREFIX}{turn}; " + "; ".join(fields)


def _occupancy(used_tokens: int, window_tokens: int | None) -> str:
    """Render context occupancy as used tokens and, when known, the window percentage."""
    if window_tokens is None or window_tokens <= 0:
        return f"context={used_tokens} tokens"
    percent = used_tokens * 100 // window_tokens
    return f"context={used_tokens}/{window_tokens} tokens ({percent}%)"


def _reported_tokens(model: object, run_usage: RunUsage) -> tuple[int, int]:
    """Return cumulative (prompt, completion) tokens for the receipt.

    Prefers the model's accumulated gateway usage — the same ``LLMUsage`` the
    runner serializes into ``AgentRunUsage`` — so the receipt reconciles with the
    terminal usage report; falls back to the run usage's own counters, which
    derive from the same per-request usage the adapter records.
    """
    if isinstance(model, _HasAccumulatedUsage):
        usage = model.accumulated_usage
        if usage is not None:
            return usage.prompt_tokens, usage.completion_tokens
    return run_usage.input_tokens, run_usage.output_tokens


def build_receipt_capability(*, context_window_tokens: int | None) -> ReceiptCapability:
    """Build the per-turn status receipt capability for the effective model window.

    ``context_window_tokens`` resolves the same way ``ReportContextUsage``
    resolves it, so the receipt's occupancy and the ``ContextUsageMeasuredEvent``
    it emits agree with Task 7's window semantics.
    """
    return ReceiptCapability(context_window_tokens=context_window_tokens)


__all__ = ["ReceiptCapability", "build_receipt_capability", "render_receipt"]
