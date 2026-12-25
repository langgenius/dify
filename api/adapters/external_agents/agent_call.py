"""A2A transport for one Call-owned BYOA Invocation and its pinned connection."""

import base64
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit

from pydantic import JsonValue, ValidationError

from adapters.external_agents.call_usage import MetadataCallUsageProof
from adapters.external_agents.gateway import A2AGateway, checked_url
from adapters.external_agents.receipts import ReceiptStatusMessage, ReceiptTask
from adapters.external_agents.transport import BoundedTransport, TransportError
from adapters.external_agents.types import MessageRoleV1, MessageV1, PartV1
from repositories.external_agents.runtime_repository import (
    CALL_FILES_PENDING,
    AgentCallInvocation,
    ExternalRuntimeRepository,
)
from services.agent_calls.contracts import DispatchInput, ParentScope
from services.agent_calls.external_contracts import (
    ExternalAction,
    ExternalAuthorizationAction,
    ExternalCallSnapshot,
    ExternalCallState,
    ExternalCallUnavailableError,
    ExternalCancelReceipt,
    ExternalInputAction,
)
from services.agent_calls.files import CallFileError, CallFileSlot, ExternalCallFileWriter
from services.external_agents.file_profile import (
    DEFAULT_FILE_LIMITS,
    FileLimits,
    file_byte_limit,
    normalize_media_type,
    validate_blob,
)
from services.external_agents.io_contracts import ExternalIOError, FileBlob, JsonObject
from services.external_agents.observability import ExternalObservabilityService
from services.external_agents.protocol import (
    TRACEABILITY_URI,
    ConnectionSpec,
    GatewayError,
    GatewayReceipt,
    GatewayReceiptKind,
    SendRequest,
)
from services.external_agents.runtime_contracts import RuntimeError
from services.external_agents.traceability import extract_trace_payloads

logger = logging.getLogger(__name__)

_INITIAL_SSE_MAX_SECONDS = 3.0
_FILE_FIELDS = frozenset(
    (
        "raw",
        "url",
        "fileRef",
        "file_ref",
        "file_id",
        "fileId",
        "download_url",
        "downloadUrl",
        "related_id",
        "upload_file_id",
        "tool_file_id",
        "material_ids",
        "artifact_ref",
    )
)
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
        return (
            value.get("dify_model_identity") == "__dify__file__"
            or bool(_FILE_FIELDS & value.keys())
            or any(_contains_file(item) for item in value.values())
        )
    if isinstance(value, list):
        return any(_contains_file(item) for item in value)
    return isinstance(value, str) and value.startswith(("dify-file-ref:", "call-file:", "call_file:"))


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


def _safe_output(parts: list[PartV1], *, limit: int, handing_off_files: bool = False) -> _Output:
    """Keep scoped text and data. A wire file has no local ownership receipt."""
    text: list[str] = []
    values: list[JsonValue] = []
    files = False
    for part in parts:
        if part.raw is not None or part.url is not None:
            files = files or not handing_off_files
        elif part.text is not None:
            text.append(part.text)
        elif _contains_file(part.data):
            files = True
        else:
            values.append(_strip_secret_fields(part.data))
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


@dataclass(frozen=True, slots=True)
class _Receipt:
    """Keep the typed handoff with the exact scrubbed JSON carrier used for trace and usage evidence."""

    wire: GatewayReceipt = field(repr=False)
    payload: MessageV1 | ReceiptTask = field(repr=False)

    @classmethod
    def parse(cls, wire: GatewayReceipt) -> "_Receipt":
        """Parse the scrubbed payload once. Never return validation details containing provider data."""
        try:
            payload = (
                MessageV1.model_validate(wire.payload)
                if wire.kind == GatewayReceiptKind.MESSAGE
                else ReceiptTask.model_validate(wire.payload)
            )
        except ValidationError:
            raise GatewayError("invalid_response", "Invalid external receipt.", submission_unknown=True) from None
        return cls(wire, payload)

    def status_message(self) -> ReceiptStatusMessage | None:
        """Expose only an Agent-authored status of this exact Task and context, or reject the receipt."""
        message = self.payload.status.message if isinstance(self.payload, ReceiptTask) else None
        if message is not None and (
            message.role != MessageRoleV1.AGENT
            or message.task_id not in (None, self.wire.task_id)
            or message.context_id not in (None, self.wire.context_id)
        ):
            raise GatewayError(
                "task_correlation_failed",
                "The status Message belongs to another external Task.",
                submission_unknown=True,
            )
        return message


