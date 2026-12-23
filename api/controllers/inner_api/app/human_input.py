"""Enterprise-authenticated AppDeploy form lifecycle (D1–D4)."""

from enum import StrEnum
from typing import Literal, NoReturn
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel, ValidationError
from werkzeug.exceptions import BadRequest, InternalServerError, NotFound

from controllers.common.human_input_v2_errors import (
    HumanInputV2AlreadySubmittedError,
    HumanInputV2ExpiredError,
    HumanInputV2InvalidInputError,
    HumanInputV2WorkflowNotActiveError,
    form_http_error,
)
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import enterprise_inner_api_only
from controllers.web.human_input_file_upload import InvalidUploadTokenForbiddenError
from controllers.web.human_input_form import HumanInputUploadTokenResponse
from core.db.session_factory import session_factory
from core.human_input_v2.shared.values import RunGateway
from core.workflow.nodes.human_input.entities import FormInputConfig, UserActionConfig
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input_v2.runtime import HumanInputDeliveryError
from extensions.ext_application_services import application_services
from factories.human_input_v2_form_presentation import build_form_presentation, build_service_api_form_presentation
from fields.base import ResponseModel
from fields.human_input_v2 import (
    HumanInputFormDefinitionResponse,
    ResolvedForm,
    build_resolved_form_response,
    build_service_api_form_definition,
)
from libs.external_api import error_responses
from libs.helper import dump_response, to_timestamp
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.enterprise.human_input_service import (
    AppDeployHumanInputService,
    PreparePayload,
    load_replay_deliveries,
    project_prepared,
    resolve_service_api_end_user_id,
)
from services.human_input_file_upload_service import InvalidUploadTokenError
from services.human_input_service import FormExpiredError, FormSubmittedError, InvalidFormDataError
from services.human_input_v2.file_upload_service import build_file_upload_service
from services.human_input_v2.form_service import recover_initiator_prepared_form
from services.human_input_v2.submission_service import (
    HumanInputFormError,
    HumanInputFormErrorCode,
    HumanInputSubmissionService,
    ServiceAPIFormActor,
    WebAppFormActor,
)
from services.message_extra_content_service import _restore_v2_content
from services.system_feature_service import SystemFeatureService


class FormCaller(StrEnum):
    WEB_APP = "web_app"
    SERVICE_API = "service_api"


class FormQuery(BaseModel):
    caller: FormCaller
    end_user_id: str = ""


class SubmitPayload(FormQuery):
    action: str
    inputs: dict[str, JsonValue]


class FormStatusRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    form_id: UUID
    tenant_id: UUID
    app_id: UUID
    workflow_run_id: UUID


class BatchFormStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    forms: list[FormStatusRef] = Field(min_length=1, max_length=500)


class BatchFormStatusResponse(ResponseModel):
    statuses: dict[str, HumanInputFormStatus]


class ExpireHumanInputFormsPayload(BaseModel):
    """The run in the path selects the forms; the body carries no fields."""

    model_config = ConfigDict(extra="forbid")


class ExpireHumanInputFormsResponse(ResponseModel):
    pass


class PreparedHumanInputFormResponse(ResponseModel):
    status: HumanInputFormStatus
    form_id: str
    global_timeout_deadline: int
    session_id: str
    form_token: str | None
    event: dict[str, JsonValue] | None
    outputs: dict[str, JsonValue]
    output_segments: dict[str, JsonValue]
    edge_source_handle: str | None
    node_title: str
    expire_reason: str | None


class HumanInputFormReplayResponse(ResponseModel):
    form_id: str
    node_id: str
    status: HumanInputFormStatus
    form_version: str
    event: dict[str, JsonValue] | None
    extra_content: dict[str, JsonValue]


class HumanInputFormReplayListResponse(ResponseModel):
    data: list[HumanInputFormReplayResponse]


class WebAppHumanInputFormV2Response(ResponseModel):
    form_version: Literal["2"]
    resolved_form: ResolvedForm
    expiration_time: int


class WebAppHumanInputFormV1Response(ResponseModel):
    form_version: str
    form_content: str
    inputs: list[FormInputConfig]
    resolved_default_values: dict[str, str]
    user_actions: list[UserActionConfig]
    expiration_time: int


class EnterpriseHumanInputFormResponse(
    RootModel[HumanInputFormDefinitionResponse | WebAppHumanInputFormV2Response | WebAppHumanInputFormV1Response]
):
    """Service API callers get the public definition; Web App callers get the form for its version."""


class HumanInputSubmitResponse(ResponseModel):
    workflow_run_id: str


