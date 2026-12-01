import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Literal

from dateutil.parser import isoparse
from flask import request
from flask_restx import Resource
from pydantic import BaseModel, Field, WithJsonSchema, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest, Forbidden, InternalServerError, NotFound

from configs import dify_config
from controllers.common.controller_schemas import WorkflowRunPayload as WorkflowRunPayloadBase
from controllers.common.fields import SimpleResultResponse, WorkflowBlockingResponse
from controllers.common.schema import (
    query_params_from_model,
    query_params_from_request,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console.app.wraps import with_session
from controllers.service_api import service_api_ns
from controllers.service_api.app.error import (
    AppDeploymentSuspendedError,
    AppDeploymentSuspensionUnavailableError,
    CompletionRequestError,
    NotWorkflowAppError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    TriggerWorkflowServiceModeUnavailableError,
    WorkflowVersionExecutionNotAllowedError,
)
from controllers.service_api.schema import (
    WORKFLOW_TASK_STOP_USER_DESCRIPTION,
    expect_user_json,
    expect_with_user,
    json_or_event_stream_response,
)
from controllers.service_api.wraps import FetchUserArg, WhereisUserArg, validate_app_token
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.entities.app_invoke_entities import InvokeFrom
from core.errors.error import (
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from core.helper.trace_id_helper import get_external_trace_id, get_trace_session_id, omit_trace_session_id_from_payload
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import application_services
from extensions.ext_database import db
from fields.base import ResponseModel
from fields.end_user_fields import SimpleEndUser
from fields.member_fields import SimpleAccountResponse
from graphon.enums import WorkflowExecutionStatus
from graphon.model_runtime.errors.invoke import InvokeError
from libs import helper
from libs.external_api import error_responses
from libs.helper import dump_response, to_timestamp
from models.model import App, AppMode, EndUser
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app_definition_query_service import ServiceApiEndUserAuthError
from services.app_task_service import AppTaskService
from services.errors.app import (
    AppDeploymentSuspendedError as AppDeploymentSuspendedServiceError,
)
from services.errors.app import (
    AppDeploymentSuspensionCheckError as AppDeploymentSuspensionCheckServiceError,
)
from services.errors.app import (
    IsDraftWorkflowError,
    WorkflowIdFormatError,
    WorkflowNotFoundError,
)
from services.errors.app import (
    TriggerWorkflowServiceModeUnavailableError as TriggerWorkflowServiceModeUnavailableServiceError,
)
from services.errors.llm import InvokeRateLimitError
from services.feature_service import FeatureService

logger = logging.getLogger(__name__)

UUIDString = Annotated[str, WithJsonSchema({"format": "uuid", "type": "string"})]
Int64 = Annotated[int, WithJsonSchema({"format": "int64", "type": "integer"})]
FloatNumber = Annotated[float, WithJsonSchema({"format": "float", "type": "number"})]


class WorkflowRunPayload(WorkflowRunPayloadBase):
    response_mode: Literal["blocking", "streaming"] | None = Field(
        default=None,
        description=(
            "Response mode. Use `blocking` for synchronous responses or `streaming` for Server-Sent Events. "
            "When omitted, the request runs in blocking mode."
        ),
    )
    trace_session_id: SkipJsonSchema[str | None] = Field(
        default=None, description="Trace session ID for observability grouping"
    )


class WorkflowLogQuery(BaseModel):
    keyword: str | None = Field(default=None, description="Keyword to search in logs.")
    status: Literal["succeeded", "failed", "stopped"] | None = Field(
        default=None,
        description="Filter by execution status.",
    )
    created_at__before: str | None = Field(
        default=None,
        description="Filter logs created before this ISO 8601 timestamp.",
        json_schema_extra={"format": "date-time"},
    )
    created_at__after: str | None = Field(
        default=None,
        description="Filter logs created after this ISO 8601 timestamp.",
        json_schema_extra={"format": "date-time"},
    )
    created_by_end_user_session_id: str | None = Field(
        default=None,
        description="Filter by end user session ID.",
    )
    created_by_account: str | None = Field(default=None, description="Filter by account ID.")
    page: int = Field(default=1, ge=1, le=99999, description="Page number for pagination.")
    limit: int = Field(default=20, ge=1, le=100, description="Number of items per page.")


register_schema_models(service_api_ns, WorkflowRunPayload, WorkflowLogQuery)
register_response_schema_models(service_api_ns, WorkflowBlockingResponse, SimpleResultResponse)


def _enum_value(value):
    return getattr(value, "value", value)


class WorkflowRunResponse(ResponseModel):
    id: UUIDString
    workflow_id: UUIDString
    status: str
    inputs: dict | list | str | int | float | bool | None = Field(default=None)
    outputs: dict = Field(default_factory=dict, validation_alias="outputs_dict")
    error: str | None = None
    total_steps: int | None = None
    total_tokens: int | None = None
    created_at: Int64 | None = None
    finished_at: Int64 | None = None
    elapsed_time: FloatNumber | int | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_enum(cls, value):
        return _enum_value(value)

    @field_validator("outputs", mode="before")
    @classmethod
    def _normalize_outputs(cls, value):
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, Mapping):
            return dict(value)
        return {}

    @field_validator("created_at", "finished_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)

    @model_validator(mode="after")
    def _clear_paused_outputs(self):
        if self.status == WorkflowExecutionStatus.PAUSED.value:
            self.outputs = {}
        return self


class WorkflowRunForLogResponse(ResponseModel):
    id: UUIDString
    version: str | None = None
    status: str | None = None
    triggered_from: str | None = None
    error: str | None = None
    elapsed_time: FloatNumber | int | None = None
    total_tokens: int | None = None
    total_steps: int | None = None
    created_at: Int64 | None = None
    finished_at: Int64 | None = None
    exceptions_count: int | None = None

    @field_validator("status", "triggered_from", mode="before")
    @classmethod
    def _normalize_enum(cls, value):
        return _enum_value(value)

    @field_validator("created_at", "finished_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class WorkflowAppLogPartialResponse(ResponseModel):
    id: UUIDString
    workflow_run: WorkflowRunForLogResponse | None = None
    details: dict | list | str | int | float | bool | None = Field(default=None)
    created_from: str | None = None
    created_by_role: str | None = None
    created_by_account: SimpleAccountResponse | None = None
    created_by_end_user: SimpleEndUser | None = None
    created_at: Int64 | None = None

    @field_validator("created_from", "created_by_role", mode="before")
    @classmethod
    def _normalize_enum(cls, value):
        return _enum_value(value)

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class WorkflowAppLogPaginationResponse(ResponseModel):
    page: int
    limit: int
    total: int
    has_more: bool
    data: list[WorkflowAppLogPartialResponse]


register_response_schema_models(
    service_api_ns,
    WorkflowRunResponse,
    WorkflowRunForLogResponse,
    WorkflowAppLogPartialResponse,
    WorkflowAppLogPaginationResponse,
)


@service_api_ns.route("/workflows/run/<string:workflow_run_id>")
class WorkflowRunDetailApi(Resource):
    @error_responses(NotWorkflowAppError)
    @service_api_ns.doc(
        summary="Get Workflow Run Detail",
        description="Retrieve the current execution results of a workflow task based on the workflow execution ID.",
        tags=["Chatflows", "Workflows"],
        responses={
            200: "Successfully retrieved workflow run details.",
            400: "`not_workflow_app` : App mode does not match the API route.",
            404: "`not_found` : Workflow run not found.",
        },
    )
    @service_api_ns.doc("get_workflow_run_detail")
    @service_api_ns.doc(description="Get workflow run details")
    @service_api_ns.doc(
        params={
            "workflow_run_id": "Workflow run ID, obtained from the workflow execution response or streaming events."
        }
    )
    @service_api_ns.doc(
        responses={
            200: "Workflow run details retrieved successfully",
            401: "Unauthorized - invalid API token",
            404: "Workflow run not found",
        }
    )
    @validate_app_token
    @service_api_ns.response(
        200,
        "Workflow run details retrieved successfully",
        service_api_ns.models[WorkflowRunResponse.__name__],
    )
    def get(self, app_model: App, workflow_run_id: str):
        """Get a workflow task running detail.

        Returns detailed information about a specific workflow run.
        """
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode not in [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT]:
            raise NotWorkflowAppError()

        # Use repository to get workflow run
        session_maker = sessionmaker(bind=db.engine, expire_on_commit=False)
        workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker)

        workflow_run = workflow_run_repo.get_workflow_run_by_id(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            run_id=workflow_run_id,
        )
        if not workflow_run:
            raise NotFound("Workflow run not found.")
        return dump_response(WorkflowRunResponse, workflow_run)


@service_api_ns.route("/workflows/run")
class WorkflowRunApi(Resource):
    @error_responses(
        AppDeploymentSuspendedError,
        AppDeploymentSuspensionUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotWorkflowAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        TriggerWorkflowServiceModeUnavailableError,
    )
    @service_api_ns.doc(
        summary="Run Workflow",
        description="Execute a workflow. Cannot be executed without a published workflow.",
        tags=["Workflows"],
        responses={
            200: (
                "Successful response. The content type and structure depend on the `response_mode` parameter "
                "in the request.\n"
                "\n"
                "- If `response_mode` is `blocking`, returns `application/json` with a "
                "`WorkflowBlockingResponse` object.\n"
                "- If `response_mode` is `streaming`, returns `text/event-stream` with a stream of "
                "`ChunkWorkflowEvent` objects."
            ),
            400: (
                "- `not_workflow_app` : App mode does not match the API route.\n"
                "- `provider_not_initialize` : No valid model provider credentials found.\n"
                "- `provider_quota_exceeded` : Model provider quota exhausted.\n"
                "- `model_currently_not_support` : Current model unavailable.\n"
                "- `completion_request_error` : Workflow execution request failed.\n"
                "- `invalid_param` : Invalid parameter value."
            ),
            403: (
                "- `forbidden` : Token scope, app, or workspace access denied.\n"
                "- `trigger_workflow_service_mode_unavailable` : Trigger-entry workflows cannot be invoked through "
                "Web App, Service API, OpenAPI, or MCP."
            ),
            429: (
                "- `too_many_requests` : Too many concurrent requests for this app.\n"
                "- `rate_limit_error` : The Dify Cloud workflow execution quota for this workspace has been reached."
            ),
            500: "`internal_server_error` : Internal server error.",
        },
    )
    @expect_with_user(service_api_ns, WorkflowRunPayload)
    @json_or_event_stream_response(service_api_ns)
    @service_api_ns.doc("run_workflow")
    @service_api_ns.doc(description="Execute a workflow")
    @service_api_ns.doc(
        responses={
            200: "Workflow executed successfully",
            400: "Bad request - invalid parameters or workflow issues",
            401: "Unauthorized - invalid API token",
            429: "Rate limit exceeded",
            500: "Internal server error",
        }
    )
    @service_api_ns.response(
        200,
        "Workflow executed successfully",
        service_api_ns.models[WorkflowBlockingResponse.__name__],
    )
    @validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.JSON, required=True))
    @with_session
    def post(self, session: Session, app_model: App, end_user: EndUser):
        """Execute a workflow.

        Runs a workflow with the provided inputs and returns the results.
        Supports both blocking and streaming response modes.
        """
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode != AppMode.WORKFLOW:
            raise NotWorkflowAppError()

        payload = WorkflowRunPayload.model_validate(omit_trace_session_id_from_payload(service_api_ns.payload) or {})
        args = payload.model_dump(exclude_none=True)
        trace_session_id = get_trace_session_id(request)
        if trace_session_id:
            args["trace_session_id"] = trace_session_id
        external_trace_id = get_external_trace_id(request)
        if external_trace_id:
            args["external_trace_id"] = external_trace_id
        streaming = payload.response_mode == "streaming"

        try:
            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=streaming,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except ServiceApiEndUserAuthError as error:
            raise Forbidden(str(error)) from error
        except AppDeploymentSuspendedServiceError as caught_error:
            raise AppDeploymentSuspendedError() from caught_error
        except AppDeploymentSuspensionCheckServiceError as caught_error:
            raise AppDeploymentSuspensionUnavailableError() from caught_error
        except TriggerWorkflowServiceModeUnavailableServiceError as caught_error:
            raise TriggerWorkflowServiceModeUnavailableError() from caught_error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeRateLimitError as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@service_api_ns.route("/workflows/<string:workflow_id>/run")