def _message_text(message: ReceiptStatusMessage | None) -> str:
    """Use a bounded, text-only question from a correlated Message, or no question if absent."""
    if message is None:
        return ""
    return "\n".join(part.text for part in message.parts if part.text is not None).strip()[:2_048]


def _id(value: str | None) -> str | None:
    if value is not None and (not value or len(value) > 512):
        raise GatewayError(
            "invalid_response", "The external identifier exceeds the supported bound.", submission_unknown=True
        )
    return value


def _action_url(value: str | None, endpoint: str) -> str | None:
    """Use an explicit credential-free HTTPS path in the verified provider's origin."""
    if value is None or len(value) > 2_048 or "[REDACTED]" in value:
        return None
    try:
        safe = checked_url(value)
        supplied, configured = urlsplit(safe), urlsplit(endpoint)
        if (supplied.hostname, supplied.port or 443) == (configured.hostname, configured.port or 443):
            return value
    except GatewayError:
        return None
    return None


@dataclass(frozen=True, slots=True)
class _ReceiptFile:
    """Private in-memory file candidate, never part of a detached observation."""

    delivery_key: str
    part: PartV1 = field(repr=False)

    def file_slot(self) -> CallFileSlot | None:
        """Read only explicit File Part output metadata. Malformed hints leave the verified file unnamed."""
        metadata = self.part.metadata
        if "variable_name" not in metadata:
            return None
        try:
            return CallFileSlot.model_validate({k: metadata[k] for k in CallFileSlot.model_fields if k in metadata})
        except ValidationError:
            return None


def _receipt_slots(files: tuple[_ReceiptFile, ...]) -> tuple[CallFileSlot | None, ...]:
    """Keep file delivery independent of conflicting optional labels within one verified receipt."""
    slots = tuple(candidate.file_slot() for candidate in files)
    types: dict[str, str] = {}
    owners: dict[tuple[str, int], str] = {}
    conflicts: set[str] = set()
    for candidate, slot in zip(files, slots, strict=True):
        if slot is not None:
            name = slot.variable_name
            kind = types.setdefault(name, slot.variable_type)
            owner = owners.setdefault((name, slot.variable_index), candidate.delivery_key)
            if kind != slot.variable_type or owner != candidate.delivery_key:
                conflicts.add(name)
    return tuple(None if slot is not None and slot.variable_name in conflicts else slot for slot in slots)


def _receipt_files(receipt: _Receipt) -> tuple[_ReceiptFile, ...]:
    """Derive stable coordinates only from verified Message or Task fields, excluding trace artifacts."""
    payload, wire = receipt.payload, receipt.wire
    groups: list[tuple[str, list[PartV1]]] = []
    if isinstance(payload, MessageV1):
        groups.append((f"message:{payload.messageId}", payload.parts))
    else:
        groups.extend(
            (f"artifact:{artifact.artifactId}", artifact.parts)
            for artifact in payload.artifacts
            if TRACEABILITY_URI not in artifact.extensions
        )
        message = payload.status.message
        if message is not None and message.message_id:
            groups.append((f"status:{message.message_id}", message.parts))
    return tuple(
        _ReceiptFile(
            sha256(json.dumps((wire.task_id, wire.context_id, group, index)).encode()).hexdigest(),
            part,
        )
        for group, parts in groups
        for index, part in enumerate(parts)
        if part.raw is not None or part.url is not None
    )


