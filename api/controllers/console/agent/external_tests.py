"""Explicit Overview tests and temporary files; no remote work is submitted by Verify."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import Field
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, Gone, NotFound

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import ConsoleTargetPolicy, console_account_admission
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from machinery.context import RequestContext
from services.external_agents.io_contracts import (
    ExternalIOError,
    ExternalOutputType,
    FileBlob,
    JsonValue,
    OutputField,
    OutputFieldKind,
)
from services.external_agents.runtime_contracts import RuntimeError as ExternalRuntimeError
from services.external_agents.runtime_contracts import WaitPolicy
from services.external_agents.test_service import ExternalTestResult

from .external import _Payload, external_call, require_external_execution


class ExternalTestOutputField(_Payload):
    """Public six-type profile; internal JSON-schema aliases are not wire types."""

    name: str = Field(min_length=1, max_length=255)
    kind: ExternalOutputType
    required: bool = True
    children: tuple[ExternalTestOutputField, ...] = ()
    item: ExternalTestOutputField | None = None
    has_default: bool = False
    default: JsonValue = None

    def field(self) -> OutputField:
        return OutputField(
            name=self.name,
            kind=OutputFieldKind(self.kind.value),
            required=self.required,
            children=tuple(child.field() for child in self.children),
            item=self.item.field() if self.item else None,
            has_default=self.has_default,
            default=self.default,
        )


class ExternalTestPayload(_Payload):
    page_session_id: str = Field(min_length=1, max_length=128)
    expected_generation: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=255)
    task_text: str
    input_lease_ids: tuple[str, ...] = ()
    outputs: tuple[ExternalTestOutputField, ...] = (ExternalTestOutputField(name="text", kind="string"),)
    policy: WaitPolicy = WaitPolicy()


class ExternalPasteLinkPayload(_Payload):
    page_session_id: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=8192, repr=False)
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    media_type: str | None = Field(default=None, min_length=1, max_length=255)


class ExternalTestPagePayload(_Payload):
    page_session_id: str = Field(min_length=1, max_length=128)


class ExternalTestStatisticsResponse(ResponseModel):
    elapsed_time: float | None = Field(description="Seconds from first dispatch through local end or current read time")
    total_tokens: int | None = Field(
        description=(
            "Sum of proven call-total tokens only when every dispatched attempt reports usage. "
            "Null means no complete proven total; it is not zero or a failed execution. "
            "Zero is a valid reported value. Trace steps are never summed. "
            "The default A2A profile has no standardized call-total usage proof."
        )
    )
    attempt_count: int = Field(ge=0, description="Number of actually dispatched attempts in this logical test")
    token_reporting_numerator: int = Field(ge=0, description="Dispatched attempts with a proven call-total token value")
    token_reporting_denominator: int = Field(ge=0, description="All dispatched attempts; zero means no dispatch yet")


class ExternalTestStatusResponse(ResponseModel):
    invocation_id: str
    state: str
    outputs: dict | None
    error_code: str | None
    error_message: str | None
    metadata: dict
    statistics: ExternalTestStatisticsResponse


class ExternalTestFileResponse(ResponseModel):
    lease_id: str
    file_id: str
    filename: str
    media_type: str
    size: int
    expires_at: datetime
    url: str
    url_expires_at: datetime


class ExternalTestFileAccessQuery(_Payload):
    page_session_id: str = Field(min_length=1, max_length=128)
    expected_generation: int = Field(ge=1)


class ExternalTestFileAccessResponse(ResponseModel):
    file_id: str
    url: str
    url_expires_at: datetime


class ExternalTestCancelResponse(ResponseModel):
    result: Literal["requested"]


class ExternalTestLeaveResponse(ResponseModel):
    result: Literal["success"]


class ExternalAgentCapabilitiesQuery(_Payload):
    agent_id: UUID | None = Field(
        default=None, description="Optional visible Agent ID for its effective default input formats"
    )


class ExternalInputFileTypeResponse(ResponseModel):
    media_type: str
    extensions: tuple[str, ...] = Field(
        description="Common lowercase filename suffixes including dots; MIME/ownership/size checks remain authoritative"
    )


class ExternalAgentCapabilitiesResponse(ResponseModel):
    enabled: bool
    protocol: str
    transport: str
    authentication: tuple[str, ...]
    input_file_modes: tuple[str, ...]
    input_file_types: tuple[ExternalInputFileTypeResponse, ...] = Field(
        description=(
            "Finite Dify input types; when agent_id is supplied, intersected with saved Agent defaults, never Skills"
        )
    )
    limits: dict


register_schema_models(
    console_ns,
    ExternalTestPayload,
    ExternalPasteLinkPayload,
    ExternalTestPagePayload,
    ExternalTestFileAccessQuery,
    ExternalAgentCapabilitiesQuery,
)
register_response_schema_models(
    console_ns,
    ExternalTestStatusResponse,
    ExternalTestFileResponse,
    ExternalTestFileAccessResponse,
    ExternalTestCancelResponse,
    ExternalTestLeaveResponse,
    ExternalAgentCapabilitiesResponse,
)


def _call[T](operation: Callable[[], T]) -> T:
    try:
        return external_call(operation)
    except ExternalRuntimeError as error:
        if error.code in {"permission_denied", "execution_unavailable"}:
            raise Forbidden(str(error)) from None
        if error.code in {"invocation_not_found", "agent_not_found"}:
            raise NotFound(str(error)) from None
        if error.code in {"data_expired", "test_expired", "parent_deleted"}:
            raise Gone(str(error)) from None
        raise Conflict(str(error)) from None
    except ExternalIOError as error:
        raise BadRequest(str(error)) from None


def _result_response(context: RequestContext, agent_id: str, result: ExternalTestResult) -> dict:
    """Project ephemeral live file URLs without persisting them or losing statistics."""
    payload = asdict(result)
    payload["outputs"] = _call(
        lambda: application_services().external_agents.test_file_access.project_outputs(
            context, agent_id=agent_id, invocation_id=result.invocation_id, outputs=result.outputs
        )
    )
    return dump_response(ExternalTestStatusResponse, payload)


@console_ns.route("/external-agents/capabilities")
class ExternalAgentCapabilitiesApi(Resource):
    @console_ns.doc(params=query_params_from_model(ExternalAgentCapabilitiesQuery))
    @console_ns.response(
        200, "Authenticated effective profile", console_ns.models[ExternalAgentCapabilitiesResponse.__name__]
    )
    @console_account_admission()
    def get(self, context: RequestContext):
        query = ExternalAgentCapabilitiesQuery.model_validate(request.args.to_dict(flat=True))
        result = _call(
            lambda: application_services().external_agents.capabilities_for(
                context, agent_id=str(query.agent_id) if query.agent_id is not None else None
            )
        )
        return dump_response(ExternalAgentCapabilitiesResponse, result)


@console_ns.route("/external-agents/<uuid:agent_id>/tests")
class ExternalAgentTestApi(Resource):
    @console_ns.expect(console_ns.models[ExternalTestPayload.__name__])
    @console_ns.response(
        202, "Accepted explicit saved-configuration test", console_ns.models[ExternalTestStatusResponse.__name__]
    )
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def post(self, context: RequestContext, agent_id: UUID):
        require_external_execution()
        payload = ExternalTestPayload.model_validate(request.get_json())
        services = application_services().external_agents
        value = _call(
            lambda: services.tests.start(
                context,
                agent_id=str(agent_id),
                **payload.model_dump(exclude={"outputs", "policy"}),
                outputs=tuple(output.field() for output in payload.outputs),
                policy=payload.policy,
            )
        )
        services.enqueue()
        result = _call(lambda: services.tests.result(context, agent_id=str(agent_id), invocation_id=value.id))
        return _result_response(context, str(agent_id), result), 202


@console_ns.route("/external-agents/<uuid:agent_id>/tests/<uuid:invocation_id>")
class ExternalAgentTestResultApi(Resource):
    @console_ns.response(200, "Current test result", console_ns.models[ExternalTestStatusResponse.__name__])
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def get(self, context: RequestContext, agent_id: UUID, invocation_id: UUID):
        result = _call(
            lambda: application_services().external_agents.tests.result(
                context, agent_id=str(agent_id), invocation_id=str(invocation_id)
            )
        )
        return _result_response(context, str(agent_id), result)


@console_ns.route("/external-agents/<uuid:agent_id>/tests/<uuid:invocation_id>/cancel")
class ExternalAgentTestCancelApi(Resource):
    @console_ns.response(202, "Cancellation requested", console_ns.models[ExternalTestCancelResponse.__name__])
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def post(self, context: RequestContext, agent_id: UUID, invocation_id: UUID):
        services = application_services().external_agents
        _call(lambda: services.tests.cancel(context, agent_id=str(agent_id), invocation_id=str(invocation_id)))
        services.enqueue()
        return dump_response(ExternalTestCancelResponse, {"result": "requested"}), 202


@console_ns.route("/external-agents/<uuid:agent_id>/test-files")
class ExternalAgentTestFileApi(Resource):
    @console_ns.doc(
        consumes=["multipart/form-data"],
        params={
            "file": {"in": "formData", "type": "file", "required": True, "description": "One explicit Test input file"},
            "page_session_id": {
                "in": "formData",
                "type": "string",
                "required": True,
                "minLength": 1,
                "maxLength": 128,
                "description": "The current Test page session",
            },
        },
    )
    @console_ns.response(201, "Temporary owned test input", console_ns.models[ExternalTestFileResponse.__name__])
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def post(self, context: RequestContext, agent_id: UUID):
        require_external_execution()
        if len(request.files) != 1 or "file" not in request.files:
            raise BadRequest("Exactly one file is required.")
        upload = request.files["file"]
        services = application_services().external_agents
        # Read at most the effective per-file cap plus one; never read unbounded request bodies.
        maximum = min(
            max(services.file_limits.max_document_bytes, services.file_limits.max_image_bytes),
            services.file_limits.max_total_bytes,
        )
        blob = FileBlob(
            filename=upload.filename or "", media_type=upload.mimetype, data=upload.stream.read(maximum + 1)
        )
        result = _call(
            lambda: services.tests.upload(
                context, agent_id=str(agent_id), page_session_id=request.form.get("page_session_id", ""), blob=blob
            )
        )
        link = _call(
            lambda: services.test_file_access.input_url(
                context,
                agent_id=str(agent_id),
                page_session_id=request.form.get("page_session_id", ""),
                expected_generation=None,
                lease_id=result.lease_id,
            )
        )
        return dump_response(
            ExternalTestFileResponse, {**asdict(result), "url": link.url, "url_expires_at": link.url_expires_at}
        ), 201


@console_ns.route("/external-agents/<uuid:agent_id>/test-files/paste-link")
class ExternalAgentTestPasteLinkApi(Resource):
    @console_ns.expect(console_ns.models[ExternalPasteLinkPayload.__name__])
    @console_ns.response(201, "Fetched owned temporary copy", console_ns.models[ExternalTestFileResponse.__name__])
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def post(self, context: RequestContext, agent_id: UUID):
        require_external_execution()
        payload = ExternalPasteLinkPayload.model_validate(request.get_json())
        result = _call(
            lambda: application_services().external_agents.tests.paste_link(
                context, agent_id=str(agent_id), **payload.model_dump()
            )
        )
        link = _call(
            lambda: application_services().external_agents.test_file_access.input_url(
                context,
                agent_id=str(agent_id),
                page_session_id=payload.page_session_id,
                expected_generation=None,
                lease_id=result.lease_id,
            )
        )
        return dump_response(
            ExternalTestFileResponse, {**asdict(result), "url": link.url, "url_expires_at": link.url_expires_at}
        ), 201


@console_ns.route("/external-agents/<uuid:agent_id>/test-files/<uuid:lease_id>/access")
class ExternalAgentTestInputFileAccessApi(Resource):
    @console_ns.doc(params=query_params_from_model(ExternalTestFileAccessQuery))
    @console_ns.response(
        200, "Fresh scoped URL for a live owned Test input", console_ns.models[ExternalTestFileAccessResponse.__name__]
    )
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def get(self, context: RequestContext, agent_id: UUID, lease_id: UUID):
        """Refresh from the exact input lease and current page/generation, never just file ID."""
        query = ExternalTestFileAccessQuery.model_validate(request.args.to_dict(flat=True))
        link = _call(
            lambda: application_services().external_agents.test_file_access.input_url(
                context, agent_id=str(agent_id), lease_id=str(lease_id), **query.model_dump()
            )
        )
        return dump_response(ExternalTestFileAccessResponse, asdict(link))


@console_ns.route("/external-agents/<uuid:agent_id>/tests/<uuid:invocation_id>/files/<uuid:file_id>/access")
class ExternalAgentTestOutputFileAccessApi(Resource):
    @console_ns.doc(params=query_params_from_model(ExternalTestFileAccessQuery))
    @console_ns.response(
        200,
        "Fresh scoped URL for this exact published Test output",
        console_ns.models[ExternalTestFileAccessResponse.__name__],
    )
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def get(self, context: RequestContext, agent_id: UUID, invocation_id: UUID, file_id: UUID):
        """Refresh only an owned current result's live committed published file."""
        query = ExternalTestFileAccessQuery.model_validate(request.args.to_dict(flat=True))
        link = _call(
            lambda: application_services().external_agents.test_file_access.output_url(
                context,
                agent_id=str(agent_id),
                invocation_id=str(invocation_id),
                file_id=str(file_id),
                **query.model_dump(),
            )
        )
        return dump_response(ExternalTestFileAccessResponse, asdict(link))