register_schema_models(
    inner_api_ns, PreparePayload, SubmitPayload, FormQuery, BatchFormStatusPayload, ExpireHumanInputFormsPayload
)
register_response_schema_models(
    inner_api_ns,
    BatchFormStatusResponse,
    ExpireHumanInputFormsResponse,
    PreparedHumanInputFormResponse,
    HumanInputFormReplayListResponse,
    HumanInputUploadTokenResponse,
    HumanInputSubmitResponse,
)
register_response_schema_model(inner_api_ns, EnterpriseHumanInputFormResponse)


def _tenant_id(app_id: str):
    """Translate an unknown application to the native opaque resource 404."""
    try:
        return AppDeployHumanInputService.tenant_id(app_id)
    except LookupError as error:
        raise NotFound("App not found") from error


def _require_enterprise() -> None:
    """Reject AppDeploy routes outside the Enterprise edition before accessing forms."""
    if not SystemFeatureService.can_deploy_apps():
        raise NotFound()


@inner_api_ns.route("/enterprise/human-input-forms:batchStatus")
class BatchHumanInputFormStatus(Resource):
    @enterprise_inner_api_only
    @inner_api_ns.expect(inner_api_ns.models[BatchFormStatusPayload.__name__])
    @inner_api_ns.response(200, "Persisted form statuses", inner_api_ns.models[BatchFormStatusResponse.__name__])
    def post(self):
        """Read only persisted statuses for exact Enterprise form owners; omitted IDs are unknown."""
        _require_enterprise()
        try:
            payload = BatchFormStatusPayload.model_validate(inner_api_ns.payload or {})
        except ValidationError as error:
            raise BadRequest(str(error)) from error
        references = [
            (str(ref.form_id), str(ref.tenant_id), str(ref.app_id), str(ref.workflow_run_id)) for ref in payload.forms
        ]
        if len({ref[0] for ref in references}) != len(references):
            raise BadRequest("Duplicate form IDs")
        with session_factory.create_session() as session:
            statuses = SQLAlchemyFormRepository.batch_enterprise_statuses(session, references)
        return dump_response(BatchFormStatusResponse, {"statuses": statuses})


@inner_api_ns.route("/enterprise/apps/<string:app_id>/workflow-runs/<string:workflow_run_id>/human-input-forms:prepare")
class PrepareHumanInputForm(Resource):
    @enterprise_inner_api_only
    @inner_api_ns.expect(inner_api_ns.models[PreparePayload.__name__])
    @inner_api_ns.response(200, "Prepared form", inner_api_ns.models[PreparedHumanInputFormResponse.__name__])
    def post(self, app_id: str, workflow_run_id: str):
        """Prepare the exact node execution; malformed requests have no accepted form."""
        _require_enterprise()
        try:
            return AppDeployHumanInputService().prepare(
                app_id,
                workflow_run_id,
                PreparePayload.model_validate(inner_api_ns.payload or {}),
                ensure_file_owner=application_services().file_grants.ensure_owner,
            )
        except LookupError as error:
            raise NotFound(str(error)) from error
        except (ValueError, HumanInputDeliveryError) as error:
            raise BadRequest(str(error)) from error


@inner_api_ns.route("/enterprise/apps/<string:app_id>/workflow-runs/<string:workflow_run_id>/human-input-forms")
class ListHumanInputForms(Resource):
    @enterprise_inner_api_only
    @inner_api_ns.response(
        200, "Enterprise forms of the run", inner_api_ns.models[HumanInputFormReplayListResponse.__name__]
    )
    def get(self, app_id: str, workflow_run_id: str):
        """Replay Enterprise forms; v1 visibility survives submission, never the grant."""
        _require_enterprise()
        tenant_id = _tenant_id(app_id)
        with session_factory.create_session() as session:
            forms = [
                form
                for form in SQLAlchemyFormRepository(session, tenant_id, app_id).get_run_forms(workflow_run_id)
                if form.run_gateway == "enterprise"
            ]
        by_form = load_replay_deliveries(tenant_id, forms)
        data = []
        for form in forms:
            deliveries = by_form.get(form.id, [])
            prepared = recover_initiator_prepared_form(form=form, deliveries=deliveries)
            projection = project_prepared(prepared, deliveries=deliveries)
            node_id = form.owner_ref["node_id"] if form.owner_ref else ""
            content = _restore_v2_content(prepared, workflow_run_id=workflow_run_id, node_id=node_id)
            definition = content.form_definition
            if definition is None:
                raise InternalServerError(f"Human input form {form.id} restored without a definition")
            defaults = definition.resolved_default_values
            visible = definition.display_in_ui
            if form.form_version == "1":
                defaults = build_service_api_form_presentation(form.resolved_form).resolved_default_values
                if form.status == HumanInputFormStatus.SUBMITTED:
                    # Only initiator deliveries are loaded for submitted forms.
                    visible = definition.display_in_ui or bool(deliveries)
            content = content.model_copy(
                update={
                    "form_definition": definition.model_copy(
                        update={
                            "form_version": form.form_version,
                            "resolved_default_values": defaults,
                            "display_in_ui": visible,
                        }
                    )
                }
            )
            data.append(
                {
                    "form_id": form.id,
                    "node_id": node_id,
                    "status": form.status.value,
                    "form_version": form.form_version,
                    "event": projection["event"],
                    "extra_content": content.model_dump(mode="json"),
                }
            )
        return {"data": data}


