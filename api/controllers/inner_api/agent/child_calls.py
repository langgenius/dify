"""Deliver questions and supplements for the exact admitted Native child run."""

import hmac
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from werkzeug.exceptions import BadRequest, NotFound

from adapters.agent_call_files import AgentCallFiles
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.agent.call_responses import (
    ChildExpiredResponse,
    ChildOperationResponse,
    ChildPendingResponse,
    ChildPublishedResponse,
    ChildQuestionAcceptedResponse,
    ChildReadyResponse,
    ChildSupplementResponse,
    ClosedMailboxResponse,
    NativeChildRuntimeResponse,
    OperationErrorResponse,
    RuntimeFileResponse,
    submission_decision,
)
from controllers.inner_api.wraps import agent_inner_api_only
from extensions.ext_application_services import ApplicationServices, application_services
from services.agent_calls.contracts import AgentCallError, CallMessage, CallStatus, MessageKind, ParentScope
from services.agent_calls.files import Attachment, CallFileError, CallFileSlot, CallFileVariableType, RunFileOwner
from services.agent_calls.service import AgentCallService


class _Action(StrEnum):
    READ = "read"
    TRY_FINALIZE = "try_finalize"
    REQUEST_INPUT = "request_input"
    EXPIRE_INPUT = "expire_input"
    PUBLISH_ARTIFACT = "publish_artifact"


