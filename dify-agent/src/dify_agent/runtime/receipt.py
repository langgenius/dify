"""Feed the model a per-turn status receipt (小票) on every model request.

The receipt is STATUS ONLY, never advice (仅报状态、不给建议): it reports the
turn number, context occupancy, cumulative cost, and elapsed wall-clock time so
a weak model can see how much of its budget it has already spent.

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

``累计成本`` is read from the model's ``accumulated_usage``, the same
``LLMUsage`` the runner serializes into the terminal ``AgentRunUsage``
(``runner._serialize_agent_usage``), so the two agree exactly: the receipt's
cumulative cost is a prefix of the run's final ``total_price`` and its prompt
tokens are a prefix of ``AgentRunUsage.prompt_tokens``.

``ctx.usage`` is NOT used for cost. The daemon adapter maps gateway usage into a
``RequestUsage`` carrying token counts only (``_map_usage``), so
``ctx.usage.cost`` stays ``None`` for every Dify run and would report an unknown
cost even when the gateway reported a real price. Token counters from
``ctx.usage`` remain a valid cross-check because both sides derive from the same
per-request usage the adapter records.

``轮次`` is ``ctx.usage.requests + 1``: the 1-based index of the request about to
be sent. Deriving it from the run's own counter rather than a private tally makes
it immune to ``RetryModelRequest`` attempts (a retried turn keeps its number,
correctly) and reconciles exactly with ``RunUsage.requests``, whose final value
is the number of committed responses.

The receipt is measured *before* its request goes out, so it always reports the
state leading up to this turn and never includes the response it is attached to.
``累计成本`` therefore lags the terminal ``AgentRunUsage`` by exactly one turn:
the last receipt omits the final response's cost, and each earlier receipt
matches the run's cumulative total as of that turn.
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
from pydantic_ai_harness.compaction import estimate_context_tokens, resolve_context_window
from typing_extensions import override

from dify_agent.runtime.context import Deps

if TYPE_CHECKING:
    from pydantic_ai.models import ModelRequestContext


@runtime_checkable
class _HasAccumulatedUsage(Protocol):
    """A model exposing the complete gateway usage it accumulated for one run."""

    @property
    def accumulated_usage(self) -> LLMUsage | None: ...


@dataclass
class ReceiptCapability(AbstractCapability[Deps]):
    """Report one status line to the model before every model request.

    Register this after the compaction and context-usage capabilities so the
    occupancy reading reflects the history the model actually receives.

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
        """
        model = request_context.model
        receipt = render_receipt(
            turn=ctx.usage.requests + 1,
            used_tokens=estimate_context_tokens(
                list(request_context.messages),
                self.tokenizer,
                model_request_parameters=request_context.model_request_parameters,
            ),
            window_tokens=self._resolve_window(request_context),
            cost=_reported_cost(model),
            prompt_tokens=_reported_prompt_tokens(model, ctx.usage.input_tokens),
            elapsed_seconds=None if self._started_at is None else time.monotonic() - self._started_at,
        )
        parameters = request_context.model_request_parameters
        parts = [
            *(parameters.instruction_parts or []),
            InstructionPart(content=receipt, dynamic=True, on_change="rewrite"),
        ]
        return replace(request_context, model_request_parameters=replace(parameters, instruction_parts=parts))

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
    cost: str | None,
    prompt_tokens: int,
    elapsed_seconds: float | None,
) -> str:
    """Render the single status line for one turn.

    Status only: every field is an observed figure. No field advises, warns, or
    tells the model what to do next.
    """
    fields = [f"turn={turn}", _occupancy(used_tokens, window_tokens)]
    fields.append(f"cost={cost}" if cost is not None else f"tokens_in={prompt_tokens}")
    if elapsed_seconds is not None:
        fields.append(f"elapsed={elapsed_seconds:.1f}s")
    return "[receipt] " + "; ".join(fields)


def _occupancy(used_tokens: int, window_tokens: int | None) -> str:
    """Render context occupancy as used tokens and, when known, the window percentage."""
    if window_tokens is None or window_tokens <= 0:
        return f"context={used_tokens} tokens"
    percent = used_tokens * 100 // window_tokens
    return f"context={used_tokens}/{window_tokens} tokens ({percent}%)"


def _reported_cost(model: object) -> str | None:
    """Return the gateway's cumulative billed price, or ``None`` when unpriced.

    The daemon adapter reports complete gateway usage (including price) on the
    model's ``accumulated_usage``. ``RunContext.usage.cost`` is ``None`` for Dify
    runs because the adapter's ``RequestUsage`` carries token counts only, so the
    model's accumulated usage is the only reconciling source for cost.
    """
    if not isinstance(model, _HasAccumulatedUsage):
        return None
    usage = model.accumulated_usage
    if usage is None or not usage.total_price.is_finite():
        return None
    currency = f" {usage.currency}" if usage.currency else ""
    return f"{float(usage.total_price):.4f}{currency}"


def _reported_prompt_tokens(model: object, fallback: int) -> int:
    """Return gateway-reported cumulative prompt tokens, or the run usage's count."""
    if not isinstance(model, _HasAccumulatedUsage):
        return fallback
    usage = model.accumulated_usage
    return fallback if usage is None else usage.prompt_tokens


def build_receipt_capability(*, context_window_tokens: int | None) -> ReceiptCapability:
    """Build the per-turn status receipt capability for the effective model window.

    ``context_window_tokens`` is passed through exactly as Task 7's
    ``build_context_usage_capability`` passes it, so the receipt's occupancy and
    the ``ContextUsageMeasuredEvent`` it accompanies resolve their window the same
    way and reconcile with each other.
    """
    return ReceiptCapability(context_window_tokens=context_window_tokens)


__all__ = ["ReceiptCapability", "build_receipt_capability", "render_receipt"]