@inner_api_ns.route("/enterprise/apps/<string:app_id>/workflow-runs/<string:workflow_run_id>/human-input-forms:expire")
class ExpireHumanInputForms(Resource):
    @enterprise_inner_api_only
    @inner_api_ns.expect(inner_api_ns.models[ExpireHumanInputFormsPayload.__name__])
    @inner_api_ns.response(200, "Forms expired", inner_api_ns.models[ExpireHumanInputFormsResponse.__name__])
    def post(self, app_id: str, workflow_run_id: str):
        """Expire existing waiting AppDeploy forms; a known App with no forms is a no-op."""
        _require_enterprise()
        try:
            AppDeployHumanInputService().expire(app_id, workflow_run_id)
        except LookupError as error:
            raise NotFound(str(error)) from error
        return {}


def _form_service(app_id: str, token: str, query: FormQuery, *, record_view: bool = False):
    """Authorize the Enterprise caller through the public form service without touching native Dify forms."""
    tenant_id = _tenant_id(app_id)
    service = HumanInputSubmissionService(session_factory=session_factory.get_session_maker())
    if query.caller == "service_api":
        service_actor = ServiceAPIFormActor(tenant_id, app_id)
        form = (
            service.get_service_api_form(
                actor=service_actor, form_token=token, expected_run_gateway=RunGateway.ENTERPRISE
            )
            if record_view
            else service.authorize_service_api_form(
                actor=service_actor, form_token=token, expected_run_gateway=RunGateway.ENTERPRISE
            )
        )
        return service, service_actor, form
    web_actor = WebAppFormActor(tenant_id, app_id, query.end_user_id)
    form = (
        service.get_web_app_form(actor=web_actor, form_token=token, expected_run_gateway=RunGateway.ENTERPRISE)
        if record_view
        else service.authorize_web_app_form(
            actor=web_actor, form_token=token, expected_run_gateway=RunGateway.ENTERPRISE
        )
    )
    return service, web_actor, form


def _raise_form_error(error: HumanInputFormError, query: FormQuery, version: str, app_id: str) -> NoReturn:
    """Preserve v1/Service API 412 and v2 Web App 409/410 error semantics."""
    if error.form_id is not None:
        tenant_id = _tenant_id(app_id)
        with session_factory.create_session() as session:
            form = SQLAlchemyFormRepository(session, tenant_id, app_id).get_form_by_id(error.form_id)
        if form is not None:
            version = form.form_version
    if query.caller == "service_api" or version == "1":
        if error.code == HumanInputFormErrorCode.ALREADY_SUBMITTED:
            raise FormSubmittedError(error.form_id or "") from error
        if error.code == HumanInputFormErrorCode.EXPIRED:
            raise FormExpiredError(error.form_id or "") from error
        if error.code == HumanInputFormErrorCode.INVALID_INPUT:
            raise InvalidFormDataError(str(error)) from error
        if error.code == HumanInputFormErrorCode.WORKFLOW_NOT_ACTIVE:
            raise BadRequest("The workflow is not paused with an active checkpoint.") from error
    raise form_http_error(error, message="The approval could not be accepted.") from error


