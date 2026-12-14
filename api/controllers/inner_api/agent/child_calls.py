"""Deliver questions and supplements for the exact admitted Native child run."""

import hmac
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from werkzeug.exceptions import BadRequest, NotFound

from adapters.agent_call_files import AgentCallFiles
from controllers.common.schema import register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import agent_inner_api_only
from extensions.ext_application_services import application_services
from services.agent_calls.contracts import AgentCallError, CallMessage, CallStatus, MessageKind
from services.agent_calls.files import CallFileError, CallFileSlot, CallFileVariableType, RunFileOwner


class _Action(StrEnum):
    READ = "read"
    REQUEST_INPUT = "request_input"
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


@inner_api_ns.route("/agent-call/child-runtime")
class NativeChildRuntimeApi(Resource):
    @inner_api_ns.expect(inner_api_ns.models[NativeChildRuntimeRequest.__name__])
    @agent_inner_api_only
    def post(self) -> dict[str, object]:
        """Read supplements or publish a question or file from the actual child."""
        try:
            args = NativeChildRuntimeRequest.model_validate(inner_api_ns.payload)
            slot = args.file_slot()
        except ValidationError:
            raise BadRequest("Invalid Native child operation.") from None
        call_id, dispatch_token = str(args.call_id), str(args.dispatch_token)
        services = application_services()
        work = services.native_call_work.get_native_work(call_id)
        if not work or not work.dispatch_token or not hmac.compare_digest(work.dispatch_token, dispatch_token):
            raise NotFound()
        if work.execution_ref is None:
            awaiting_binding = work.status in (CallStatus.DISPATCHING, CallStatus.OUTCOME_UNKNOWN)
            return {"kind": "pending" if awaiting_binding else "closed"}
        try:
            matches = UUID(work.execution_ref) == args.run_id
        except ValueError:
            matches = False
        if not matches:
            raise NotFound()
        if work.status not in (CallStatus.RUNNING, CallStatus.OUTCOME_UNKNOWN):
            return {"kind": "closed"}
        try:
            page = services.agent_calls.read_supplements(
                work.scope, call_id, dispatch_token, after_sequence=args.after_sequence
            )
            if page.closed:
                return {"kind": "closed"}
            if args.action == _Action.PUBLISH_ARTIFACT:
                if args.reference is None:
                    raise BadRequest("A child file requires its stored reference.")
                owner = RunFileOwner(work.scope, str(args.run_id), call_id)
                file = (
                    services.agent_call_files.publish_child(owner, args.reference)
                    if slot is None
                    else services.agent_call_files.publish_child(owner, args.reference, slot=slot)
                )
                return {"kind": "published", "file": file.visible_metadata()}
            if args.action == _Action.REQUEST_INPUT:
                if not args.message_key or not args.question or not args.question.strip():
                    raise BadRequest("A Native child question requires a stable key and nonempty text.")
                message = services.agent_calls.append_child_message(
                    work.scope,
                    call_id,
                    dispatch_token,
                    args.message_key,
                    MessageKind.NEEDS_INPUT,
                    {"question": args.question, "artifacts": args.artifacts},
                )
                return {"kind": "accepted", "sequence": message.sequence}
        except CallFileError as exc:
            return {"kind": "error", "reason": str(exc)}
        except AgentCallError:
            return {"kind": "closed"}
        return {
            "kind": "ready",
            "messages": [
                _supplement_message(
                    services.agent_call_files, RunFileOwner(work.scope, str(args.run_id), call_id), message
                )
                for message in page.items
            ],
            "next_sequence": page.next_sequence,
            "has_more": page.has_more,
        }


def _supplement_message(files: AgentCallFiles, owner: RunFileOwner, message: CallMessage) -> dict[str, object]:
    """Deliver text even if a previously selected attachment no longer has a readable grant."""
    response: dict[str, object] = {"sequence": message.sequence, "payload": message.payload}
    if message.material_ids:
        response["material_ids"] = list(message.material_ids)
        try:
            materials, missing = files.supplement_materials(owner, message.material_ids)
            response["materials"] = materials
            if missing:
                response["material_status"] = "material_unavailable"
        except AgentCallError:
            response.update(materials=[], material_status="material_unavailable")
    return response
