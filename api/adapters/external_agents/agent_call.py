"""A2A transport for one Call-owned BYOA Invocation and its pinned connection."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pydantic import JsonValue

from adapters.external_agents.gateway import checked_url
from repositories.external_agents.runtime_repository import AgentCallInvocation, ExternalRuntimeRepository
from services.agent_calls.contracts import DispatchInput, ParentScope
from services.agent_calls.external_contracts import (
    ExternalCallSnapshot,
    ExternalCallState,
    ExternalCallUnavailableError,
    ExternalCancelReceipt,
)
from services.external_agents.io_contracts import JsonObject
from services.external_agents.protocol import (
    ConnectionSpec,
    GatewayError,
    GatewayPort,
    GatewayReceipt,
    GatewayReceiptKind,
    SendRequest,
)
from services.external_agents.runtime_contracts import RuntimeError

_INITIAL_SSE_MAX_SECONDS = 3.0
_FILE_FIELDS = frozenset(("raw", "url", "fileRef", "file_id", "fileId", "download_url", "downloadUrl"))
_SECRET_FIELDS = frozenset(("authorization", "bearer", "token", "access_token", "api_key", "password"))
_FINAL = frozenset((ExternalCallState.SUCCEEDED, ExternalCallState.FAILED, ExternalCallState.CANCELLED))
_REMOTE_STATES = {
    "TASK_STATE_SUBMITTED": ("submitted", ExternalCallState.WORKING),
    "TASK_STATE_WORKING": ("working", ExternalCallState.WORKING),
    "TASK_STATE_INPUT_REQUIRED": ("input-required", ExternalCallState.INPUT_REQUIRED),
    "TASK_STATE_AUTH_REQUIRED": ("auth-required", ExternalCallState.AUTH_REQUIRED),
    "TASK_STATE_COMPLETED": ("completed", ExternalCallState.SUCCEEDED),
    "TASK_STATE_FAILED": ("failed", ExternalCallState.FAILED),
    "TASK_STATE_REJECTED": ("rejected", ExternalCallState.FAILED),
    "TASK_STATE_CANCELED": ("canceled", ExternalCallState.CANCELLED),
}


def _contains_file(value: JsonValue) -> bool:
    if isinstance(value, dict):
        return bool(_FILE_FIELDS & value.keys()) or any(_contains_file(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_file(item) for item in value)
    return False


def _strip_secret_fields(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {key: _strip_secret_fields(item) for key, item in value.items() if key.casefold() not in _SECRET_FIELDS}
    if isinstance(value, list):
        return [_strip_secret_fields(item) for item in value]
    return value


@dataclass(frozen=True, slots=True)
class _Output:
    value: JsonValue
    files_quarantined: bool = False


def _safe_output(parts: list[JsonValue], *, limit: int) -> _Output:
    """Keep scoped text and data. A wire file has no local ownership receipt."""
    text: list[str] = []
    values: list[JsonValue] = []
    files = False
    for part in parts:
        if isinstance(part, dict):
            if _FILE_FIELDS & part.keys():
                files = True
            elif isinstance(content := part.get("text"), str):
                text.append(content)
            elif "data" in part:
                data = part["data"]
                if _contains_file(data):
                    files = True
                else:
                    values.append(_strip_secret_fields(data))
    value: JsonValue = None
    if text and not values:
        value = "\n".join(text)
    elif values and not text:
        value = values[0] if len(values) == 1 else values
    elif text and values:
        value = {"text": "\n".join(text), "data": values}
    if value is not None and len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > limit:
        value = value.encode()[: max(0, limit // 4)].decode(errors="ignore") if isinstance(value, str) else None
    return _Output(value, files)


def _part_list(value: JsonValue) -> list[JsonValue]:
    if isinstance(value, dict) and isinstance(parts := value.get("parts"), list):
        return parts
    return []


def _message_text(message: JsonObject) -> str:
    return "\n".join(
        content
        for part in _part_list(message)
        if isinstance(part, dict) and isinstance(content := part.get("text"), str)
    ).strip()[:2_048]


def _id(value: str | None) -> str | None:
    if value is not None and (not value or len(value) > 512):
        raise GatewayError(
            "invalid_response", "The external identifier exceeds the supported bound.", submission_unknown=True
        )
    return value


def _action_url(value: JsonValue, endpoint: str) -> str | None:
    """Use an explicit credential-free HTTPS path in the verified provider's origin."""
    if not isinstance(value, str) or len(value) > 2_048 or "[REDACTED]" in value:
        return None
    try:
        safe = checked_url(value)
        supplied, configured = urlsplit(safe), urlsplit(endpoint)
        if (supplied.hostname, supplied.port or 443) == (configured.hostname, configured.port or 443):
            return value
    except GatewayError:
        return None
    return None