@inner_api_ns.route("/enterprise/apps/<string:app_id>/human-input-forms/<string:form_token>")
class GetHumanInputForm(Resource):
    @enterprise_inner_api_only
    @error_responses(FormSubmittedError, FormExpiredError, HumanInputV2AlreadySubmittedError, HumanInputV2ExpiredError)
    @inner_api_ns.doc(params=query_params_from_model(FormQuery))
    @inner_api_ns.response(200, "Form definition", inner_api_ns.models[EnterpriseHumanInputFormResponse.__name__])
    def get(self, app_id: str, form_token: str):
        """Return an authorized public definition; only Web App needs the version discriminator."""
        _require_enterprise()
        try:
            query = FormQuery.model_validate(request.args.to_dict())
        except ValidationError as error:
            raise BadRequest(str(error)) from error
        try:
            _, _, form = _form_service(app_id, form_token, query, record_view=True)
        except HumanInputFormError as error:
            _raise_form_error(error, query, "2", app_id)
        if query.caller == "service_api":
            return build_service_api_form_definition(form).model_dump(mode="json")
        if form.form_version == "2":
            return {
                "form_version": "2",
                "resolved_form": build_resolved_form_response(form.resolved_form).model_dump(mode="json"),
                "expiration_time": to_timestamp(min(form.expiration_time, form.global_timeout_deadline)),
            }
        presentation = build_form_presentation(form.resolved_form)
        return {
            "form_version": form.form_version,
            "form_content": presentation.form_content,
            "inputs": [value.model_dump(mode="json") for value in presentation.inputs],
            "resolved_default_values": presentation.resolved_default_values,
            "user_actions": [value.model_dump(mode="json") for value in presentation.user_actions],
            "expiration_time": to_timestamp(min(form.expiration_time, form.global_timeout_deadline)),
        }


@inner_api_ns.route("/enterprise/apps/<string:app_id>/human-input-forms/<string:form_token>:uploadToken")
class CreateHumanInputUploadToken(Resource):
    @enterprise_inner_api_only
    @error_responses(
        FormSubmittedError,
        FormExpiredError,
        HumanInputV2AlreadySubmittedError,
        HumanInputV2ExpiredError,
        InvalidUploadTokenForbiddenError,
    )
    @inner_api_ns.expect(inner_api_ns.models[FormQuery.__name__])
    @inner_api_ns.response(200, "Upload grant issued", inner_api_ns.models[HumanInputUploadTokenResponse.__name__])
    def post(self, app_id: str, form_token: str):
        """Authorize the Enterprise caller for either projected version and issue an upload-only v2 grant."""
        _require_enterprise()
        try:
            query = FormQuery.model_validate(inner_api_ns.payload or {})
        except ValidationError as error:
            raise BadRequest(str(error)) from error
        version = "2"
        try:
            _, actor, form = _form_service(app_id, form_token, query)
            version = form.form_version
            uploads = build_file_upload_service()
            if isinstance(actor, ServiceAPIFormActor):
                grant = uploads.issue_service_api_upload_token(
                    actor=actor, form_token=form_token, expected_run_gateway=RunGateway.ENTERPRISE
                )
            else:
                grant = uploads.issue_web_app_upload_token(
                    actor=actor, form_token=form_token, expected_run_gateway=RunGateway.ENTERPRISE
                )
        except HumanInputFormError as error:
            _raise_form_error(error, query, version, app_id)
        except InvalidUploadTokenError as error:
            raise InvalidUploadTokenForbiddenError() from error
        return {"upload_token": grant.upload_token, "expires_at": to_timestamp(grant.expires_at)}


@inner_api_ns.route("/enterprise/apps/<string:app_id>/human-input-forms/<string:form_token>:submit")
class SubmitHumanInputForm(Resource):
    @enterprise_inner_api_only
    @error_responses(
        FormSubmittedError,
        FormExpiredError,
        HumanInputV2AlreadySubmittedError,
        HumanInputV2ExpiredError,
        HumanInputV2WorkflowNotActiveError,
        HumanInputV2InvalidInputError,
    )
    @inner_api_ns.expect(inner_api_ns.models[SubmitPayload.__name__])
    @inner_api_ns.response(200, "Submission accepted", inner_api_ns.models[HumanInputSubmitResponse.__name__])
    def post(self, app_id: str, form_token: str):
        """Commit a validated submission before requesting Enterprise resume."""
        _require_enterprise()
        try:
            payload = SubmitPayload.model_validate(inner_api_ns.payload or {})
        except ValidationError as error:
            raise BadRequest(str(error)) from error
        version = "2"
        try:
            service, actor, form = _form_service(app_id, form_token, payload)
            version = form.form_version
            if isinstance(actor, ServiceAPIFormActor):
                service.submit_service_api_form(
                    actor=actor,
                    end_user_id=resolve_service_api_end_user_id(
                        tenant_id=actor.tenant_id, app_id=app_id, user=payload.end_user_id
                    ),
                    form_token=form_token,
                    action=payload.action,
                    inputs=payload.inputs,
                    expected_run_gateway=RunGateway.ENTERPRISE,
                )
            else:
                service.submit_web_app_form(
                    actor=actor,
                    form_token=form_token,
                    action=payload.action,
                    inputs=payload.inputs,
                    expected_run_gateway=RunGateway.ENTERPRISE,
                )
        except HumanInputFormError as error:
            _raise_form_error(error, payload, version, app_id)
        return {"workflow_run_id": form.workflow_run_id}
