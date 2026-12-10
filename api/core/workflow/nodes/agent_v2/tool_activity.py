"""Project Agent v2 backend stream events into live and historical tool activity.

Pure and in-memory: never persists state and reads only allowlisted tool
fields. ``output_tool_*`` events are structured output, not tool activity.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice
from time import monotonic
from typing import Any, Literal

from dify_agent.protocol.tool_call_limits import (
    ToolCallLimitMetadata,
    ToolCallLimitSnapshot,
    runtime_tool_failed,
    unconfirmed_reservation,
    validated_call_limit,
)
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from clients.agent_backend import AgentBackendStreamInternalEvent, redact_for_agent_backend_log
from configs import dify_config
from core.tools.entities.common_entities import I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict

_TOOL_FIELD_LIMIT = 16 * 1024

# Match each whole key once. Searching from inside hyphenated keys can make
# repeated fragments such as "token-token-..." prohibitively expensive.
_ASSIGNMENT = re.compile(r"""(?<![\w-])([\w-]+)["']?[ \t]*[:=]""")
_BEARER = re.compile(r"(?i)\bbearer[ \t]+[^\s,;]+")

_NON_SECRET_TOKEN_KEYS = frozenset(
    {
        "maxtokens",
        "totaltokens",
        "prompttokens",
        "completiontokens",
        "inputtokens",
        "outputtokens",
        "cachedtokens",
        "reasoningtokens",
        "tokencount",
        "tokensused",
        "tokenlimit",
        "tokenizer",
        "contextwindowtokens",
    }
)

_UNFINISHED_TOOL_ERROR = "Tool call did not return a result."


class ActivityStatus(StrEnum):
    """Tool lifecycle states serialized with their existing public string values."""

    STARTED = "started"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NOT_EXECUTED = "not_executed"


FinishStatus = Literal["succeeded", "failed", "cancelled"]

_EARLY_TOOL_NAMES = frozenset({"shell_run", "shell_wait", "shell_input", "shell_interrupt"})


class WorkflowAgentToolActivityData(BaseModel):
    """Allowlisted tool fields carried inside the ``agent_log`` data payload."""

    model_config = ConfigDict(frozen=True)

    tool_call_id: str
    tool_name: str
    tool_input: str
    tool_output: str
    node_title: str
    # Absent for unlimited tools and records produced by older runtimes.
    call_limit: ToolCallLimitMetadata | None = Field(default=None, exclude_if=lambda value: value is None)


class WorkflowAgentToolActivityMetadata(BaseModel):
    """Activity marker plus display hints; ``elapsed_time`` appears only once a call is terminal."""

    model_config = ConfigDict(frozen=True)

    agent_node_version: Literal["2"] = "2"
    kind: Literal["tool"] = "tool"
    # Provider icon URL or emoji; absent when the prepared run has none for the tool.
    icon: str | EmojiIconDict | None = Field(default=None, exclude_if=lambda value: value is None)
    # Monotonic seconds from the first event seen for the call to its terminal status.
    elapsed_time: float | None = Field(default=None, exclude_if=lambda value: value is None)


class WorkflowAgentToolActivity(BaseModel):
    """One immutable tool-activity snapshot for the chat UI.

    ``id`` is ``<backend run_id>:<tool_call_id>`` so parallel same-named calls
    and retry attempts never collapse into one entry.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    node_id: str
    node_execution_id: str
    label: str
    status: ActivityStatus
    error: str | None = None
    data: WorkflowAgentToolActivityData
    metadata: WorkflowAgentToolActivityMetadata = Field(default_factory=WorkflowAgentToolActivityMetadata)


class _ToolStreamPart(BaseModel):
    """Allowlisted boundary view of one pydantic-ai tool stream part."""

    model_config = ConfigDict(extra="ignore")

    part_kind: str | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    args: JsonValue = None
    content: JsonValue = None
    outcome: str | None = None
    metadata: JsonValue = None


@dataclass
class _ToolCallState:
    """Mutable per-call state; snapshots are emitted as new models."""

    tool_call_id: str
    tool_name: str
    tool_input: str
    started_at: float
    tool_output: str = ""
    history_input: str | None = None
    history_output: str | None = None
    history_error: str | None = None
    status: ActivityStatus = ActivityStatus.STARTED
    error: str | None = None
    call_limit: ToolCallLimitMetadata | None = None
    elapsed_time: float | None = None

    def stop_clock(self) -> None:
        """Record terminal duration once; callers invoke it only on the terminal transition."""
        self.elapsed_time = round(monotonic() - self.started_at, 3)


def _bounded_text(value: JsonValue | None) -> str:
    """Return a bounded display string for one JSON-safe tool field.

    Strings pass through; structured values are compactly JSON-serialized.
    The result never exceeds ``_TOOL_FIELD_LIMIT`` characters.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value[:_TOOL_FIELD_LIMIT]
    try:
        serialized = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        serialized = str(value)
    return serialized[:_TOOL_FIELD_LIMIT]


