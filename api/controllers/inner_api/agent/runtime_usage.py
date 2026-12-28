"""Trusted ingestion for independently persisted E2B execution usage."""

from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.agent.errors import (
    SANDBOX_USAGE_INGEST_ERRORS,
    SANDBOX_USAGE_STATE_ERRORS,
    SandboxUsageInvalidRequestError,
    sandbox_usage_http_error,
)
from controllers.inner_api.wraps import agent_inner_api_only
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from services.agent.runtime_usage_store import SandboxUsageEvent
from services.errors.agent_inner import SandboxUsageError


class SandboxUsagePayload(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    events: list[SandboxUsageEvent] = Field(min_length=1, max_length=100)
    model_config = ConfigDict(extra="forbid")


class SandboxUsageQuery(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    model_config = ConfigDict(extra="forbid")


class SandboxUsageResponse(ResponseModel):
    accepted: int
    duplicates: int
    conflicts: int
    ignored: int


class SandboxUsageDiagnosticsResponse(ResponseModel):
    unresolved_events: int = 0
    conflict_events: int = 0
    open_executions: int = 0
    unattributed_executions: int = 0


class SandboxUsageStateResponse(ResponseModel):
    enabled: bool
    project_id: str
    started_at: str | None
    checkpoint_at: str | None
    full_scan_at: str | None
    diagnostics: SandboxUsageDiagnosticsResponse


register_schema_models(inner_api_ns, SandboxUsagePayload, SandboxUsageQuery)
register_response_schema_models(inner_api_ns, SandboxUsageResponse, SandboxUsageStateResponse)


@inner_api_ns.route("/agent/sandbox-usage/events")
class SandboxUsageEventsApi(Resource):
    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_sandbox_usage_events")
    @inner_api_ns.expect(inner_api_ns.models[SandboxUsagePayload.__name__])
    @inner_api_ns.response(HTTPStatus.OK, "Durably committed", inner_api_ns.models[SandboxUsageResponse.__name__])
    @error_responses(SandboxUsageInvalidRequestError, *SANDBOX_USAGE_INGEST_ERRORS)
    def post(self) -> dict[str, object]:
        """Accept a bounded batch from the trusted collector and acknowledge it after commit."""
        request.max_content_length = 1024 * 1024
        try:
            payload = SandboxUsagePayload.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise SandboxUsageInvalidRequestError() from exc

        try:
            result = application_services().agent_sandbox_usage.ingest(
                project_id=payload.project_id, events=payload.events
            )
        except SandboxUsageError as exc:
            raise sandbox_usage_http_error(exc) from exc
        return dump_response(SandboxUsageResponse, result)


@inner_api_ns.route("/agent/sandbox-usage/state")
class SandboxUsageStateApi(Resource):
    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_sandbox_usage_state", params=query_params_from_model(SandboxUsageQuery))
    @inner_api_ns.response(
        HTTPStatus.OK,
        "Persisted activation and completed scans",
        inner_api_ns.models[SandboxUsageStateResponse.__name__],
    )
    @error_responses(SandboxUsageInvalidRequestError, *SANDBOX_USAGE_STATE_ERRORS)
    def get(self) -> dict[str, object]:
        """Return a trusted collector's project state, initializing activation on the first enabled lookup."""
        try:
            query = SandboxUsageQuery.model_validate(request.args.to_dict(flat=True))
        except ValidationError as exc:
            raise SandboxUsageInvalidRequestError() from exc

        try:
            result = application_services().agent_sandbox_usage.get_state(project_id=query.project_id)
        except SandboxUsageError as exc:
            raise sandbox_usage_http_error(exc) from exc
        return dump_response(SandboxUsageStateResponse, result)