class ExternalAgentCallAdapter:
    """Reuse the frozen A2A profile and durable Invocation without the legacy node worker."""

    def __init__(
        self,
        *,
        repository: ExternalRuntimeRepository,
        gateway: A2AGateway,
        now: Callable[[], datetime],
        io_timeout_seconds: float,
        sse_window_seconds: float,
        max_payload_bytes: int = 200 * 1024,
        call_files: ExternalCallFileWriter | None = None,
        file_transport: BoundedTransport | None = None,
        file_limits: FileLimits = DEFAULT_FILE_LIMITS,
        observations: ExternalObservabilityService | None = None,
    ) -> None:
        self._repository = repository
        self._gateway = gateway
        self._now = now
        self._io_timeout = io_timeout_seconds
        self._sse_window = sse_window_seconds
        self._limit = max_payload_bytes
        self._call_files = call_files
        self._file_transport = file_transport
        self._file_limits = file_limits
        self._observations = observations
        self._usage_proof = MetadataCallUsageProof()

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

    def _visible_observation(self, owned: AgentCallInvocation) -> ExternalCallSnapshot:
        """Give a live handoff its bounded I/O window, then report a missing receipt without replaying it."""
        snapshot = owned.observation
        if snapshot.reason != CALL_FILES_PENDING:
            return snapshot
        ended = owned.invocation.ended_at
        if ended is not None and self._now() < ended + timedelta(seconds=self._io_timeout):
            return replace(snapshot, state=ExternalCallState.WORKING)
        return replace(snapshot, state=ExternalCallState.FAILED, reason="external_file_handoff_unconfirmed")

    def recover(self, scope: ParentScope, call_id: str) -> ExternalCallSnapshot | None:
        """Read only the durable original Invocation. Recovery never issues another Send."""
        try:
            invocation = self._repository.read_agent_call(scope, call_id)
        except RuntimeError:
            return None
        return self._visible_observation(invocation) if invocation is not None else None

    def submit(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        """Perform one business Send, preserving a correlated SSE prefix after an I/O cutoff."""
        if attempt.material_ids:
            raise ExternalCallUnavailableError("external_material_policy_unavailable")
        try:
            owned = self._repository.begin_agent_call(attempt, self._parts(attempt.input_data), now=self._now())
        except RuntimeError as error:
            raise ExternalCallUnavailableError(error.code) from None
        if owned is None:
            return self._visible_observation(self._existing(attempt))
        connection: ConnectionSpec | None = None
        receipt: _Receipt | None = None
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
            parsed = _Receipt.parse(response)
            snapshot = self._observation(owned, connection, parsed)
            receipt = parsed
        except GatewayError as error:
            snapshot, receipt = self._send_error(owned, connection, error)
        except RuntimeError as error:
            snapshot = replace(owned.observation, state=ExternalCallState.FAILED, reason=error.code)
        except ExternalCallUnavailableError as error:
            snapshot = replace(owned.observation, state=ExternalCallState.FAILED, reason=str(error))
        return self._write_observation(attempt, owned, snapshot, receipt, connection)

    def _known_observation(
        self, owned: AgentCallInvocation, connection: ConnectionSpec | None, error: GatewayError
    ) -> tuple[ExternalCallSnapshot | None, _Receipt | None]:
        """Retain a scrubbed prefix only after verifying its owner. Unsafe prefixes carry no files or trace."""
        if error.known_receipt is None or connection is None:
            return None, None
        try:
            receipt = _Receipt.parse(error.known_receipt)
            known = self._observation(owned, connection, receipt)
        except GatewayError:
            return None, None
        if error.code == "credential_reflection":
            # This receipt can prove state but cannot establish a safe supplement action.
            return replace(known, reason=error.code, can_supplement=False), None
        return known, receipt

    def _send_error(
        self, owned: AgentCallInvocation, connection: ConnectionSpec | None, error: GatewayError
    ) -> tuple[ExternalCallSnapshot, _Receipt | None]:
        """Preserve verified Send results. Unknown acceptance never authorizes a second Send."""
        known, receipt = self._known_observation(owned, connection, error)
        if known is not None:
            return known, receipt
        state = (
            ExternalCallState.UNKNOWN
            if error.submission_unknown or error.known_receipt is not None
            else ExternalCallState.FAILED
        )
        return replace(owned.observation, state=state, reason=error.code), None

    def query(self, attempt: DispatchInput) -> ExternalCallSnapshot:
        """Read only the Task identity already bound by this Invocation."""
        owned = self._existing(attempt)
        current = owned.observation
        if current.task_id is None or current.state in _FINAL:
            return self._visible_observation(owned)
        connection: ConnectionSpec | None = None
        receipt: _Receipt | None = None
        try:
            connection = self._repository.read_agent_call_connection(attempt)
            response = self._gateway.get_task(connection, current.task_id, timeout_seconds=self._io_timeout)
            parsed = _Receipt.parse(response)
            snapshot = self._observation(owned, connection, parsed)
            receipt = parsed
        except GatewayError as error:
            known, receipt = self._known_observation(owned, connection, error)
            snapshot = known or replace(current, state=ExternalCallState.UNKNOWN, reason=error.code)
        except RuntimeError as error:
            snapshot = replace(current, state=ExternalCallState.UNKNOWN, reason=error.code)
        return self._write_observation(attempt, owned, snapshot, receipt, connection)

    def supplement(self, attempt: DispatchInput, sequence: int, payload: JsonValue) -> ExternalCallSnapshot:
        """Reject outbound files before reserving a supplement or issuing any business POST."""
        try:
            parts = self._parts(payload)
        except ExternalCallUnavailableError as error:
            owned = self._existing(attempt)
            denied = replace(owned.observation, reason=str(error), can_supplement=False)
            return self._repository.save_agent_call_observation(attempt, owned, denied, now=self._now())
        try:
            owned = self._repository.reserve_agent_call_supplement(attempt, sequence)
        except RuntimeError as error:
            raise ExternalCallUnavailableError(error.code) from None
        if owned is None:
            return self._visible_observation(self._existing(attempt))
        current = owned.observation
        if current.task_id is None or current.context_id is None:
            raise ExternalCallUnavailableError("external_task_unavailable")
        receipt: _Receipt | None = None
        connection: ConnectionSpec | None = None
        try:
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
            parsed = _Receipt.parse(response)
            self._assert_identity(owned, parsed)
            completed = (
                self._observation(owned, connection, parsed)
                if self._call_files is not None and response.state == "TASK_STATE_COMPLETED"
                else None
            )
            if owned.invocation.tracing_enabled:
                parsed.status_message()
            receipt = parsed
        except (GatewayError, RuntimeError) as error:
            snapshot = replace(current, reason=error.code, can_supplement=False)
        except ExternalCallUnavailableError as error:
            snapshot = replace(current, reason=str(error), can_supplement=False)
        else:
            if completed is not None:
                return self._write_observation(attempt, owned, completed, receipt, connection)
            snapshot = replace(current, reason=None)
        return self._write_observation(attempt, owned, snapshot, receipt, connection)

    def cancel(self, attempt: DispatchInput) -> ExternalCancelReceipt:
        """Cancel the exact saved Task; a response may acknowledge without confirming a terminal."""
        owned = self._existing(attempt)
        current = owned.observation
        if current.task_id is None or current.state in _FINAL:
            return ExternalCancelReceipt(
                False,
                self._visible_observation(owned),
                "external_task_unavailable" if current.task_id is None else None,
            )
        connection: ConnectionSpec | None = None
        failure: str | None = None
        receipt: _Receipt | None = None
        try:
            connection = self._repository.read_agent_call_connection(attempt)
            response = self._gateway.cancel_task(connection, current.task_id, timeout_seconds=self._io_timeout)
            parsed = _Receipt.parse(response)
            snapshot = self._observation(owned, connection, parsed)
            receipt = parsed
        except GatewayError as error:
            known, receipt = self._known_observation(owned, connection, error)
            if known is not None:
                snapshot = known
            else:
                failure = error.code
                snapshot = replace(current, reason=failure, can_supplement=False)
        except RuntimeError as error:
            failure = error.code
            snapshot = replace(current, reason=failure, can_supplement=False)
        saved = self._write_observation(attempt, owned, snapshot, receipt, connection)
        return ExternalCancelReceipt(failure is None, saved, failure)

    def _write_observation(
        self,
        attempt: DispatchInput,
        owned: AgentCallInvocation,
        snapshot: ExternalCallSnapshot,
        receipt: _Receipt | None,
        connection: ConnectionSpec | None,
    ) -> ExternalCallSnapshot:
        """Keep the confirmed Task ownership durable before fetching or handing off any returned bytes."""
        writer = self._call_files
        wire = receipt.wire if receipt is not None else None
        files = (
            _receipt_files(receipt)
            if writer is not None and receipt is not None and snapshot.state == ExternalCallState.SUCCEEDED
            else ()
        )
        reported_usage = (
            self._usage_proof.prove(wire)
            if wire is not None and (snapshot.task_id, snapshot.context_id) == (wire.task_id, wire.context_id)
            else None
        )
        if not files or writer is None or connection is None:
            saved = self._repository.save_agent_call_observation(
                attempt, owned, snapshot, now=self._now(), reported_usage=reported_usage
            )
            self._capture_internal_trace(attempt, owned, saved, wire)
            return saved

        pending = replace(snapshot, reason=CALL_FILES_PENDING)
        saved = self._repository.save_agent_call_observation(
            attempt, owned, pending, now=self._now(), reported_usage=reported_usage
        )
        self._capture_internal_trace(attempt, owned, saved, wire)
        if saved != replace(pending, version=saved.version):
            return self._visible_observation(self._existing(attempt)) if saved.reason == CALL_FILES_PENDING else saved

        error = self._deliver_files(attempt, writer, files, connection)
        return self._repository.complete_agent_call_file_delivery(
            attempt, saved, original_reason=snapshot.reason, delivery_error=error
        )

    def _capture_internal_trace(
        self,
        attempt: DispatchInput,
        owned: AgentCallInvocation,
        saved: ExternalCallSnapshot,
        wire: GatewayReceipt | None,
    ) -> None:
        """Record only trace carriers from the exact receipt proven by durable Task/context ownership."""
        observations = self._observations
        if (
            observations is None
            or not owned.invocation.tracing_enabled
            or wire is None
            or saved.invocation_id != owned.invocation.id
            or (saved.task_id, saved.context_id) != (wire.task_id, wire.context_id)
        ):
            return
        for source_id, payload in extract_trace_payloads(wire.payload):
            try:
                observations.record_trace(
                    tenant_id=attempt.scope.tenant_id,
                    invocation_id=saved.invocation_id,
                    payload=payload,
                    source_id=source_id,
                    received_at=self._now(),
                )
            except Exception:
                logger.warning("External Call trace observation was not recorded")

    def _deliver_files(
        self,
        attempt: DispatchInput,
        writer: ExternalCallFileWriter,
        files: tuple[_ReceiptFile, ...],
        connection: ConnectionSpec,
    ) -> str | None:
        """Use a single bounded delivery budget while retaining earlier successful ledger entries."""
        if len(files) > self._file_limits.max_files:
            return "too_many_files"
        remaining = self._file_limits.max_total_bytes
        deadline = time.monotonic() + self._io_timeout
        error: str | None = None
        for candidate, slot in zip(files, _receipt_slots(files), strict=True):
            try:
                blob, source = self._file_blob(candidate.part, remaining, deadline)
                remaining -= len(blob.data)
                self._gateway.verify_file_content(connection, blob.data)
                writer.deliver_external_file(
                    attempt,
                    delivery_key=candidate.delivery_key,
                    name=blob.filename,
                    mime_type=blob.media_type,
                    content=blob.data,
                    source_url=source,
                    **({"slot": slot} if slot is not None else {}),
                )
            except (ExternalIOError, GatewayError) as exc:
                error = error or exc.code
            except CallFileError:
                error = error or "external_file_store_failed"
        return error

    def _file_blob(self, part: PartV1, remaining: int, deadline: float) -> tuple[FileBlob, str | None]:
        """Honor frozen BYOA media/size rules and never forward the provider's authorization header."""
        name, mime = part.filename, part.mediaType
        if name is None or mime is None:
            raise ExternalIOError("invalid_file_part", "File name and media type are required.")
        media_type = normalize_media_type(mime)
        bound = min(remaining, file_byte_limit(media_type, self._file_limits))
        validate_blob(FileBlob(filename=name, media_type=media_type, data=b""), self._file_limits)
        timeout = deadline - time.monotonic()
        if timeout <= 0:
            raise ExternalIOError("file_io_deadline_exceeded", "File handoff exceeded its time budget.")
        raw, url = part.raw, part.url
        source = None
        if raw is not None and url is None:
            if len(raw) > 4 * ((bound + 2) // 3):
                raise ExternalIOError("file_too_large", "Encoded file exceeded its byte budget.")
            try:
                content = base64.b64decode(raw, validate=True)
            except ValueError:
                raise ExternalIOError("invalid_file_part", "File bytes are not valid base64.") from None
        elif url is not None and raw is None:
            content, source = self._read_file_url(url, media_type, bound, timeout)
        else:
            raise ExternalIOError("invalid_file_part", "Exactly one file byte or URL source is required.")
        if len(content) > bound:
            raise ExternalIOError("file_too_large", "File exceeded its remaining byte budget.")
        blob = FileBlob(filename=name, media_type=media_type, data=content)
        validate_blob(blob, self._file_limits)
        return blob, source

    def _read_file_url(self, url: str, mime_type: str, bound: int, timeout: float) -> tuple[bytes, str]:
        if bound <= 0:
            raise ExternalIOError("file_total_too_large", "File handoff exhausted its byte budget.")
        transport = self._file_transport
        if transport is None:
            raise ExternalIOError("file_fetch_unavailable", "The remote file cannot be retrieved.")
        try:
            parsed = urlsplit(url)
            origin = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
            checked_url(origin)
            if parsed.fragment or any(ord(c) < 33 for c in url) or "\\" in url:
                raise ValueError("Invalid file URL")
        except (GatewayError, ValueError):
            raise ExternalIOError("invalid_file_url", "The remote file URL is invalid.") from None
        try:
            reply = transport.request(
                "GET",
                url,
                headers={"Accept-Encoding": "identity"},
                body=None,
                timeout_seconds=timeout,
                max_bytes=bound,
            )
        except TransportError:
            raise ExternalIOError("file_fetch_failed", "The remote file could not be safely retrieved.") from None
        if not 200 <= reply.status < 300:
            raise ExternalIOError("file_fetch_failed", "The remote file could not be safely retrieved.")
        returned = normalize_media_type(reply.headers.get("content-type", "application/octet-stream"))
        if returned not in (mime_type, "application/octet-stream"):
            raise ExternalIOError("invalid_file_part", "The remote file media type does not match its receipt.")
        return reply.body, origin

    @staticmethod
    def _assert_identity(owned: AgentCallInvocation, receipt: _Receipt) -> None:
        """Reject any typed receipt that would move the invocation to another Task or context."""
        current = owned.observation
        context = current.context_id or owned.invocation.carried_context_id
        actual_task = receipt.payload.taskId if isinstance(receipt.payload, MessageV1) else receipt.wire.task_id
        if current.task_id and current.task_id != actual_task:
            raise GatewayError(
                "task_correlation_failed", "The response belongs to another external Task.", submission_unknown=True
            )
        if context and receipt.wire.context_id != context:
            raise GatewayError(
                "context_correlation_failed",
                "The response belongs to another external context.",
                submission_unknown=True,
            )

    def _observation(
        self, owned: AgentCallInvocation, connection: ConnectionSpec, receipt: _Receipt
    ) -> ExternalCallSnapshot:
        """Project wire content after verifying that all selected output belongs to this remote owner."""
        self._assert_identity(owned, receipt)
        wire, payload = receipt.wire, receipt.payload
        task, context = _id(wire.task_id), _id(wire.context_id)
        current = owned.observation
        if isinstance(payload, MessageV1):
            if payload.taskId is not None:
                raise GatewayError(
                    "task_correlation_failed", "A direct output cannot assign an unbound Task.", submission_unknown=True
                )
            data = _safe_output(payload.parts, limit=self._limit, handing_off_files=self._call_files is not None)
            return ExternalCallSnapshot(
                current.invocation_id,
                ExternalCallState.SUCCEEDED,
                context_id=context,
                output=data.value,
                reason="unowned_file_output" if data.files_quarantined else None,
                execution_state="completed",
            )
        if task is None or wire.state not in _REMOTE_STATES:
            raise GatewayError(
                "invalid_response", "The remote Task has no supported identity or state.", submission_unknown=True
            )
        remote_state, state = _REMOTE_STATES[wire.state]
        message = receipt.status_message()
        parts = [
            part
            for artifact in payload.artifacts
            if TRACEABILITY_URI not in artifact.extensions
            for part in artifact.parts
        ]
        output = _safe_output(
            parts or (message.parts if message is not None and state == ExternalCallState.SUCCEEDED else []),
            limit=self._limit,
            handing_off_files=self._call_files is not None and state == ExternalCallState.SUCCEEDED,
        )
        text = _message_text(message)
        properties = message.metadata if message is not None else None
        can_supplement = (
            state == ExternalCallState.INPUT_REQUIRED
            and context is not None
            and (properties is None or properties.supplement_supported is not False)
        )
        action: ExternalAction | None = None
        if state == ExternalCallState.INPUT_REQUIRED:
            action = ExternalInputAction(question=text or "The external Agent requests more input.")
        elif state == ExternalCallState.AUTH_REQUIRED:
            path = _action_url(properties.authorization_url if properties is not None else None, connection.endpoint)
            action = ExternalAuthorizationAction(
                question=text or "The external Agent requires authorization.",
                path_available=path is not None,
            )
            if path is not None:
                action["authorization_url"] = path
        value = output.value if output.value is not None else current.output
        reason = "unowned_file_output" if output.files_quarantined else None
        if state == ExternalCallState.FAILED:
            # A remote status message is an untrusted diagnostic. Retain only
            # business artifacts (including an earlier partial result).
            reason = "external_task_rejected" if remote_state == "rejected" else "external_task_failed"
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