def _is_secret_key(key: str) -> bool:
    """Recognize credential fields and prefixed headers across separator and case variants."""
    normalized = key.lower().replace("-", "").replace("_", "")
    if normalized in _NON_SECRET_TOKEN_KEYS:
        return False
    return normalized.endswith(("authorization", "cookie", "apikey")) or any(
        part in normalized for part in ("token", "password", "secret", "credential", "base64data")
    )


def _redact_line(line: str) -> str:
    """Keep the diagnostic prefix and withhold everything after the first sensitive assignment."""
    for match in _ASSIGNMENT.finditer(line):
        if _is_secret_key(match[1]):
            return line[: match.end()] + "[REDACTED]"
    return line


def _redact_text(text: str) -> str:
    """Redact sensitive assignments line-by-line and inline Bearer tokens."""
    return _BEARER.sub("Bearer [REDACTED]", "\n".join(_redact_line(line) for line in text.split("\n")))


def _history_value(value: JsonValue, depth: int = 0) -> JsonValue:
    """Sanitize tool text and nested JSON without changing live events.

    Non-JSON text or clipped JSON starting with ``{`` or ``[`` falls back to
    line-based credential redaction so diagnostic logs, shell expressions,
    and large JSON prefixes remain readable without leaking secrets.
    """
    if depth >= 16:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _is_secret_key(key) else _history_value(item, depth + 1) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_history_value(item, depth + 1) for item in value]
    if isinstance(value, str):
        if value.lstrip().startswith(("{", "[")):
            try:
                return _history_value(json.loads(value), depth + 1)
            except (ValueError, RecursionError):
                return _redact_text(value)
        return _redact_text(value)
    return value


def _history_text(value: JsonValue) -> str:
    """Return bounded display text with backend credentials removed from decoded fields."""
    sanitized = redact_for_agent_backend_log(_history_value(value))
    return (sanitized if isinstance(sanitized, str) else json.dumps(sanitized, ensure_ascii=False))[:_TOOL_FIELD_LIMIT]


def _oversized_history_text(value: JsonValue | None, bounded: str) -> str | None:
    """Sanitize oversized JSON payloads before field-limit clipping turns them into invalid JSON."""
    if value is None or len(bounded) < _TOOL_FIELD_LIMIT:
        return None
    if isinstance(value, (dict, list)):
        return _history_text(value)
    if isinstance(value, str) and len(value) > _TOOL_FIELD_LIMIT and value.lstrip().startswith(("{", "[")):
        return _history_text(value)
    return None


def _json_bytes(value: object) -> int:
    """Measure a JSON value in UTF-8 including escaping, without ASCII-expanding non-English text."""
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8", errors="replace"))


def _fit_text(text: str, budget: int) -> str:
    """Return the longest prefix fitting a nonnegative JSON string payload budget, excluding quotes."""
    low, high = 0, min(len(text), budget)
    while low < high:
        mid = (low + high + 1) // 2
        if _json_bytes(text[:mid]) - 2 <= budget:
            low = mid
        else:
            high = mid - 1
    return text[:low]


def _bound_history(logs: list[dict[str, Any]], limit: int) -> bool:
    """Fit sanitized calls in place, reserving summaries before errors, then input and output.

    Return whether content was omitted. Rebalance prior attempts too, so a large
    earlier result cannot crowd out a later failure. Never mutate live snapshots.
    """
    if _json_bytes(logs) <= limit:
        return False

    remaining = limit - 2  # Array brackets
    errors: list[tuple[dict[str, Any], str, str]] = []
    details: list[tuple[dict[str, Any], str, str]] = []
    index = 0
    while index < len(logs):
        log = logs[index]
        data = log["data"]
        error = log["error"]
        input_text, output_text = data["tool_input"], data["tool_output"]
        data["tool_input"] = data["tool_output"] = ""
        if error:
            log["error"] = ""
        cost = _json_bytes(log) + (2 if index else 0)
        if cost > remaining:
            del logs[index:]
        else:
            remaining -= cost
            index += 1
            if error:
                errors.append((log, "error", error))
            if input_text:
                details.append((data, "tool_input", input_text))
            if output_text:
                details.append((data, "tool_output", output_text))

    for fields in (errors, details):
        # Short fields can fit in full. Share the remaining bytes among larger fields.
        fields.sort(key=lambda field: _json_bytes(field[2]))
        for index, (target, key, text) in enumerate(fields):
            share = remaining // (len(fields) - index)
            target[key] = text if _json_bytes(text) - 2 <= share else _fit_text(text, share)
            remaining -= _json_bytes(target[key]) - 2
    return True


