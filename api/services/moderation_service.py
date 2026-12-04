"""Reusable moderation checks for model invocation and app-level replacement rules.

``check`` applies strict rejection for model invocation. ``evaluate`` exposes the
backend verdict, including app replacement data, to the app pipeline. Every
flagged verdict remains flagged even when a backend requests overriding content;
only the app pipeline may apply that replacement. Backend failures propagate:
unavailable moderation must never imply approval.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel, ConfigDict

from machinery.context import AppRequestContext
from services.moderation_tracing import (
    FlaggedSegmentDiagnostic,
    ModerationOutcome,
    ModerationSpanAttributes,
    ModerationSpanName,
    get_moderation_tracer,
    serialize_flagged_segments,
    set_span_attributes,
)

type ModerationPhase = Literal["input", "output"]
type ModerationAction = Literal["direct_output", "overridden"]


class ModerationRule(BaseModel):
    """Validated backend selection using the existing moderation configuration format."""

    model_config = ConfigDict(frozen=True)

    type: Literal["keywords", "openai_moderation", "api"]
    config: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ModerationRequest:
    """Content and app-shaped fields supplied to one moderation backend.

    ``inputs=None`` identifies a generic text request. An app request supplies
    a mapping (possibly empty) and a query, preserving the legacy input contract.
    The service projects app inputs to string values before backend evaluation;
    non-text values remain private to the caller and survive input overrides.
    """

    text: str
    inputs: Mapping[str, Any] | None = None
    query: str = ""


@dataclass(frozen=True, slots=True)
class ModerationReplacement:
    """The app-level replacement semantics returned by a legacy moderation backend."""

    action: ModerationAction
    preset_response: str = ""
    inputs: Mapping[str, Any] = field(default_factory=dict)
    query: str = ""
    text: str = ""


@dataclass(frozen=True, slots=True)
class ModerationVerdict:
    flagged: bool
    message: str
    replacement: ModerationReplacement | None = None


class ModerationGateway(Protocol):
    """Evaluate content in the supplied tenant scope through an explicit credential boundary.

    App adapters use only the scoped tenant's extension or model credentials.
    Lookup, transport, and malformed-verdict failures propagate. No persistence
    transaction spans external I/O.
    """

    def check(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        request: ModerationRequest,
        phase: ModerationPhase,
    ) -> ModerationVerdict: ...


class ModerationSegmentChecker(Protocol):
    """Approve all independent text segments in an admitted scope, or raise without changing them."""

    def check_segments(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        segments: Iterable[str],
        phase: ModerationPhase,
    ) -> None: ...


def _flagged_evaluate_diagnostics(
    *,
    rule_type: str,
    request: ModerationRequest,
    verdict: ModerationVerdict,
) -> tuple[FlaggedSegmentDiagnostic, ...]:
    """Build diagnostic records for a flagged ``ModerationService.evaluate`` call."""
    replacement = verdict.replacement
    action = replacement.action if replacement is not None else None
    preset_response = (
        replacement.preset_response if replacement is not None and replacement.preset_response else verdict.message
    ) or None
    if request.inputs is None:
        return (
            FlaggedSegmentDiagnostic(
                text=request.text,
                source=rule_type,
                action=action,
                preset_response=preset_response,
            ),
        )
    parts = [f"{key}: {value}" for key, value in request.inputs.items() if isinstance(value, str) and value]
    if request.query:
        parts.append(f"query: {request.query}")
    combined = "\n".join(parts) if parts else request.query
    return (
        FlaggedSegmentDiagnostic(
            text=combined,
            source=rule_type,
            action=action,
            preset_response=preset_response,
        ),
    )


def moderation_phase_config(rule: ModerationRule, phase: ModerationPhase) -> Mapping[str, Any]:
    """Return a phase configuration only if its enablement is an explicit boolean."""
    key = f"{phase}s_config"
    config = rule.config.get(key)
    if not isinstance(config, Mapping) or not isinstance(config.get("enabled"), bool):
        raise ValueError(f"{key}.enabled must be a bool")
    return config


class ModerationError(Exception):
    """Base contract for terminal moderation failures, independent of model invocation and transport."""


class ModerationRejectedError(ModerationError):
    """The original content cannot be delivered, regardless of a backend's replacement action."""

    def __init__(
        self,
        phase: ModerationPhase,
        message: str,
        *,
        flagged_segment_indices: tuple[int, ...] = (),
        flagged_segments: tuple[FlaggedSegmentDiagnostic, ...] = (),
    ) -> None:
        """Preserve the rejected phase and expose the backend message without rejected content.

        ``flagged_segment_indices`` and ``flagged_segments`` carry internal tracing diagnostics
        only; ``str(error)`` never includes moderated content.
        """
        self.phase = phase
        self.flagged_segment_indices = flagged_segment_indices
        self.flagged_segments = flagged_segments
        super().__init__(message or f"Model {phase} was rejected by moderation.")