class NativeChildRuntimeRequest(BaseModel):
    """The original dispatch credential and actual native identity authorize the mailbox."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    call_id: UUID
    run_id: UUID
    dispatch_token: UUID = Field(repr=False)
    action: _Action
    after_sequence: int = Field(default=0, ge=0)
    message_key: str | None = Field(default=None, max_length=255)
    question: str | None = Field(default=None, max_length=2048)
    question_sequence: int | None = Field(default=None, strict=True, gt=0)
    completed_work: str = Field(default="", max_length=4096)
    artifacts: list[JsonValue] = Field(default_factory=list, max_length=100)
    reference: str | None = Field(default=None, max_length=512)
    variable_name: str | None = None
    variable_type: CallFileVariableType | None = None
    variable_index: int | None = Field(default=None, strict=True, ge=0, le=9999)

    def file_slot(self) -> CallFileSlot | None:
        """Validate named output positions only for file handoffs. Omitted fields keep legacy deliveries unnamed."""
        fields = self.model_dump(include=set(CallFileSlot.model_fields), exclude_none=True)
        if not fields:
            return None
        if self.action != _Action.PUBLISH_ARTIFACT:
            raise BadRequest("File variables require a file handoff.")
        return CallFileSlot.model_validate(fields)


register_schema_models(inner_api_ns, NativeChildRuntimeRequest)
register_response_schema_models(inner_api_ns, NativeChildRuntimeResponse)


@inner_api_ns.route("/agent-call/child-runtime")
class NativeChildRuntimeApi(Resource):
    @inner_api_ns.expect(inner_api_ns.models[NativeChildRuntimeRequest.__name__])
    @inner_api_ns.response(200, "Native child mailbox", inner_api_ns.models[NativeChildRuntimeResponse.__name__])
    @agent_inner_api_only
    def post(self) -> dict[str, object]:
        """Bind the request to the original native dispatch before accessing its questions, replies or files."""
        try:
            args = NativeChildRuntimeRequest.model_validate(inner_api_ns.payload)
            slot = args.file_slot()
        except ValidationError:
            raise BadRequest("Invalid Native child operation.") from None
        return _operate_child(application_services(), args, slot).model_dump(mode="json")


def _operate_child(
    services: ApplicationServices, args: NativeChildRuntimeRequest, slot: CallFileSlot | None
) -> ChildOperationResponse:
    """Reject mismatched dispatch identity before access and expose only the selected operation result."""
    call_id, dispatch_token = str(args.call_id), str(args.dispatch_token)
    work = services.native_call_work.get_native_work(call_id)
    if not work or not work.dispatch_token or not hmac.compare_digest(work.dispatch_token, dispatch_token):
        raise NotFound()
    if work.execution_ref is None:
        awaiting_binding = work.status in (CallStatus.DISPATCHING, CallStatus.OUTCOME_UNKNOWN)
        return ChildPendingResponse(kind="pending") if awaiting_binding else ClosedMailboxResponse(kind="closed")
    try:
        matches = UUID(work.execution_ref) == args.run_id
    except ValueError:
        matches = False
    if not matches:
        raise NotFound()
    try:
        if args.action == _Action.REQUEST_INPUT:
            return _record_question(services.agent_calls, work.scope, args)
        if work.status not in (CallStatus.RUNNING, CallStatus.OUTCOME_UNKNOWN):
            return ClosedMailboxResponse(kind="closed")
        if args.action == _Action.TRY_FINALIZE:
            decision = services.agent_calls.seal_child_input(
                work.scope, call_id, dispatch_token, after_sequence=args.after_sequence
            )
            return submission_decision(decision)
        if args.action == _Action.EXPIRE_INPUT:
            if args.question_sequence is None:
                raise BadRequest("A Native child expiry requires its question sequence.")
            expired, page = services.agent_calls.expire_child_input(
                work.scope,
                call_id,
                dispatch_token,
                question_sequence=args.question_sequence,
                after_sequence=args.after_sequence,
            )
            if expired:
                return ChildExpiredResponse(kind="expired")
        else:
            page = services.agent_calls.read_supplements(
                work.scope, call_id, dispatch_token, after_sequence=args.after_sequence
            )
        if page.closed:
            return ClosedMailboxResponse(kind="closed")
        if args.action == _Action.PUBLISH_ARTIFACT:
            if args.reference is None:
                raise BadRequest("A child file requires its stored reference.")
            owner = RunFileOwner(work.scope, str(args.run_id), call_id)
            file = (
                services.agent_call_files.publish_child(owner, args.reference)
                if slot is None
                else services.agent_call_files.publish_child(owner, args.reference, slot=slot)
            )
            return ChildPublishedResponse(kind="published", file=RuntimeFileResponse.model_validate(file))
    except CallFileError as exc:
        return OperationErrorResponse(kind="error", reason=str(exc))
    except AgentCallError:
        return ClosedMailboxResponse(kind="closed")
    owner = RunFileOwner(work.scope, str(args.run_id), call_id)
    return ChildReadyResponse(
        kind="ready",
        messages=[_supplement_message(services.agent_call_files, owner, message) for message in page.items],
        next_sequence=page.next_sequence,
        has_more=page.has_more,
    )


def _record_question(
    calls: AgentCallService, scope: ParentScope, args: NativeChildRuntimeRequest
) -> ClosedMailboxResponse | ChildQuestionAcceptedResponse:
    """Retain an authenticated late question in history but admit a wait only while its dispatch is live."""
    if not args.message_key or not args.question or not args.question.strip():
        raise BadRequest("A Native child question requires a stable key and nonempty text.")
    call_id, token = str(args.call_id), str(args.dispatch_token)
    payload: dict[str, JsonValue] = {"question": args.question, "artifacts": args.artifacts}
    if args.completed_work:
        payload["completed_work"] = args.completed_work
    message = calls.append_child_message(scope, call_id, token, args.message_key, MessageKind.NEEDS_INPUT, payload)
    # An immediate "unavailable" reply closes input but must still reach the original waiting child.
    if calls.read_supplements(
        scope, call_id, token, after_sequence=message.sequence, question_sequence=message.sequence
    ).closed:
        return ClosedMailboxResponse(kind="closed")
    return ChildQuestionAcceptedResponse(
        kind="accepted", sequence=message.sequence, output_format=calls.get_call(scope, call_id).output_format
    )


def _supplement_message(files: AgentCallFiles, owner: RunFileOwner, message: CallMessage) -> ChildSupplementResponse:
    """Keep answer metadata separate from arbitrary user content even if an attachment grant was revoked."""
    materials: list[Attachment] | None = None
    missing = False
    if message.material_ids:
        try:
            materials, missing = files.supplement_materials(owner, message.material_ids)
        except AgentCallError:
            materials, missing = [], True
    return ChildSupplementResponse(
        sequence=message.sequence,
        payload=message.payload,
        question_sequence=message.question_sequence,
        unavailable=message.unavailable,
        material_ids=message.material_ids,
        materials=materials,
        material_status="material_unavailable" if missing else None,
    )
