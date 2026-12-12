"""Replay persisted tool-call rounds into the Chatflow Agent node's conversation memory.

The Agent node never writes ``MessageAgentThought`` rows, so the legacy Agent app's
``organize_agent_history`` replay cannot be reused. The plugin strategy does stream every
tool round back as LOG events, and ``AgentMessageTransformer`` persists them in the node
execution's ``outputs["json"]``. This module reads those persisted records and rebuilds the
``AssistantPromptMessage(tool_calls=...)`` / ``ToolPromptMessage`` pairs, so cross-turn
memory keeps a "call the tool first" demonstration instead of teaching the model that
answering from its own knowledge is the established pattern.

Invariants owned here:

- Pairing: an ``AssistantPromptMessage`` carrying ``tool_calls`` is immediately followed by
  exactly one ``ToolPromptMessage`` per call in that round, matched by ``tool_call_id``. A
  round with any unpairable call is dropped whole, because OpenAI-compatible backends
  reject assistant tool calls whose results never arrive.
- Stability: ``tool_call_id`` is the provider id when the record carries one, otherwise the
  persisted log entry id. Both survive re-reads, so a turn replays identically on every
  request and stays prompt-cache friendly.
- Read-only: nothing here invokes a model or a tool; only persisted rows are read.
- Degradation: unusable records replay as plain user/assistant text. A turn with missing or
  malformed records must never fail the invocation.
"""

from __future__ import annotations

import json
import logging
import operator
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from core.db.session_factory import get_session_maker
from core.memory.token_buffer_memory import load_thread_history_messages
from core.model_manager import ModelInstance
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.entities import (
    AssistantPromptMessage,
    PromptMessage,
    ToolPromptMessage,
    UserPromptMessage,
)
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionStatus

logger = logging.getLogger(__name__)

_CALL_LABEL_PREFIX = "CALL "
_TRUNCATION_SUFFIX = "\n...(truncated)"
_DEFAULT_MAX_TOKEN_LIMIT = 2000


@dataclass(frozen=True)
class ToolCallRecord:
    """One persisted tool invocation, ready to replay into history.

    ``arguments`` is JSON text because providers require ``function.arguments`` to be a
    string, and ``response`` is the (already truncated) tool result text.
    """

    tool_call_id: str
    tool_name: str
    arguments: str
    response: str


@dataclass(frozen=True)
class ReplayTurn:
    """One conversation turn and the tool-call rounds it executed, in invocation order."""

    query: str
    answer: str
    rounds: tuple[tuple[ToolCallRecord, ...], ...]


def parse_tool_call_rounds(outputs: str | Mapping[str, Any] | None) -> tuple[tuple[ToolCallRecord, ...], ...]:
    """Extract replayable tool-call rounds from one node execution's persisted outputs.

    Preconditions: ``outputs`` is the raw ``WorkflowNodeExecutionModel.outputs`` value,
    either JSON text, an already decoded mapping, or None.

    Postconditions: returns one inner tuple per tool round, in invocation order, where each
    inner tuple holds the calls that share one assistant message. Absent, malformed, or
    unpairable records yield an empty or shortened tuple and never raise. The batched
    ``data.output.tool_responses`` shape wins when present because it aggregates the per-call
    log entries of the same round; otherwise per-call ``CALL <tool>`` log entries are read.
    """
    document = _decode_outputs(outputs)
    if document is None:
        return ()
    entries = document.get("json")
    if not isinstance(entries, list):
        return ()

    batched_rounds = _batched_rounds(entries)
    if batched_rounds:
        return batched_rounds
    return _log_entry_rounds(entries)


def build_turn_prompt_messages(turn: ReplayTurn, *, tool_result_max_chars: int) -> list[PromptMessage]:
    """Build one turn's replayed prompt messages.

    Preconditions: ``tool_result_max_chars`` is the per-tool-result truncation budget.

    Postconditions: returns ``UserPromptMessage(query)``, then for every round an
    ``AssistantPromptMessage(content="", tool_calls=...)`` immediately followed by one
    ``ToolPromptMessage`` per call of that round, then the assistant answer when present.
    A non-positive budget omits the tool rounds entirely. Truncation touches only
    tool-message content, never the call arguments.
    """
    messages: list[PromptMessage] = [UserPromptMessage(content=turn.query)]
    replayed_rounds = turn.rounds if tool_result_max_chars > 0 else ()
    for round_calls in replayed_rounds:
        messages.append(
            AssistantPromptMessage(
                content="",
                tool_calls=[
                    AssistantPromptMessage.ToolCall(
                        id=call.tool_call_id,
                        type="function",
                        function=AssistantPromptMessage.ToolCall.ToolCallFunction(
                            name=call.tool_name,
                            arguments=call.arguments,
                        ),
                    )
                    for call in round_calls
                ],
            )
        )
        messages.extend(
            ToolPromptMessage(
                content=_truncate(call.response, tool_result_max_chars),
                name=call.tool_name,
                tool_call_id=call.tool_call_id,
            )
            for call in round_calls
        )
    if turn.answer:
        messages.append(AssistantPromptMessage(content=turn.answer))
    return messages