class ModerationService:
    def __init__(self, *, gateway: ModerationGateway) -> None:
        """Receive the configured backend gateway; construction performs no external I/O."""
        self._gateway = gateway

    def check(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        text: str,
        phase: ModerationPhase,
    ) -> None:
        """Check text in an admitted tenant/app scope without modifying it.

        Enabled checks return only after approval; flagged content raises
        ModerationRejectedError, and backend errors propagate unchanged. Disabled
        phases perform no external I/O. A missing tenant is never admitted.
        """
        verdict = self.evaluate(
            context,
            rule=rule,
            request=ModerationRequest(text=text),
            phase=phase,
        )
        if verdict.flagged:
            raise ModerationRejectedError(phase, verdict.message)

    def check_segments(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        segments: Iterable[str],
        phase: ModerationPhase,
    ) -> None:
        """Check independent segments in order, stopping at the first rejection or failure.

        Postconditions:
        - Returns ``None`` only when every segment is approved.
        - A rejection attaches the 0-based segment index and segment diagnostic when not already present.
        """
        for index, text in enumerate(segments):
            try:
                self.check(context, rule=rule, text=text, phase=phase)
            except ModerationRejectedError as error:
                if error.flagged_segment_indices and error.flagged_segments:
                    raise
                indices = error.flagged_segment_indices or (index,)
                diagnostics = error.flagged_segments or (
                    FlaggedSegmentDiagnostic(
                        text=text,
                        source=rule.type,
                        segment_index=index,
                        preset_response=str(error),
                    ),
                )
                raise ModerationRejectedError(
                    error.phase,
                    str(error),
                    flagged_segment_indices=indices,
                    flagged_segments=diagnostics,
                ) from error

    def evaluate(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        request: ModerationRequest,
        phase: ModerationPhase,
    ) -> ModerationVerdict:
        """Return a backend verdict, including app replacement data, without applying it.

        The gateway is called only for enabled phases. Missing tenant scope and
        invalid enablement fail closed. A flagged verdict remains flagged even
        when its backend requests overriding content. Input backends receive only
        string variables and the query, never files or other non-text values.
        Input overrides preserve the original non-text values without mutation.
        Emits a ``moderation.evaluate`` span with payload-free attributes for
        enabled phases.
        """
        if not context.tenant_id:
            raise ValueError("Moderation requires a tenant scope.")
        if not moderation_phase_config(rule, phase)["enabled"]:
            return ModerationVerdict(flagged=False, message="")
        backend_request = request
        if phase == "input" and request.inputs is not None:
            backend_request = replace(
                request, inputs={key: value for key, value in request.inputs.items() if isinstance(value, str)}
            )
        tracer = get_moderation_tracer()
        with tracer.start_as_current_span(
            ModerationSpanName.EVALUATE,
            kind=SpanKind.INTERNAL,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            set_span_attributes(
                span,
                {
                    ModerationSpanAttributes.TENANT_ID: context.tenant_id,
                    ModerationSpanAttributes.APP_ID: context.app_id or None,
                    ModerationSpanAttributes.RULE_TYPE: rule.type,
                    ModerationSpanAttributes.PHASE: phase,
                },
            )
            try:
                verdict = self._gateway.check(context, rule=rule, request=backend_request, phase=phase)
            except Exception as error:
                error_type = type(error).__name__
                set_span_attributes(
                    span,
                    {
                        ModerationSpanAttributes.OUTCOME: ModerationOutcome.ERROR,
                        ModerationSpanAttributes.ERROR_TYPE: error_type,
                    },
                )
                # Do not record raw gateway exception text on spans: third-party errors may carry secrets or payloads.
                span.set_status(Status(StatusCode.ERROR, error_type))
                raise
            replacement = verdict.replacement
            flagged_segments_json: str | None = None
            if verdict.flagged and span.is_recording():
                flagged_segments_json = serialize_flagged_segments(
                    _flagged_evaluate_diagnostics(
                        rule_type=rule.type,
                        request=backend_request,
                        verdict=verdict,
                    )
                )
            set_span_attributes(
                span,
                {
                    ModerationSpanAttributes.FLAGGED: verdict.flagged,
                    ModerationSpanAttributes.ACTION: replacement.action if replacement is not None else None,
                    ModerationSpanAttributes.FLAGGED_SEGMENTS: flagged_segments_json,
                    ModerationSpanAttributes.OUTCOME: (
                        ModerationOutcome.FLAGGED if verdict.flagged else ModerationOutcome.APPROVED
                    ),
                },
            )
            span.set_status(Status(StatusCode.OK))
        if (
            phase == "input"
            and request.inputs is not None
            and replacement is not None
            and replacement.action == "overridden"
        ):
            retained_inputs = {key: value for key, value in request.inputs.items() if not isinstance(value, str)}
            return replace(
                verdict,
                replacement=replace(replacement, inputs={**replacement.inputs, **retained_inputs}),
            )
        return verdict
