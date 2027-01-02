"""Download only an immutable skill archive captured for one active temporary attempt."""

import hmac
from typing import ClassVar
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from werkzeug.exceptions import BadRequest, NotFound

from adapters.agent_call_temporary_plan import open_temporary_configuration
from configs import dify_config
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import agent_inner_api_only
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from models.agent_config_entities import validate_config_skill_name
from services.agent.config_service import AgentConfigServiceError
from services.agent_calls.contracts import AgentCallError, CallStatus, TargetKind


class TemporarySkillDownloadRequest(BaseModel):
    """The Sandbox chooses a name, never a tenant, archive, config version or run."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", hide_input_in_errors=True)

    call_id: UUID
    dispatch_token: UUID = Field(repr=False)
    run_id: UUID
    name: str

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return validate_config_skill_name(value)


class TemporarySkillDownloadResponse(ResponseModel):
    filename: str
    mime_type: str
    size: int
    download_uri: str = Field(repr=False)


register_schema_models(inner_api_ns, TemporarySkillDownloadRequest)
register_response_schema_models(inner_api_ns, TemporarySkillDownloadResponse)


@inner_api_ns.route("/agent-call/temporary-skill-download")
class TemporarySkillDownloadApi(Resource):
    @inner_api_ns.expect(inner_api_ns.models[TemporarySkillDownloadRequest.__name__])
    @inner_api_ns.response(200, "Captured skill archive", inner_api_ns.models[TemporarySkillDownloadResponse.__name__])
    @agent_inner_api_only
    def post(self) -> dict[str, int | str]:
        """Resolve private authority, then sign exactly the captured tenant-owned ToolFile."""
        try:
            args = TemporarySkillDownloadRequest.model_validate(inner_api_ns.payload)
        except ValidationError:
            raise BadRequest("Invalid temporary skill request.") from None
        services = application_services()
        call_id, token = str(args.call_id), str(args.dispatch_token)
        work = services.native_call_work.get_native_work(call_id)
        if (
            work is None
            or work.status != CallStatus.RUNNING
            or work.dispatch_token is None
            or not hmac.compare_digest(work.dispatch_token, token)
        ):
            raise NotFound()
        try:
            attempt = services.agent_calls.get_dispatch(work.scope, call_id, token)
            if (
                attempt.execution_ref is None
                or UUID(attempt.execution_ref) != args.run_id
                or attempt.permit.target.kind != TargetKind.TEMPORARY
                or attempt.temporary_configuration is None
            ):
                raise NotFound()
            page = services.agent_calls.read_supplements(work.scope, call_id, token, limit=1)
            if page.closed:
                raise NotFound()
            plan = open_temporary_configuration(
                attempt.temporary_configuration,
                secret=dify_config.SECRET_KEY.encode(),
                tenant_id=work.scope.tenant_id,
                source_run_id=attempt.permit.snapshot_id,
            )
            matches = [skill for skill in plan.skills if skill.name == args.name]
            if len(matches) != 1:
                raise NotFound()
            download = services.agent_apps.config_assets.request_captured_skill_download(
                tenant_id=work.scope.tenant_id, archive_id=matches[0].archive_id, name=args.name
            )
        except (AgentCallError, AgentConfigServiceError, ValidationError, ValueError):
            raise NotFound() from None
        return dump_response(TemporarySkillDownloadResponse, download)
