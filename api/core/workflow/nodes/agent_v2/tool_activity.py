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

from clients.agent_backend import AgentBackendStreamInternalEvent
from configs import dify_config
from core.tools.entities.common_entities import I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict
from services.agent_calls.logs import CALL_TOOL_NAMES

_TOOL_FIELD_LIMIT = 16 * 1024

# Match each whole key once. Searching from inside hyphenated keys can make
# repeated fragments such as "token-token-..." prohibitively expensive.
_ASSIGNMENT = re.compile(r"""(?<![\w-])([\w-]+)["']?[ \t]*[:=]""")
_BEARER = re.compile(r"(?i)\bbearer[ \t]+[^\s,;]+")
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+):[^\s/@]+@")
_USER_FLAG = re.compile(r"""((?:^|\s)(?:-u|--user)(?:[ \t]*|=)['"]?[^\s:'"]+):[^\s'"]+""")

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
    # Present only when the field limit or the history budget removed content.
    tool_input_truncated: bool = Field(default=False, exclude_if=lambda value: not value)
    tool_output_truncated: bool = Field(default=False, exclude_if=lambda value: not value)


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


@dataclass(frozen=True)
class _ClippedText:
    """Field-limited text and whether the limit removed content."""

    text: str
    truncated: bool = False


@dataclass
class _ToolCallState:
    """Mutable per-call state; snapshots are emitted as new models."""

    tool_call_id: str
    tool_name: str
    tool_input: _ClippedText
    started_at: float
    tool_output: _ClippedText = _ClippedText("")
    persisted_input: _ClippedText | None = None
    persisted_output: _ClippedText | None = None
    persisted_error: _ClippedText | None = None
    status: ActivityStatus = ActivityStatus.STARTED
    error: str | None = None
    call_limit: ToolCallLimitMetadata | None = None
    elapsed_time: float | None = None

    def stop_clock(self) -> None:
        """Record terminal duration once; callers invoke it only on the terminal transition."""
        self.elapsed_time = round(monotonic() - self.started_at, 3)


def _clip(text: str) -> _ClippedText:
    """Keep at most ``_TOOL_FIELD_LIMIT`` characters and record whether any were removed."""
    return _ClippedText(text[:_TOOL_FIELD_LIMIT], len(text) > _TOOL_FIELD_LIMIT)


def _bounded_text(value: JsonValue | None) -> _ClippedText:
    """Return a bounded display string for one JSON-safe tool field.

    Strings pass through; structured values are compactly JSON-serialized.
    The text never exceeds ``_TOOL_FIELD_LIMIT`` characters.
    """
    if value is None:
        return _ClippedText("")
    if isinstance(value, str):
        return _clip(value)
    try:
        serialized = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        serialized = str(value)
    return _clip(serialized)


def _is_secret_key(key: str) -> bool:
    """Recognize credential fields and prefixed headers across separator and case variants."""
    normalized = key.lower().replace("-", "").replace("_", "")
    if normalized in _NON_SECRET_TOKEN_KEYS:
        return False
    return normalized.endswith(("authorization", "cookie", "cookies")) or any(
        part in normalized
        for part in (
            "token",
            "password",
            "passwd",
            "secret",
            "credential",
            "apikey",
            "accesskey",
            "privatekey",
            "base64data",
        )
    )


def _redact_line(line: str) -> str:
    """Keep the diagnostic prefix and withhold everything after the first sensitive assignment."""
    for match in _ASSIGNMENT.finditer(line):
        if _is_secret_key(match[1]):
            return line[: match.end()] + "[REDACTED]"
    return line


def _redact_text(text: str) -> str:
    """Redact sensitive assignments line-by-line, inline Bearer tokens, and passwords in URLs or ``-u user:pass``."""
    text = _USER_FLAG.sub(r"\1:[REDACTED]", _URL_USERINFO.sub(r"\1:[REDACTED]@", text))
    return _BEARER.sub("Bearer [REDACTED]", "\n".join(_redact_line(line) for line in text.split("\n")))