class WorkflowRunByIdApi(Resource):
    @error_responses(
        AppDeploymentSuspendedError,
        AppDeploymentSuspensionUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotWorkflowAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        TriggerWorkflowServiceModeUnavailableError,
        WorkflowVersionExecutionNotAllowedError,
    )
    @service_api_ns.doc(
        summary="Run Workflow by ID",
        description=(
            "Execute a specific workflow version identified by its ID. Useful for running a particular "
            "published version of the workflow."
        ),
        tags=["Workflows"],
        responses={
            200: (
                "Successful response. The content type and structure depend on the `response_mode` parameter "
                "in the request.\n"
                "\n"
                "- If `response_mode` is `blocking`, returns `application/json` with a "
                "`WorkflowBlockingResponse` object.\n"
                "- If `response_mode` is `streaming`, returns `text/event-stream` with a stream of "
                "`ChunkWorkflowEvent` objects."
            ),
            400: (
                "- `not_workflow_app` : App mode does not match the API route.\n"
                "- `bad_request` : Workflow is a draft or has an invalid ID format.\n"
                "- `provider_not_initialize` : No valid model provider credentials found.\n"
                "- `provider_quota_exceeded` : Model provider quota exhausted.\n"
                "- `model_currently_not_support` : Current model unavailable.\n"
                "- `completion_request_error` : Workflow execution request failed.\n"
                "- `invalid_param` : Required parameter missing or invalid."
            ),
            403: (
                "- `forbidden` : Token scope, app, or workspace access denied.\n"
                "- `workflow_version_execution_not_allowed` : Workflow version execution is unavailable on the "
                "current plan. Upgrade to a paid plan.\n"
                "- `trigger_workflow_service_mode_unavailable` : The selected workflow version uses a trigger entry "
                "and cannot be invoked through Web App, Service API, OpenAPI, or MCP."
            ),
            404: "`not_found` : Workflow not found.",
            429: (
                "- `too_many_requests` : Too many concurrent requests for this app.\n"
                "- `rate_limit_error` : The Dify Cloud workflow execution quota for this workspace has been reached."
            ),
            500: "`internal_server_error` : Internal server error.",
        },
    )
    @expect_with_user(service_api_ns, WorkflowRunPayload)
    @json_or_event_stream_response(service_api_ns)
    @service_api_ns.doc("run_workflow_by_id")
    @service_api_ns.doc(description="Execute a specific workflow by ID")
    @service_api_ns.doc(
        params={
            "workflow_id": (
                "Workflow ID of the specific version to execute. This value is returned in the `workflow_id` field "
                "of workflow run responses."
            )
        }
    )
    @service_api_ns.doc(
        responses={
            200: "Workflow executed successfully",
            400: "Bad request - invalid parameters or workflow issues",
            401: "Unauthorized - invalid API token",
            403: "Forbidden - upgrade to a paid plan to execute a specific workflow version",
            404: "Workflow not found",
            429: "Rate limit exceeded",
            500: "Internal server error",
        }
    )
    @service_api_ns.response(
        200,
        "Workflow executed successfully",
        service_api_ns.models[WorkflowBlockingResponse.__name__],
    )
    @validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.JSON, required=True))
    @with_session
    def post(self, session: Session, app_model: App, end_user: EndUser, workflow_id: str):
        """Run specific workflow by ID.

        Executes a specific workflow version identified by its ID.
        """
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode != AppMode.WORKFLOW:
            raise NotWorkflowAppError()

        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            if FeatureService.get_workspace_plan(app_model.tenant_id) == CloudPlan.SANDBOX:
                raise WorkflowVersionExecutionNotAllowedError()

        payload = WorkflowRunPayload.model_validate(omit_trace_session_id_from_payload(service_api_ns.payload) or {})
        args = payload.model_dump(exclude_none=True)
        trace_session_id = get_trace_session_id(request)
        if trace_session_id:
            args["trace_session_id"] = trace_session_id

        # Add workflow_id to args for AppGenerateService
        args["workflow_id"] = workflow_id

        external_trace_id = get_external_trace_id(request)
        if external_trace_id:
            args["external_trace_id"] = external_trace_id
        streaming = payload.response_mode == "streaming"

        try:
            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=streaming,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except ServiceApiEndUserAuthError as error:
            raise Forbidden(str(error)) from error
        except AppDeploymentSuspendedServiceError as caught_error:
            raise AppDeploymentSuspendedError() from caught_error
        except AppDeploymentSuspensionCheckServiceError as caught_error:
            raise AppDeploymentSuspensionUnavailableError() from caught_error
        except TriggerWorkflowServiceModeUnavailableServiceError as caught_error:
            raise TriggerWorkflowServiceModeUnavailableError() from caught_error
        except WorkflowNotFoundError as ex:
            raise NotFound(str(ex)) from ex
        except IsDraftWorkflowError as ex:
            raise BadRequest(str(ex)) from ex
        except WorkflowIdFormatError as ex:
            raise BadRequest(str(ex)) from ex
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeRateLimitError as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@service_api_ns.route("/workflows/tasks/<string:task_id>/stop")
class WorkflowTaskStopApi(Resource):
    @error_responses(NotWorkflowAppError)
    @service_api_ns.doc(
        summary="Stop Workflow Task",
        description="Stop a running workflow task. Only supported in `streaming` mode.",
        tags=["Workflows"],
        responses={
            400: (
                "- `not_workflow_app` : App mode does not match the API route.\n"
                "- `invalid_param` : Required parameter missing or invalid."
            ),
        },
    )
    @expect_user_json(
        service_api_ns,
        model_name="WorkflowTaskStopPayload",
        user_description=WORKFLOW_TASK_STOP_USER_DESCRIPTION,
    )
    @service_api_ns.doc("stop_workflow_task")
    @service_api_ns.doc(description="Stop a running workflow task")
    @service_api_ns.doc(
        params={"task_id": "Task ID, obtained from the streaming chunk returned by the Run Workflow API."}
    )
    @service_api_ns.doc(
        responses={
            200: "Task stopped successfully",
            401: "Unauthorized - invalid API token",
        }
    )
    @service_api_ns.response(200, "Task stopped successfully", service_api_ns.models[SimpleResultResponse.__name__])
    @validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.JSON, required=True))
    def post(self, app_model: App, end_user: EndUser, task_id: str):
        """Stop a running workflow task."""
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode != AppMode.WORKFLOW:
            raise NotWorkflowAppError()

        AppTaskService.stop_workflow_task(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            task_id=task_id,
            app_mode=app_mode,
            owner=None,
        )

        return SimpleResultResponse(result="success").model_dump()