def trim_history_to_token_limit(
    groups: Sequence[list[PromptMessage]],
    *,
    count_tokens: Callable[[list[PromptMessage]], int],
    max_token_limit: int,
) -> list[PromptMessage]:
    """Trim replayed history to the token budget by dropping whole turns from the head.

    Preconditions: ``groups`` holds one prompt-message list per conversation turn in
    chronological order, and ``count_tokens`` reports the model's token count for a list.

    Postconditions: returns the flattened messages of the surviving suffix without ever
    splitting a turn group, so call/result pairing survives trimming. The newest group is
    always kept, mirroring ``PreparedHistory.get_prompt_messages``, even when that single
    turn alone exceeds ``max_token_limit``.
    """
    remaining = [list(group) for group in groups]
    messages = [message for group in remaining for message in group]
    while len(remaining) > 1 and count_tokens(messages) > max_token_limit:
        remaining.pop(0)
        messages = [message for group in remaining for message in group]
    return messages


def load_replay_turns(
    session: Session,
    *,
    conversation_id: str,
    message_limit: int | None,
    node_id: str,
) -> list[ReplayTurn]:
    """Load the conversation thread and attach each turn's persisted tool-call rounds.

    Preconditions: ``session`` is an open read session and ``node_id`` is the id of the
    Agent node whose executions are being replayed.

    Postconditions: returns one ``ReplayTurn`` per thread message, oldest first, covering
    exactly the turns ``load_thread_history_messages`` selects so replay and text-only
    history share one window. A turn whose records are missing or unusable carries empty
    ``rounds``. When this node executed several times inside one run, its latest succeeded
    execution supplies the rounds.
    """
    messages = load_thread_history_messages(
        session=session,
        conversation_id=conversation_id,
        message_limit=message_limit,
    )
    workflow_run_ids = {message.workflow_run_id for message in messages if message.workflow_run_id}
    outputs_by_run = _load_node_outputs_by_run(
        session,
        workflow_run_ids=workflow_run_ids,
        node_id=node_id,
    )
    return [
        ReplayTurn(
            query=message.query or "",
            answer=message.answer or "",
            rounds=parse_tool_call_rounds(outputs_by_run.get(message.workflow_run_id or "")),
        )
        for message in messages
    ]


def build_replayed_history_prompt_messages(
    *,
    conversation_id: str,
    model_instance: ModelInstance,
    message_limit: int | None,
    node_id: str,
    tool_result_max_chars: int,
    max_token_limit: int = _DEFAULT_MAX_TOKEN_LIMIT,
) -> list[PromptMessage]:
    """Rebuild this Agent node's history with replayed tool-call rounds.

    Preconditions: ``conversation_id`` identifies the conversation being served,
    ``model_instance`` can count tokens for prompt messages, and ``tool_result_max_chars``
    is the replay truncation budget.

    Postconditions: returns the replayed history trimmed to ``max_token_limit``, or an empty
    list when no turn replays so callers fall back to text-only history. Any persistence
    failure also yields an empty list rather than raising, so a broken or partially
    migrated records layer can never fail an invocation. Reads only persisted state.
    """
    try:
        session_maker = get_session_maker()
        with session_maker() as session:
            turns = load_replay_turns(
                session,
                conversation_id=conversation_id,
                message_limit=message_limit,
                node_id=node_id,
            )
    except Exception:
        logger.warning("agent tool-call replay history load failed; falling back to text-only history", exc_info=True)
        return []

    groups = [build_turn_prompt_messages(turn, tool_result_max_chars=tool_result_max_chars) for turn in turns]
    return trim_history_to_token_limit(
        groups,
        count_tokens=model_instance.get_llm_num_tokens,
        max_token_limit=max_token_limit,
    )