@dataclass
class _PersistenceSanitizer:
    """Sanitize one tool field for persistence and record whether nesting depth cut content."""

    depth_truncated: bool = False

    def value(self, value: JsonValue, depth: int = 0) -> JsonValue:
        """Sanitize tool text and nested JSON without changing live events.

        Non-JSON text or clipped JSON starting with ``{`` or ``[`` falls back to
        line-based credential redaction so diagnostic logs, shell expressions,
        and large JSON prefixes remain readable without leaking secrets. A
        name/value pair such as ``{"name": "X-Api-Key", "value": ...}`` hides the
        value when the name is sensitive. Content nested 16 levels deep is
        replaced and sets ``depth_truncated``. Strings holding JSON stay strings.
        """
        if depth >= 16:
            self.depth_truncated = True
            return "[truncated]"
        if isinstance(value, dict):
            secret_pair = any(
                isinstance(name := value.get(field), str) and _is_secret_key(name) for field in ("name", "key")
            )
            return {
                key: "[REDACTED]"
                if _is_secret_key(key) or (secret_pair and key == "value")
                else self.value(item, depth + 1)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.value(item, depth + 1) for item in value]
        if isinstance(value, str):
            if value.lstrip().startswith(("{", "[")):
                try:
                    parsed = json.loads(value)
                except (ValueError, RecursionError):
                    return _redact_text(value)
                sanitized = self.value(parsed, depth + 1)
                # Stay a string; keep the original text unless sanitizing changed it.
                return value if sanitized == parsed else json.dumps(sanitized, ensure_ascii=False)
            return _redact_text(value)
        return value


def _persisted_text(value: JsonValue) -> _ClippedText:
    """Return bounded display text with credentials removed from decoded fields.

    Key decisions belong to ``_is_secret_key`` alone, so allowlisted usage
    counters such as ``max_tokens`` stay readable. The result is marked
    truncated when the field limit or the nesting depth limit removed content.
    """
    sanitizer = _PersistenceSanitizer()
    sanitized = sanitizer.value(value)
    text = _clip(sanitized if isinstance(sanitized, str) else json.dumps(sanitized, ensure_ascii=False))
    return _ClippedText(text.text, text.truncated or sanitizer.depth_truncated)


def _oversized_persisted_text(value: JsonValue | None, bounded: _ClippedText) -> _ClippedText | None:
    """Sanitize oversized JSON payloads before field-limit clipping turns them into invalid JSON."""
    if value is None or not bounded.truncated:
        return None
    if isinstance(value, (dict, list)) or (isinstance(value, str) and value.lstrip().startswith(("{", "["))):
        return _persisted_text(value)
    return None


def _persisted_field(live: _ClippedText, oversized: _ClippedText | None) -> _ClippedText:
    """Return the persisted form of a tool field, keeping truncation from the live or persisted bound."""
    if oversized is not None:
        return oversized
    persisted = _persisted_text(live.text)
    return _ClippedText(persisted.text, persisted.truncated or live.truncated)


def _json_bytes(value: object) -> int:
    """Measure a JSON value as execution metadata stores it: ASCII-escaped, so each character is one byte."""
    return len(json.dumps(value))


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


