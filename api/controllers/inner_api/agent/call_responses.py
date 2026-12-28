"""Private Parent and child wire contracts. A delivery token is only returned with a terminal offer."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, RootModel

from fields.base import ResponseModel
from services.agent_calls.contracts import (
    CallStatus,
    InvalidAgentCallError,
    MessageKind,
    OutputFormat,
    ParentDeliveryState,
    TargetKind,
)
from services.agent_calls.files import Attachment


class RuntimeFileResponse(ResponseModel):
    """The public portion of a file. The internal storage ID never crosses this boundary."""

    reference: str
    name: str
    mime_type: str
    size: int
    source_url: str | None


class OperationErrorResponse(ResponseModel):
    kind: Literal["error"]
    reason: str


class ClosedMailboxResponse(ResponseModel):
    kind: Literal["closed"]


class ReviewInputsResponse(ResponseModel):
    kind: Literal["review"]


class SettlingCallsResponse(ResponseModel):
    kind: Literal["settling"]


class SealedInputsResponse(ResponseModel):
    kind: Literal["sealed"]


type SubmissionDecision = ClosedMailboxResponse | ReviewInputsResponse | SettlingCallsResponse | SealedInputsResponse


def submission_decision(state: ParentDeliveryState) -> SubmissionDecision:
    """Map a non-ready state to exactly one decision. READY requires an actual delivery page."""
    match state:
        case ParentDeliveryState.CLOSED:
            return ClosedMailboxResponse(kind="closed")
        case ParentDeliveryState.REVIEW:
            return ReviewInputsResponse(kind="review")
        case ParentDeliveryState.SETTLING:
            return SettlingCallsResponse(kind="settling")
        case ParentDeliveryState.SEALED:
            return SealedInputsResponse(kind="sealed")
        case ParentDeliveryState.READY:
            raise InvalidAgentCallError("invalid_delivery")


class CallAcceptedResponse(ResponseModel):
    kind: Literal["accepted"]
    call_id: str
    context_id: str | None
    target_id: str
    target_kind: TargetKind


class SupplementAcceptedResponse(ResponseModel):
    kind: Literal["accepted"]
    call_id: str
    sequence: int


class StopRequestedResponse(ResponseModel):
    kind: Literal["stop_requested"]
    call_ids: tuple[str, ...]


class CallMessageResponse(ResponseModel):
    sequence: int
    kind: MessageKind
    payload: JsonValue
    unavailable: bool = Field(default=False, exclude_if=lambda value: not value)
    question_sequence: int | None = Field(default=None, exclude_if=lambda value: value is None)
    material_ids: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)


class CallStatusFactsResponse(ResponseModel):
    """Only observed facts are serialized. A stop request alone cannot imply confirmation."""

    deadline_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    wait_ended_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    wait_ended_reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    stop_requested_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    stop_requested_reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    cancel_dispatched_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    stop_confirmed_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    stop_confirmed_source: str | None = Field(default=None, exclude_if=lambda value: value is None)
    last_execution_state: str | None = Field(default=None, exclude_if=lambda value: value is None)


class CallQueryResponse(ResponseModel):
    kind: Literal["call"]
    call_id: str
    context_id: str | None
    status: CallStatus
    input: JsonValue
    output: JsonValue
    reason: str | None
    stop_requested: bool
    consumed: bool
    events: list[CallMessageResponse]
    can_supplement: bool
    next_sequence: int
    has_more: bool
    files: list[RuntimeFileResponse] = Field(default_factory=list, exclude_if=lambda value: not value)
    status_details: CallStatusFactsResponse | None = Field(default=None, exclude_if=lambda value: value is None)


class CallResultResponse(ResponseModel):
    key: str
    status: CallStatus
    output_data: JsonValue
    reason: str | None
    files: list[RuntimeFileResponse] = Field(default_factory=list, exclude_if=lambda value: not value)
    partial_events: list[CallMessageResponse] = Field(default_factory=list, exclude_if=lambda value: not value)


class CallOfferResponse(ResponseModel):
    kind: Literal["terminal"]
    call_id: str
    delivery_token: str = Field(repr=False)
    result: CallResultResponse


class ActionableCallResponse(ResponseModel):
    kind: Literal["actionable"]
    call_id: str
    sequence: int
    payload: JsonValue


class PendingCallResponse(ResponseModel):
    kind: Literal["pending"]
    call_id: str
    sequence: int


class DeliveredCallResponse(ResponseModel):
    kind: Literal["already_in_context"]
    call_id: str


class ClosedCallResponse(ResponseModel):
    kind: Literal["closed"]
    call_id: str


class EndedCallResponse(ResponseModel):
    kind: Literal["ended"]
    call_id: str
    status: CallStatus | None
    reason: str | None
    partial_events: list[CallMessageResponse]


type CallUpdate = Annotated[ActionableCallResponse | CallOfferResponse, Field(discriminator="kind")]


class CallDeliveryPageResponse(ResponseModel):
    """The original READY wire shape has results and optional cursors, without a kind field."""

    results: list[CallUpdate]
    has_calls: bool = Field(default=False, exclude_if=lambda value: not value)
    next_call_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    next_question_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


type SingleCallResponse = Annotated[
    CallQueryResponse
    | ActionableCallResponse
    | CallOfferResponse
    | PendingCallResponse
    | DeliveredCallResponse
    | ClosedCallResponse
    | EndedCallResponse
    | SupplementAcceptedResponse
    | StopRequestedResponse,
    Field(discriminator="kind"),
]
# Start and supplement both return "accepted" but have different field sets.
type ParentOperationResponse = CallAcceptedResponse | CallDeliveryPageResponse | SubmissionDecision | SingleCallResponse


class AgentCallRuntimeResponse(RootModel[ParentOperationResponse | OperationErrorResponse]):
    """The outer union includes the untagged delivery page."""


class ChildPendingResponse(ResponseModel):
    kind: Literal["pending"]


class ChildExpiredResponse(ResponseModel):
    kind: Literal["expired"]


class ChildQuestionAcceptedResponse(ResponseModel):
    kind: Literal["accepted"]
    sequence: int
    output_format: OutputFormat | None = Field(default=None, exclude_if=lambda value: value is None)


class ChildPublishedResponse(ResponseModel):
    kind: Literal["published"]
    file: RuntimeFileResponse


class ChildSupplementResponse(ResponseModel):
    sequence: int
    payload: JsonValue
    question_sequence: int | None = Field(default=None, exclude_if=lambda value: value is None)
    unavailable: bool = Field(default=False, exclude_if=lambda value: not value)
    material_ids: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    # None means none requested; [] means all requested grants were unavailable.
    materials: list[Attachment] | None = Field(default=None, exclude_if=lambda value: value is None)
    material_status: Literal["material_unavailable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ChildReadyResponse(ResponseModel):
    kind: Literal["ready"]
    messages: list[ChildSupplementResponse]
    next_sequence: int
    has_more: bool


type ChildOperationResponse = Annotated[
    ChildPendingResponse
    | SubmissionDecision
    | ChildExpiredResponse
    | ChildQuestionAcceptedResponse
    | ChildPublishedResponse
    | ChildReadyResponse
    | OperationErrorResponse,
    Field(discriminator="kind"),
]


class NativeChildRuntimeResponse(RootModel[ChildOperationResponse]):
    """Input sealing returns only the original Parent delivery decision."""