def _load_node_outputs_by_run(
    session: Session,
    *,
    workflow_run_ids: set[str],
    node_id: str,
) -> dict[str, str | None]:
    """Read this Agent node's succeeded execution outputs, at most one entry per run.

    Preconditions: ``workflow_run_ids`` are the run ids found in the conversation thread.

    Postconditions: maps each run that has a succeeded execution of ``node_id`` to that
    execution's ``outputs``; other runs are absent. Executions are read in ascending
    ``created_at`` then ``index`` order and later writes win, so a node that ran several
    times in one run deterministically reports its latest execution.
    """
    if not workflow_run_ids:
        return {}

    executions = session.scalars(
        select(WorkflowNodeExecutionModel)
        .options(
            load_only(
                WorkflowNodeExecutionModel.workflow_run_id,
                WorkflowNodeExecutionModel.outputs,
            )
        )
        .where(
            WorkflowNodeExecutionModel.workflow_run_id.in_(workflow_run_ids),
            WorkflowNodeExecutionModel.node_id == node_id,
            WorkflowNodeExecutionModel.node_type == BuiltinNodeTypes.AGENT,
            WorkflowNodeExecutionModel.status == WorkflowNodeExecutionStatus.SUCCEEDED,
        )
        .order_by(
            WorkflowNodeExecutionModel.created_at.asc(),
            WorkflowNodeExecutionModel.index.asc(),
        )
    ).all()

    outputs_by_run: dict[str, str | None] = {}
    for execution in executions:
        run_id = execution.workflow_run_id
        if run_id is not None:
            outputs_by_run[run_id] = execution.outputs
    return outputs_by_run