@console_ns.route("/external-agents/<uuid:agent_id>/test-files/<uuid:lease_id>")
class ExternalAgentTestFileReleaseApi(Resource):
    @console_ns.response(204, "Owned unsubmitted input cleared; admitted input remains intact")
    @console_account_admission(target_policy=ConsoleTargetPolicy.EXTERNAL_AGENT)
    def delete(self, context: RequestContext, agent_id: UUID, lease_id: UUID):
        _call(
            lambda: application_services().external_agents.tests.release_file(
                context,
                agent_id=str(agent_id),
                lease_id=str(lease_id),
            )
        )
        application_services().external_agents.enqueue()
        return "", 204


@console_ns.route("/external-agent-tests/leave-page")
class ExternalAgentTestLeaveApi(Resource):
    @console_ns.expect(console_ns.models[ExternalTestPagePayload.__name__])
    @console_ns.response(202, "Test page left", console_ns.models[ExternalTestLeaveResponse.__name__])
    @console_account_admission()
    def post(self, context: RequestContext):
        payload = ExternalTestPagePayload.model_validate(request.get_json())
        application_services().external_agents.retention.leave_test_page(
            tenant_id=context.active_workspace_id,
            actor_id=context.account_id,
            page_session_id=payload.page_session_id,
            now=datetime.now(UTC),
        )
        return dump_response(ExternalTestLeaveResponse, {"result": "success"}), 202