def _first_stream_part(candidates: list[Mapping[str, JsonValue]]) -> _ToolStreamPart | None:
    """Return the first candidate mapping that validates as a tool stream part."""
    for candidate in candidates:
        try:
            return _ToolStreamPart.model_validate(candidate)
        except ValidationError:
            pass
    return None


class WorkflowAgentToolActivityProjector:
    """Project one Agent v2 backend run's tool lifecycle into activity snapshots.

    Precondition: ``handle`` receives only ``STREAM_EVENT`` internal events
    adapted from public ``dify-agent`` run events for a single backend run.
    Postcondition: every returned snapshot is JSON-safe, carries the
    ``agent_node_version=2``/``kind=tool`` metadata marker, and preserves the
    invariant that a tool call emits at most one ``started`` preview and one
    ``running`` transition before reaching a terminal status at most once.
    Terminal snapshots also carry monotonic elapsed seconds since the call
    was first seen.
    ``finish`` closes calls still in ``started`` or ``running`` state;
    terminal calls are never regressed.
    """

    def __init__(
        self,
        *,
        node_id: str,
        node_execution_id: str,
        node_title: str,
        tool_labels: Mapping[str, I18nObjectDict] | None = None,
        tool_icons: Mapping[str, str | EmojiIconDict] | None = None,
    ) -> None:
        """Snapshot this run's prepared display names and icons without changing native identity.

        Label mappings come from admitted tool declarations, not stream content.
        The existing flat Workflow label uses the declaration's English fallback;
        technical names and IDs remain available for correlation. Copy values so
        later declaration edits cannot change already projected records. Icons
        follow the same name keys; tools without one carry no icon.
        """
        self._node_id = node_id
        self._node_execution_id = node_execution_id
        self._node_title = node_title
        self._tool_display_names = {name: label.get("en_US") or name for name, label in (tool_labels or {}).items()}
        self._tool_icons = {
            name: icon if isinstance(icon, str) else icon.copy() for name, icon in (tool_icons or {}).items()
        }
        self._calls: dict[tuple[str, str], _ToolCallState] = {}

    def handle(self, event: AgentBackendStreamInternalEvent) -> list[WorkflowAgentToolActivity]:
        """Return activity snapshots produced by one stream event.

        Unrelated kinds, malformed payloads, missing ids, and duplicate
        terminal transitions return an empty list.
        """
        if event.event_kind not in {"function_tool_call", "function_tool_result", "part_start"}:
            return []
        part = self._stream_part(event.data, result_event=event.event_kind == "function_tool_result")
        if part is None:
            return []
        if event.event_kind == "function_tool_call" and part.part_kind == "tool-call":
            return self._run_call(event.run_id, part)
        if event.event_kind == "part_start" and part.part_kind == "builtin-tool-call":
            return self._run_call(event.run_id, part)
        if event.event_kind == "part_start" and part.part_kind == "tool-call":
            return self._start_call(event.run_id, part)
        if event.event_kind == "function_tool_result":
            return self._finish_call(event.run_id, part, retry_is_failure=True)
        if event.event_kind == "part_start" and part.part_kind == "builtin-tool-return":
            return self._finish_call(event.run_id, part, retry_is_failure=False)
        return []

    def finish(
        self,
        status: FinishStatus,
        error: str | None = None,
        *,
        call_limits: Mapping[str, ToolCallLimitSnapshot] | None = None,
    ) -> list[WorkflowAgentToolActivity]:
        """Close every still-active call when the backend run terminates.

        ``cancelled`` closes calls as ``cancelled``; any other status closes
        them as ``failed`` so an unfinished tool is never shown as successful.
        Snapshots preserve start order. Authoritative terminal reservations can
        fill usage for a call without a return; they are marked ``unconfirmed``
        and never imply that its external execution succeeded or even began.
        """
        bounded_error = _bounded_text(error) or None
        activities: list[WorkflowAgentToolActivity] = []
        for (run_id, _tool_call_id), state in self._calls.items():
            if state.status in {ActivityStatus.STARTED, ActivityStatus.RUNNING}:
                if state.call_limit is None and call_limits:
                    state.call_limit = unconfirmed_reservation(state.tool_call_id, call_limits)
                if status == "cancelled":
                    state.status = ActivityStatus.CANCELLED
                    state.error = bounded_error
                else:
                    state.status = ActivityStatus.FAILED
                    state.error = bounded_error or _UNFINISHED_TOOL_ERROR
                state.stop_clock()
                activities.append(self._snapshot(run_id, state))
        return activities

    def append_action_logs(self, metadata: dict[str, Any]) -> None:
        """After finish, append each final call once in start order to node-owned metadata.

        Budgets span retries. Refit existing details when a new attempt adds calls.
        """
        if not self._calls:
            return
        logs = metadata.setdefault("action_logs", [])
        slots = max(0, dify_config.AGENT_V2_ACTION_LOG_MAX_COUNT - len(logs))
        if len(self._calls) > slots:
            metadata["action_logs_truncated"] = True
        for (run_id, _), state in islice(self._calls.items(), min(slots, len(self._calls))):
            activity = self._snapshot(run_id, state)
            data = activity.data.model_dump(mode="json")
            data["tool_input"] = (
                state.history_input if state.history_input is not None else _history_text(state.tool_input)
            )
            data["tool_output"] = (
                state.history_output if state.history_output is not None else _history_text(state.tool_output)
            )
            error_text = (
                state.history_error
                if state.history_error is not None
                else (_history_text(state.error) if state.error else None)
            )
            action = {
                "message_id": activity.id,
                "label": activity.label,
                "status": activity.status,
                "data": data,
                "error": error_text,
                "metadata": {**activity.metadata.model_dump(mode="json"), "attempt": metadata.get("attempt", 0)},
            }
            logs.append(action)
        if _bound_history(logs, dify_config.AGENT_V2_ACTION_LOG_MAX_BYTES):
            metadata["action_logs_truncated"] = True
            if not logs:
                metadata.pop("action_logs")

    @staticmethod
    def _stream_part(data: JsonValue, *, result_event: bool) -> _ToolStreamPart | None:
        """Validate allowlisted part fields from the supported payload shapes.

        Call/start events accept only ``data.part``; result events also accept
        ``data.result`` and top-level fields. A result without ``part_kind`` is
        inferred as ``tool-return``; unknown declared kinds are rejected later.
        """
        if not isinstance(data, Mapping):
            return None
        candidates: list[Mapping[str, JsonValue]] = []
        part = data.get("part")
        if isinstance(part, Mapping):
            candidates.append(part)
        if result_event:
            result = data.get("result")
            if isinstance(result, Mapping):
                candidates.append(result)
            if any(key in data for key in ("tool_call_id", "tool_name", "content")):
                candidates.append(data)
        parsed = _first_stream_part(candidates)
        if parsed is not None and result_event and not parsed.part_kind:
            parsed.part_kind = "tool-return"
        return parsed

    def _start_call(self, run_id: str, part: _ToolStreamPart) -> list[WorkflowAgentToolActivity]:
        """Emit an early ``started`` preview for known shell tool calls only.

        Part starts fire for every tool (including structured-output
        preambles) with partial arguments, so other tools first appear as
        ``running``. A repeated start for a known call is ignored so state
        never regresses.
        """
        if not part.tool_call_id or not part.tool_name:
            return []
        if part.tool_name not in _EARLY_TOOL_NAMES:
            return []
        key = (run_id, part.tool_call_id)
        if key in self._calls:
            return []
        bounded_input = _bounded_text(part.args)
        state = _ToolCallState(
            tool_call_id=part.tool_call_id,
            tool_name=part.tool_name,
            tool_input=bounded_input,
            started_at=monotonic(),
            history_input=_oversized_history_text(part.args, bounded_input),
        )
        self._calls[key] = state
        return [self._snapshot(run_id, state)]

    def _run_call(self, run_id: str, part: _ToolStreamPart) -> list[WorkflowAgentToolActivity]:
        """Mark a tool call ``running`` with its complete arguments.

        A ``started`` preview is promoted and its partial arguments replaced;
        a new call is created as ``running``. Repeats and calls already
        terminal return no snapshot.
        """
        if not part.tool_call_id or not part.tool_name:
            return []
        key = (run_id, part.tool_call_id)
        state = self._calls.get(key)
        bounded_input = _bounded_text(part.args)
        history_input = _oversized_history_text(part.args, bounded_input)
        if state is None:
            state = _ToolCallState(
                tool_call_id=part.tool_call_id,
                tool_name=part.tool_name,
                tool_input=bounded_input,
                started_at=monotonic(),
                history_input=history_input,
                status=ActivityStatus.RUNNING,
            )
            self._calls[key] = state
            return [self._snapshot(run_id, state)]
        if state.status != ActivityStatus.STARTED:
            return []
        state.tool_name = part.tool_name
        state.tool_input = bounded_input
        state.history_input = history_input
        state.status = ActivityStatus.RUNNING
        return [self._snapshot(run_id, state)]

    def _finish_call(
        self,
        run_id: str,
        part: _ToolStreamPart,
        *,
        retry_is_failure: bool,
    ) -> list[WorkflowAgentToolActivity]:
        """Complete an active call, or emit one completed snapshot when unmatched.

        Retried tool returns and legacy retry prompts report feedback as an error.
        Valid runtime quota metadata marks rejected calls ``not_executed``
        and retains their unchanged usage.
        Other returns fail on native failure outcomes or an explicit handled
        transport-failure annotation; remaining returns succeed. An unmatched
        result with a tool name yields one terminal snapshot. Duplicate terminal
        results are ignored, and malformed metadata cannot change the outcome.
        """
        if not part.tool_call_id:
            return []
        is_retry = part.part_kind == "retry-prompt" or (part.part_kind == "tool-return" and part.outcome == "retried")
        is_return = part.part_kind in {"tool-return", "builtin-tool-return"}
        if not is_retry and not is_return:
            return []
        if is_retry and not retry_is_failure:
            return []
        key = (run_id, part.tool_call_id)
        state = self._calls.get(key)
        if state is None:
            if not part.tool_name:
                return []
            state = _ToolCallState(
                tool_call_id=part.tool_call_id,
                tool_name=part.tool_name,
                tool_input="",
                started_at=monotonic(),
            )
            self._calls[key] = state
        if state.status not in {ActivityStatus.STARTED, ActivityStatus.RUNNING}:
            return []
        if state.tool_name == "" and part.tool_name:
            state.tool_name = part.tool_name
        if is_retry:
            bounded_error = _bounded_text(part.content)
            state.status = ActivityStatus.FAILED
            state.error = bounded_error or None
            state.history_error = _oversized_history_text(part.content, bounded_error) if state.error else None
        else:
            output = _bounded_text(part.content)
            history_output = _oversized_history_text(part.content, output)
            state.tool_output = output
            state.history_output = history_output
            state.call_limit = validated_call_limit(part.metadata)
            if state.call_limit is not None and state.call_limit.execution_status == "not_executed":
                state.status = ActivityStatus.NOT_EXECUTED
                state.error = (
                    f"Call limit reached ({state.call_limit.limit} per run). This request was not executed."
                    if state.call_limit.reason == "call_limit_reached"
                    else "Duplicate tool call. This request was not executed."
                )
            elif part.outcome == "failure" or runtime_tool_failed(
                part.metadata, has_quota=state.call_limit is not None
            ):
                state.status = ActivityStatus.FAILED
                state.error = output or None
                state.history_error = history_output if state.error else None
            else:
                state.status = ActivityStatus.SUCCEEDED
        state.stop_clock()
        return [self._snapshot(run_id, state)]

    def _snapshot(self, run_id: str, state: _ToolCallState) -> WorkflowAgentToolActivity:
        """Copy bounded call state into a JSON-safe log record without mutating it."""
        return WorkflowAgentToolActivity(
            id=f"{run_id}:{state.tool_call_id}",
            node_id=self._node_id,
            node_execution_id=self._node_execution_id,
            label=self._tool_display_names.get(state.tool_name, state.tool_name),
            status=state.status,
            error=state.error,
            data=WorkflowAgentToolActivityData(
                tool_call_id=state.tool_call_id,
                tool_name=state.tool_name,
                tool_input=state.tool_input,
                tool_output=state.tool_output,
                node_title=self._node_title,
                call_limit=state.call_limit,
            ),
            metadata=WorkflowAgentToolActivityMetadata(
                icon=self._tool_icons.get(state.tool_name),
                elapsed_time=state.elapsed_time,
            ),
        )