def _decode_outputs(outputs: str | Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Return persisted outputs as a mapping, or None when they cannot be read."""
    if outputs is None:
        return None
    if isinstance(outputs, Mapping):
        return outputs
    try:
        decoded = json.loads(outputs)
    except (TypeError, ValueError):
        logger.warning("agent node outputs is not valid JSON; tool-call replay is skipped for this record")
        return None
    if not isinstance(decoded, Mapping):
        logger.warning("agent node outputs is not a JSON object; tool-call replay is skipped for this record")
        return None
    return decoded


def _batched_rounds(entries: Sequence[Any]) -> tuple[tuple[ToolCallRecord, ...], ...]:
    """Read rounds from the batched ``data.output.tool_responses`` shape.

    Postconditions: returns one tuple per entry that carried a fully pairable batch.
    """
    rounds: list[tuple[ToolCallRecord, ...]] = []
    for entry in entries:
        calls = _batched_round_calls(entry)
        if calls:
            rounds.append(calls)
    return tuple(rounds)


def _batched_round_calls(entry: Any) -> tuple[ToolCallRecord, ...]:
    """Read one batched round, dropping it when any call in the batch cannot be paired."""
    if not isinstance(entry, Mapping):
        return ()
    data = _mapping_or_empty(entry.get("data"))
    output = _mapping_or_empty(data.get("output"))
    responses = output.get("tool_responses")
    if not isinstance(responses, list):
        return ()

    records: list[ToolCallRecord] = []
    complete = True
    for response in responses:
        record = _batched_response_record(response)
        if record is None:
            complete = False
        else:
            records.append(record)
    return tuple(records) if complete and records else ()


def _batched_response_record(response: Any) -> ToolCallRecord | None:
    """Build one record from a batched tool response, or None when it cannot be paired."""
    if not isinstance(response, Mapping):
        return None
    tool_call_id = _non_empty_text(response.get("tool_call_id"))
    tool_name = _non_empty_text(response.get("tool_call_name")) or _non_empty_text(response.get("tool_name"))
    if tool_call_id is None or tool_name is None:
        return None

    arguments = response.get("tool_call_input")
    if arguments is None:
        arguments = response.get("tool_call_args")
    return ToolCallRecord(
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        arguments=_arguments_text(arguments),
        response=_response_text(response.get("tool_response")),
    )


def _log_entry_rounds(entries: Sequence[Any]) -> tuple[tuple[ToolCallRecord, ...], ...]:
    """Read rounds from per-call ``CALL <tool>`` log entries, grouped by their round parent.

    Postconditions: consecutive entries sharing one ``parent_id`` form one round, and a
    round is kept only when every call in it is pairable.
    """
    slots = [slot for slot in (_log_entry_slot(entry) for entry in entries) if slot is not None]
    rounds: list[tuple[ToolCallRecord, ...]] = []
    for _parent_id, group in groupby(slots, key=operator.itemgetter(0)):
        records: list[ToolCallRecord] = []
        complete = True
        for _key, record in group:
            if record is None:
                complete = False
            else:
                records.append(record)
        if complete and records:
            rounds.append(tuple(records))
    return tuple(rounds)


def _log_entry_slot(entry: Any) -> tuple[str | None, ToolCallRecord | None] | None:
    """Classify one persisted log entry as a tool call of its round, or as unrelated.

    Postconditions: returns None for entries that are not tool calls, otherwise the round's
    ``parent_id`` paired with the call record, or with None when the call cannot be paired.
    Thought and error summaries are excluded: they announce a tool name without carrying a
    call identity, and replaying them would create assistant calls with no result.
    """
    if not isinstance(entry, Mapping):
        return None
    data = _mapping_or_empty(entry.get("data"))
    nested_output = data.get("output")
    nested = _mapping_or_empty(nested_output)
    label_name = _tool_name_from_label(entry.get("label"))
    provider_call_id = _non_empty_text(data.get("tool_call_id")) or _non_empty_text(nested.get("tool_call_id"))
    entry_id = _non_empty_text(entry.get("id"))

    if label_name is None and provider_call_id is None:
        return None

    tool_name = (
        _non_empty_text(data.get("tool_call_name"))
        or _non_empty_text(data.get("tool_name"))
        or _non_empty_text(nested.get("tool_call_name"))
        or _non_empty_text(nested.get("tool_name"))
        or label_name
    )
    response = _log_entry_response(data=data, nested=nested, nested_output=nested_output)
    arguments = _log_entry_arguments(data=data, nested=nested)
    tool_call_id = provider_call_id or entry_id
    parent_id = _non_empty_text(entry.get("parent_id"))
    if tool_name is None or tool_call_id is None:
        return (parent_id, None)
    return (
        parent_id,
        ToolCallRecord(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            arguments=_arguments_text(arguments),
            response=_response_text(response),
        ),
    )


def _log_entry_response(*, data: Mapping[str, Any], nested: Mapping[str, Any], nested_output: Any) -> Any:
    """Read a call's tool result the way the trajectory normalizer reads it."""
    if nested:
        response = nested.get("tool_response")
        return nested.get("output") if response is None else response
    response = data.get("tool_response")
    return nested_output if response is None else response


def _log_entry_arguments(*, data: Mapping[str, Any], nested: Mapping[str, Any]) -> Any:
    """Read a call's arguments from whichever persisted field a log version used."""
    for candidate in (
        data.get("tool_call_args"),
        data.get("tool_call_input"),
        nested.get("tool_call_args"),
        nested.get("tool_call_input"),
        nested.get("input_parameters"),
    ):
        if candidate is not None:
            return candidate
    return None


def _tool_name_from_label(label: Any) -> str | None:
    """Return the tool name a ``CALL <tool>`` label announces, or None for other labels."""
    text = _non_empty_text(label)
    if text is None or not text.startswith(_CALL_LABEL_PREFIX):
        return None
    return _non_empty_text(text[len(_CALL_LABEL_PREFIX) :])


def _mapping_or_empty(value: Any) -> Mapping[str, Any]:
    """Narrow a persisted value to a mapping without raising on unexpected shapes."""
    return value if isinstance(value, Mapping) else {}


def _non_empty_text(value: Any) -> str | None:
    """Return ``value`` as stripped text, or None when it carries no usable text."""
    if value is None:
        return None
    rendered = value.strip() if isinstance(value, str) else str(value).strip()
    return rendered or None


def _arguments_text(value: Any) -> str:
    """Render persisted arguments as the JSON text providers expect."""
    if isinstance(value, str):
        return value
    if value is None:
        return "{}"
    return json.dumps(value, ensure_ascii=False, default=str)


def _response_text(value: Any) -> str:
    """Render a persisted tool result as text, preserving structured payloads as JSON."""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, default=str)


def _truncate(content: str, max_chars: int) -> str:
    """Cut tool-message content to ``max_chars`` characters and mark the elision."""
    if max_chars <= 0 or len(content) <= max_chars:
        return content
    return content[:max_chars] + _TRUNCATION_SUFFIX