@service_api_ns.route("/workflows/logs")
class WorkflowAppLogApi(Resource):
    @service_api_ns.doc(
        summary="List Workflow Logs",
        description="Retrieve paginated workflow execution logs with filtering options.",
        tags=["Chatflows", "Workflows"],
        responses={
            200: "Successfully retrieved workflow logs.",
        },
    )
    @service_api_ns.doc(params=query_params_from_model(WorkflowLogQuery))
    @service_api_ns.doc("get_workflow_logs")
    @service_api_ns.doc(description="Get workflow execution logs")
    @service_api_ns.doc(
        responses={
            200: "Logs retrieved successfully",
            400: "Bad request - invalid query parameters",
            401: "Unauthorized - invalid API token",
        }
    )
    @validate_app_token
    @service_api_ns.response(
        200,
        "Logs retrieved successfully",
        service_api_ns.models[WorkflowAppLogPaginationResponse.__name__],
    )
    def get(self, app_model: App):
        """Get workflow app logs.

        Returns paginated workflow execution logs with filtering options.
        """
        args = query_params_from_request(WorkflowLogQuery)

        status = WorkflowExecutionStatus(args.status) if args.status else None
        created_at_before = isoparse(args.created_at__before) if args.created_at__before else None
        created_at_after = isoparse(args.created_at__after) if args.created_at__after else None

        result = application_services().workflow_app_logs.list_logs(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            keyword=args.keyword,
            status=status,
            created_at_before=created_at_before,
            created_at_after=created_at_after,
            page=args.page,
            limit=args.limit,
            created_by_end_user_session_id=args.created_by_end_user_session_id,
            created_by_account=args.created_by_account,
        )
        return dump_response(WorkflowAppLogPaginationResponse, result)
