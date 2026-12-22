"""Private, capability-bound operations for the actual Agent Call Parent."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from werkzeug.exceptions import BadRequest, NotFound

from adapters.agent_call_files import AgentCallFiles
from controllers.common.schema import register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import agent_inner_api_only
from extensions.ext_application_services import application_services
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionRequest,
    AgentCallError,
    CallMessage,
    CallNotFoundError,
    CallView,
    DeliveryKind,
    InvalidAgentCallError,
    MessageKind,
    OutputFormat,
    ParentDeliveryState,
    ParentScope,
    ResultOffer,
    Target,
    TargetKind,
)
from services.agent_calls.service import AgentCallService


class _Operation(StrEnum):
    START = "start"
    CONTINUE = "continue"
    QUERY = "query"
    WAIT = "wait"
    SUPPLEMENT = "supplement"
    STOP = "stop"
    PENDING = "pending"
    TRY_FINALIZE = "try_finalize"
    CLOSE = "close"


class SeenQuestion(BaseModel):
    """A question actually present in a successful model request for this Parent."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    call_id: str
    sequence: int = Field(gt=0, le=2_147_483_647, strict=True)


class SeenResult(BaseModel):
    """Private model receipt. Durable consumption still requires a persisted session checkpoint."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    call_id: str
    delivery_token: str = Field(repr=False)


class AgentCallRuntimeRequest(BaseModel):
    """Inputs may select a business operation only. The capability supplies its ownership."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    capability: str = Field(min_length=101, max_length=101, repr=False)
    run_id: str = Field(min_length=32, max_length=36)
    action: _Operation
    target_kind: TargetKind | None = None
    target_id: str | None = None
    call_id: str | None = None
    previous_call_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=255)
    input: JsonValue = None
    task_name: str | None = Field(default=None, description="Optional display name for a new temporary assignment.")
    material_ids: tuple[str, ...] = Field(default=(), max_length=100)
    output_format: OutputFormat | None = None
    after_sequence: int = Field(default=0, ge=0)
    after_call_id: str | None = None
    after_question_id: str | None = None
    seen_questions: tuple[SeenQuestion, ...] = Field(default=(), max_length=4096)
    seen_results: tuple[SeenResult, ...] = Field(default=(), max_length=4096, repr=False)
    question_sequence: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    unavailable: bool = Field(default=False, strict=True)
    proactive: bool = Field(default=False, strict=True)


register_schema_models(inner_api_ns, AgentCallRuntimeRequest)


@inner_api_ns.route("/agent-call/runtime")
class AgentCallRuntimeApi(Resource):
    @inner_api_ns.expect(inner_api_ns.models[AgentCallRuntimeRequest.__name__])
    @agent_inner_api_only
    def post(self) -> dict[str, object]:
        """Accept only calls from the Agent backend with a matching private launch capability."""
        try:
            args = AgentCallRuntimeRequest.model_validate(inner_api_ns.payload)
        except ValidationError:
            raise BadRequest("Invalid Agent Call operation.") from None
        services = application_services()
        try:
            scope = services.agent_call_launch.open(args.capability, args.run_id)
        except CallNotFoundError as exc:
            raise NotFound() from exc
        try:
            return _operate(services.agent_calls, scope, args, files=services.agent_call_files)
        except CallNotFoundError:
            return {"kind": "error", "reason": "call_unavailable"}
        except AdmissionDeniedError as exc:
            return {"kind": "error", "reason": exc.reason}
        except AgentCallError as exc:
            return {"kind": "error", "reason": str(exc) or "operation_rejected"}


def _operate(
    service: AgentCallService, scope: ParentScope, args: AgentCallRuntimeRequest, *, files: AgentCallFiles | None = None
) -> dict[str, object]:
    """Run a single scoped operation, keeping delivery tokens out of visible query history."""
    match args.action:
        case _Operation.START | _Operation.CONTINUE:
            if (
                args.target_kind is None
                or args.target_id is None
                or args.idempotency_key is None
                or (args.action == _Operation.CONTINUE) != (args.previous_call_id is not None)
            ):
                raise InvalidAgentCallError("invalid_operation")
            receipt = service.admit(
                scope,
                AdmissionRequest(
                    args.idempotency_key,
                    Target(args.target_kind, args.target_id),
                    args.input,
                    args.material_ids,
                    args.previous_call_id,
                    output_format=args.output_format,
                    task_name=args.task_name,
                ),
            )
            return {
                "kind": "accepted",
                "call_id": receipt.call_id,
                "context_id": receipt.context_id,
                "target_id": args.target_id,
                "target_kind": args.target_kind.value,
            }
        case _Operation.PENDING | _Operation.TRY_FINALIZE:
            page = service.parent_delivery(
                scope,
                seen_questions=tuple((q.call_id, q.sequence) for q in args.seen_questions),
                seen_results=tuple((r.call_id, r.delivery_token) for r in args.seen_results),
                after_question_id=args.after_question_id,
                after_call_id=args.after_call_id,
                finalize=args.action == _Operation.TRY_FINALIZE,
                child_after_sequence=args.after_sequence if args.action == _Operation.TRY_FINALIZE else 0,
            )
            if page.state != ParentDeliveryState.READY:
                return {"kind": page.state.value}
            results: list[dict[str, object]] = [
                {
                    "kind": event.kind.value,
                    "call_id": event.call_id,
                    "sequence": event.sequence,
                    "payload": event.message.payload,
                }
                for event in page.questions
                if event.message is not None
            ]
            results.extend(_offer(offer, files=files, scope=scope) for offer in page.offers)
            result: dict[str, object] = {"results": results}
            if page.has_calls:
                result["has_calls"] = True
            if page.next_question_id is not None:
                result["next_question_id"] = page.next_question_id
            if len(page.offers) == 100:
                result["next_call_id"] = page.offers[-1].call_id
            return result
        case _Operation.CLOSE:
            service.close_parent(scope)
            return {"kind": "closed"}
        case _:
            return _operate_on_call(service, scope, args, files=files)