class ExternalAgentCallAdapter:
    """Reuse the frozen A2A profile and durable Invocation without the legacy node worker."""

    def __init__(
        self,
        *,
        repository: ExternalRuntimeRepository,
        gateway: GatewayPort,
        now: Callable[[], datetime],
        io_timeout_seconds: float,
        sse_window_seconds: float,
        max_payload_bytes: int = 200 * 1024,
    ) -> None:
        self._repository = repository
        self._gateway = gateway
        self._now = now
        self._io_timeout = io_timeout_seconds
        self._sse_window = sse_window_seconds
        self._limit = max_payload_bytes

    def _parts(self, value: JsonValue) -> tuple[JsonObject, ...]:
        if _contains_file(value):
            raise ExternalCallUnavailableError("external_material_policy_unavailable")
        message = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
        if not message.strip() or len(message.encode()) > self._limit:
            raise ExternalCallUnavailableError("invalid_external_input")
        return ({"text": message, "mediaType": "text/plain"},)

    def _submit_timeout(self, attempt: DispatchInput, *, streaming: bool) -> float:
        deadline = (
            attempt.deadline_at.astimezone(UTC)
            if attempt.deadline_at.tzinfo is not None
            else attempt.deadline_at.replace(tzinfo=UTC)
        )
        remaining = (deadline - self._now()).total_seconds()
        limit = min(self._io_timeout, self._sse_window, _INITIAL_SSE_MAX_SECONDS) if streaming else self._io_timeout
        if remaining <= 0:
            raise ExternalCallUnavailableError("deadline_exceeded")
        return min(limit, remaining)

    def _existing(self, attempt: DispatchInput) -> AgentCallInvocation:
        invocation = self._repository.read_agent_call(attempt.scope, attempt.permit.call_id)
        if invocation is None:
            raise ExternalCallUnavailableError("external_invocation_unavailable")
        return invocation

    def recover(self, scope: ParentScope, call_id: str) -> ExternalCallSnapshot | None:
        """Read only the durable original Invocation. Recovery never issues another Send."""
        try:
            invocation = self._repository.read_agent_call(scope, call_id)
        except RuntimeError:
            return None
        return invocation.observation if invocation is not None else None

    def submit(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        """Perform one business Send, preserving a correlated SSE prefix after an I/O cutoff."""
        if attempt.material_ids:
            raise ExternalCallUnavailableError("external_material_policy_unavailable")
        try:
            owned = self._repository.begin_agent_call(attempt, self._parts(attempt.input_data), now=self._now())
        except RuntimeError as error:
            raise ExternalCallUnavailableError(error.code) from None
        if owned is None:
            return self._existing(attempt).observation
        connection: ConnectionSpec | None = None
        try:
            connection = self._repository.read_agent_call_connection(attempt)
            streaming = connection.supports_streaming
            response = self._gateway.send(
                connection,
                SendRequest(
                    message_id=owned.invocation.message_id,
                    parts=owned.invocation.parts,
                    context_id=owned.invocation.carried_context_id,
                ),
                streaming=streaming,
                timeout_seconds=self._submit_timeout(attempt, streaming=streaming),
            )
            snapshot = self._observation(owned, connection, response)
        except GatewayError as error:
            snapshot = self._send_error(owned, connection, error)
        except RuntimeError as error:
            snapshot = replace(owned.observation, state=ExternalCallState.FAILED, reason=error.code)
        except ExternalCallUnavailableError as error:
            snapshot = replace(owned.observation, state=ExternalCallState.FAILED, reason=str(error))
        return self._repository.save_agent_call_observation(attempt, owned, snapshot, now=self._now())

    def _known_observation(
        self, owned: AgentCallInvocation, connection: ConnectionSpec | None, error: GatewayError
    ) -> ExternalCallSnapshot | None:
        """Keep scrubbed provider facts only after authenticating their Task and context."""
        if error.known_receipt is None or connection is None:
            return None
        try:
            known = self._observation(owned, connection, error.known_receipt)
        except GatewayError:
            return None
        if error.code == "credential_reflection":
            # This receipt can prove state but cannot establish a safe supplement action.
            return replace(known, reason=error.code, can_supplement=False)
        return known

    def _send_error(
        self, owned: AgentCallInvocation, connection: ConnectionSpec | None, error: GatewayError
    ) -> ExternalCallSnapshot:
        known = self._known_observation(owned, connection, error)
        if known is not None:
            return known
        state = (
            ExternalCallState.UNKNOWN
            if error.submission_unknown or error.known_receipt is not None
            else ExternalCallState.FAILED
        )
        return replace(owned.observation, state=state, reason=error.code)

    def query(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        """Read only the Task identity already bound by this Invocation."""
        owned = self._existing(attempt)
        current = owned.observation
        if current.task_id is None or current.state in _FINAL:
            return current
        connection: ConnectionSpec | None = None
        try:
            connection = self._repository.read_agent_call_connection(attempt)
            response = self._gateway.get_task(connection, current.task_id, timeout_seconds=self._io_timeout)
            snapshot = self._observation(owned, connection, response)
        except GatewayError as error:
            snapshot = self._known_observation(owned, connection, error) or replace(
                current, state=ExternalCallState.UNKNOWN, reason=error.code
            )
        except RuntimeError as error:
            snapshot = replace(current, state=ExternalCallState.UNKNOWN, reason=error.code)
        return self._repository.save_agent_call_observation(attempt, owned, snapshot, now=self._now())

    def supplement(self, attempt: DispatchInput, sequence: int, payload: JsonValue) -> ExternalCallSnapshot:
        """Send each committed supplement once to its exact active Task; GetTask confirms progress."""
        try:
            owned = self._repository.reserve_agent_call_supplement(attempt, sequence)
        except RuntimeError as error:
            raise ExternalCallUnavailableError(error.code) from None
        if owned is None:
            return self._existing(attempt).observation
        current = owned.observation
        if current.task_id is None or current.context_id is None:
            raise ExternalCallUnavailableError("external_task_unavailable")
        try:
            parts = self._parts(payload)
            connection = self._repository.read_agent_call_connection(attempt)
            response = self._gateway.send(
                connection,
                SendRequest(
                    message_id=f"{owned.invocation.id}:{sequence}",
                    parts=parts,
                    context_id=current.context_id,
                    task_id=current.task_id,
                ),
                streaming=False,
                timeout_seconds=self._submit_timeout(attempt, streaming=False),
            )
            self._assert_identity(owned, response)
        except (GatewayError, RuntimeError) as error:
            snapshot = replace(current, reason=error.code, can_supplement=False)
        except ExternalCallUnavailableError as error:
            snapshot = replace(current, reason=str(error), can_supplement=False)
        else:
            snapshot = replace(current, reason=None)
        return self._repository.save_agent_call_observation(attempt, owned, snapshot, now=self._now())

    def cancel(self, attempt: DispatchInput) -> ExternalCancelReceipt:
        """Cancel the exact saved Task; a response may acknowledge without confirming a terminal."""
        owned = self._existing(attempt)
        current = owned.observation
        if current.task_id is None or current.state in _FINAL:
            return ExternalCancelReceipt(
                False, current, "external_task_unavailable" if current.task_id is None else None
            )
        connection: ConnectionSpec | None = None
        failure: str | None = None
        try:
            connection = self._repository.read_agent_call_connection(attempt)
            response = self._gateway.cancel_task(connection, current.task_id, timeout_seconds=self._io_timeout)
            snapshot = self._observation(owned, connection, response)
        except GatewayError as error:
            known = self._known_observation(owned, connection, error)
            if known is not None:
                snapshot = known
            else:
                failure = error.code
                snapshot = replace(current, reason=failure, can_supplement=False)
        except RuntimeError as error:
            failure = error.code
            snapshot = replace(current, reason=failure, can_supplement=False)
        saved = self._repository.save_agent_call_observation(attempt, owned, snapshot, now=self._now())
        return ExternalCancelReceipt(failure is None, saved, failure)

    @staticmethod
    def _assert_identity(owned: AgentCallInvocation, receipt: GatewayReceipt) -> None:
        current = owned.observation
        context = current.context_id or owned.invocation.carried_context_id
        actual_task = receipt.task_id
        if receipt.kind == GatewayReceiptKind.MESSAGE:
            actual_task = receipt.payload.get("taskId") if isinstance(receipt.payload.get("taskId"), str) else None
        if current.task_id and current.task_id != actual_task:
            raise GatewayError(
                "task_correlation_failed", "The response belongs to another external Task.", submission_unknown=True
            )
        if context and receipt.context_id != context:
            raise GatewayError(
                "context_correlation_failed",
                "The response belongs to another external context.",
                submission_unknown=True,
            )

    @staticmethod
    def _status_message(receipt: GatewayReceipt) -> JsonObject:
        status = receipt.payload.get("status")
        message = status.get("message") if isinstance(status, dict) else None
        if not isinstance(message, dict):
            return {}
        if (
            message.get("role") != "ROLE_AGENT"
            or message.get("taskId") not in (None, receipt.task_id)
            or message.get("contextId") not in (None, receipt.context_id)
        ):
            raise GatewayError(
                "task_correlation_failed",
                "The status Message belongs to another external Task.",
                submission_unknown=True,
            )
        return message

    def _observation(
        self, owned: AgentCallInvocation, connection: ConnectionSpec, receipt: GatewayReceipt
    ) -> ExternalCallSnapshot:
        """Project wire content after verifying that all selected output belongs to this remote owner."""
        self._assert_identity(owned, receipt)
        task, context = _id(receipt.task_id), _id(receipt.context_id)
        current = owned.observation
        if receipt.kind == GatewayReceiptKind.MESSAGE:
            if receipt.payload.get("taskId") is not None:
                raise GatewayError(
                    "task_correlation_failed", "A direct output cannot assign an unbound Task.", submission_unknown=True
                )
            data = _safe_output(_part_list(receipt.payload), limit=self._limit)
            return ExternalCallSnapshot(
                current.invocation_id,
                ExternalCallState.SUCCEEDED,
                context_id=context,
                output=data.value,
                reason="unowned_file_output" if data.files_quarantined else None,
                execution_state="completed",
            )
        if task is None or receipt.state not in _REMOTE_STATES:
            raise GatewayError(
                "invalid_response", "The remote Task has no supported identity or state.", submission_unknown=True
            )
        remote_state, state = _REMOTE_STATES[receipt.state]
        message = self._status_message(receipt)
        artifacts = receipt.payload.get("artifacts")
        parts = [part for artifact in artifacts for part in _part_list(artifact)] if isinstance(artifacts, list) else []
        output = _safe_output(
            parts or (_part_list(message) if state == ExternalCallState.SUCCEEDED else []), limit=self._limit
        )
        text = _message_text(message)
        metadata = message.get("metadata")
        properties = metadata if isinstance(metadata, dict) else {}
        can_supplement = (
            state == ExternalCallState.INPUT_REQUIRED
            and context is not None
            and properties.get("supplementSupported") is not False
        )
        action: JsonObject | None = None
        if state == ExternalCallState.INPUT_REQUIRED:
            action = {"question": text or "The external Agent requests more input."}
        elif state == ExternalCallState.AUTH_REQUIRED:
            path = _action_url(properties.get("authorizationUrl"), connection.endpoint)
            action = {
                "question": text or "The external Agent requires authorization.",
                "path_available": path is not None,
            }
            if path is not None:
                action["authorization_url"] = path
        value = output.value if output.value is not None else current.output
        reason = "unowned_file_output" if output.files_quarantined else None
        if state == ExternalCallState.FAILED:
            reason = "external_task_rejected" if remote_state == "rejected" else "external_task_failed"
            if text:
                value = {"partial_output": value, "detail": text}
        return ExternalCallSnapshot(
            current.invocation_id,
            state,
            task_id=task,
            context_id=context,
            output=value,
            reason=reason,
            action=action,
            can_supplement=can_supplement,
            execution_state=remote_state,
        )