def _bound_action_logs(logs: list[dict[str, Any]], limit: int) -> bool:
    """Fit sanitized calls in place, reserving summaries before errors, then input and output.

    Return whether content was omitted. Rebalance prior attempts too, so a large
    earlier result cannot crowd out a later failure. Never mutate live snapshots.
    Errors that do not fit keep a plain-text prefix. Inputs and outputs are kept
    whole or emptied, so no partial JSON is stored, and each emptied field is
    marked truncated. Sizing a call reserves its markers, except for texts no
    larger than a marker, which are always kept, so retained calls fit with them.
    """
    if _json_bytes(logs) <= limit:
        return False

    remaining = limit - 2  # Array brackets
    errors: list[tuple[dict[str, Any], str]] = []
    details: list[tuple[dict[str, Any], str, str, bool]] = []
    index = 0
    while index < len(logs):
        log = logs[index]
        data = log["data"]
        error = log["error"]
        pending: list[tuple[str, str, bool]] = []
        for key in ("tool_input", "tool_output"):
            text, marked = data[key], f"{key}_truncated" in data
            data[key] = ""
            unmarked = _json_bytes(data)
            data[f"{key}_truncated"] = True
            if _json_bytes(text) - 2 <= _json_bytes(data) - unmarked:
                # Text no larger than its marker is kept whole.
                data[key] = text
                if not marked:
                    data.pop(f"{key}_truncated")
            else:
                pending.append((key, text, marked))
        if error:
            log["error"] = ""
        cost = _json_bytes(log) + (2 if index else 0)
        if cost > remaining:
            del logs[index:]
        else:
            remaining -= cost
            index += 1
            if error:
                errors.append((log, error))
            details.extend((data, key, text, marked) for key, text, marked in pending)

    # Short fields can fit in full. Share the remaining bytes among larger fields.
    errors.sort(key=lambda field: _json_bytes(field[1]))
    for index, (log, error) in enumerate(errors):
        share = remaining // (len(errors) - index)
        log["error"] = error if _json_bytes(error) - 2 <= share else _fit_text(error, share)
        remaining -= _json_bytes(log["error"]) - 2
    details.sort(key=lambda field: _json_bytes(field[2]))
    for index, (data, key, text, truncated) in enumerate(details):
        share = remaining // (len(details) - index)
        if _json_bytes(text) - 2 <= share:
            data[key] = text
            remaining -= _json_bytes(text) - 2
            if not truncated:
                reserved = _json_bytes(data)
                data.pop(f"{key}_truncated")
                remaining += reserved - _json_bytes(data)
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
        use_call_ledger: bool = False,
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
        self._use_call_ledger = use_call_ledger

    def handle(self, event: AgentBackendStreamInternalEvent) -> list[WorkflowAgentToolActivity]:
        """Return activity snapshots produced by one stream event.

        Unrelated kinds, malformed payloads, missing ids, and duplicate
        terminal transitions return an empty list.
        """
        if event.event_kind not in {"function_tool_call", "function_tool_result", "part_start"}:
            return []
        part = self._stream_part(event.data, result_event=event.event_kind == "function_tool_result")
        if part is None or (self._use_call_ledger and part.tool_name in CALL_TOOL_NAMES):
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
        bounded_error = _bounded_text(error).text or None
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
            persisted_input = _persisted_field(state.tool_input, state.persisted_input)
            persisted_output = _persisted_field(state.tool_output, state.persisted_output)
            data = activity.data.model_copy(
                update={
                    "tool_input": persisted_input.text,
                    "tool_input_truncated": persisted_input.truncated,
                    "tool_output": persisted_output.text,
                    "tool_output_truncated": persisted_output.truncated,
                }
            ).model_dump(mode="json")
            error_text = (
                state.persisted_error.text
                if state.persisted_error is not None
                else (_persisted_text(state.error).text if state.error else None)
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
        if _bound_action_logs(logs, dify_config.AGENT_V2_ACTION_LOG_MAX_BYTES):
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
            persisted_input=_oversized_persisted_text(part.args, bounded_input),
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
        persisted_input = _oversized_persisted_text(part.args, bounded_input)
        if state is None:
            state = _ToolCallState(
                tool_call_id=part.tool_call_id,
                tool_name=part.tool_name,
                tool_input=bounded_input,
                started_at=monotonic(),
                persisted_input=persisted_input,
                status=ActivityStatus.RUNNING,
            )
            self._calls[key] = state
            return [self._snapshot(run_id, state)]
        if state.status != ActivityStatus.STARTED:
            return []
        state.tool_name = part.tool_name
        state.tool_input = bounded_input
        state.persisted_input = persisted_input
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
                tool_input=_ClippedText(""),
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
            state.error = bounded_error.text or None
            state.persisted_error = _oversized_persisted_text(part.content, bounded_error) if state.error else None
        else:
            output = _bounded_text(part.content)
            persisted_output = _oversized_persisted_text(part.content, output)
            state.tool_output = output
            state.persisted_output = persisted_output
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
                state.error = output.text or None
                state.persisted_error = persisted_output if state.error else None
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
                tool_input=state.tool_input.text,
                tool_output=state.tool_output.text,
                node_title=self._node_title,
                call_limit=state.call_limit,
                tool_input_truncated=state.tool_input.truncated,
                tool_output_truncated=state.tool_output.truncated,
            ),
            metadata=WorkflowAgentToolActivityMetadata(
                icon=self._tool_icons.get(state.tool_name),
                elapsed_time=state.elapsed_time,
            ),
        )