def _operate_on_call(
    service: AgentCallService, scope: ParentScope, args: AgentCallRuntimeRequest, *, files: AgentCallFiles | None = None
) -> dict[str, object]:
    """Query, wait, supplement and stop only the Call owned by this Parent."""
    call_id = args.call_id
    if call_id is None:
        raise InvalidAgentCallError("call_id_required")
    match args.action:
        case _Operation.QUERY:
            view = service.get_call(scope, call_id)
            page = service.read_events(scope, call_id, after_sequence=args.after_sequence)
            result: dict[str, object] = {
                "kind": "call",
                "call_id": view.call_id,
                "context_id": view.context_id,
                "status": view.status.value,
                "input": view.input_data,
                "output": view.output_data,
                "reason": view.terminal_reason,
                "stop_requested": view.stop_requested_at is not None,
                "consumed": view.delivery_consumed_at is not None,
                "events": [_message(event) for event in page.items],
                "can_supplement": not page.closed,
                "next_sequence": page.next_sequence,
                "has_more": page.has_more,
            }
            if files is not None and (delivered := files.list_delivered(scope, call_id)):
                result["files"] = [item.visible_metadata() for item in delivered]
            if details := _status_details(view):
                result["status_details"] = details
            return result
        case _Operation.WAIT:
            delivery = service.peek_delivery(
                scope,
                call_id,
                after_sequence=args.after_sequence,
                seen_question_sequences=tuple(q.sequence for q in args.seen_questions if q.call_id == call_id),
            )
            if delivery.offer is not None:
                return _offer(delivery.offer, files=files, scope=scope)
            if delivery.consumed:
                return {"kind": "already_in_context", "call_id": call_id}
            result: dict[str, object] = {"kind": delivery.kind.value, "call_id": call_id}
            if delivery.message is not None:
                result.update({"sequence": delivery.sequence, "payload": delivery.message.payload})
            elif delivery.kind == DeliveryKind.ENDED:
                result.update(
                    status=delivery.status.value if delivery.status is not None else None,
                    reason=delivery.reason,
                    partial_events=_partial_progress(service, scope, call_id),
                )
            elif delivery.kind == DeliveryKind.PENDING:
                result["sequence"] = delivery.sequence
            return result
        case _Operation.SUPPLEMENT:
            if args.idempotency_key is None:
                raise InvalidAgentCallError("invalid_supplement")
            event = service.append_supplement(
                scope,
                call_id,
                args.idempotency_key,
                "Parent cannot provide the requested information."
                if args.unavailable and args.input is None
                else args.input,
                material_ids=args.material_ids,
                question_sequence=args.question_sequence,
                unavailable=args.unavailable,
                proactive=args.proactive,
            )
            return {"kind": "accepted", "call_id": call_id, "sequence": event.sequence}
        case _Operation.STOP:
            return {"kind": "stop_requested", "call_ids": service.request_stop(scope, call_id)}
        case _:
            raise InvalidAgentCallError("invalid_operation")


def _timestamp(value: datetime | None) -> str | None:
    """Serialize the database's UTC timestamp when the fact is known."""
    if value is None:
        return None
    utc_value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return utc_value.isoformat()


def _status_details(view: CallView) -> dict[str, str]:
    """Project only known independent lifecycle facts to the matched Parent."""
    facts = {
        "deadline_at": _timestamp(view.deadline_at),
        "wait_ended_at": _timestamp(view.wait_ended_at),
        "wait_ended_reason": view.wait_ended_reason,
        "stop_requested_at": _timestamp(view.stop_requested_at),
        "stop_requested_reason": view.stop_requested_reason,
        "cancel_dispatched_at": _timestamp(view.cancel_dispatched_at),
        "stop_confirmed_at": _timestamp(view.stop_confirmed_at),
        "stop_confirmed_source": view.stop_confirmed_source,
        "last_execution_state": view.last_execution_state,
    }
    return {name: value for name, value in facts.items() if value is not None}


def _partial_progress(service: AgentCallService, scope: ParentScope, call_id: str) -> list[dict[str, object]]:
    """Include the first bounded observed progress page without claiming a successful result."""
    return [
        _message(message)
        for message in service.read_events(scope, call_id).items
        if message.kind == MessageKind.PROGRESS
    ]


def _message(message: CallMessage) -> dict[str, object]:
    return {
        "sequence": message.sequence,
        "kind": message.kind.value,
        "payload": message.payload,
        **({"unavailable": True} if message.unavailable else {}),
        **({"question_sequence": message.question_sequence} if message.question_sequence is not None else {}),
        **({"material_ids": list(message.material_ids)} if message.material_ids else {}),
    }


def _offer(
    offer: ResultOffer, *, files: AgentCallFiles | None = None, scope: ParentScope | None = None
) -> dict[str, object]:
    result: dict[str, object] = {
        "key": offer.result.key,
        "status": offer.result.status.value,
        "output_data": offer.result.output_data,
        "reason": offer.result.reason,
    }
    if files is not None and scope is not None and (delivered := files.list_delivered(scope, offer.call_id)):
        result["files"] = [item.visible_metadata() for item in delivered]
    if offer.partial_events:
        result["partial_events"] = [_message(message) for message in offer.partial_events]
    return {
        "kind": "terminal",
        "call_id": offer.call_id,
        "delivery_token": offer.delivery_token,
        "result": result,
    }
