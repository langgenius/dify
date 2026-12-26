import logging

from flask import Response
from flask_restx import Resource
from werkzeug.exceptions import InternalServerError, NotFound

from controllers.common.controller_schemas import WorkflowRunPayload as BaseWorkflowRunPayload
from controllers.common.end_user_connections import (
    ConnectionCheckUnavailableHTTPError,
    ConnectionConfigurationHTTPError,
    ConnectionConflictHTTPError,
    ConnectionCredentialsHTTPError,
    ConnectionLoginRequiredError,
    ConnectionNotFoundHTTPError,
    ConnectionReauthorizationHTTPError,
    ConnectionRequiredHTTPError,
    ConnectionRevisionChangedHTTPError,
    ConnectionSecretUnavailableHTTPError,
    raise_connection_error,
)
from controllers.common.fields import GeneratedAppResponse, SimpleResultResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.web import web_ns
from controllers.web.error import (
    CompletionRequestError,
    EndUserBusyHTTPError,
    NotWorkflowAppError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    TriggerWorkflowServiceModeUnavailableError,
    WebExecutionResourcesChangedHTTPError,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from controllers.web.flask_admission import web_app_admission
from core.errors.error import (
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from extensions.ext_application_services import application_services
from graphon.model_runtime.errors.invoke import InvokeError
from libs import helper
from libs.external_api import error_responses
from machinery.context import WebAppRequestContext
from services.app.web_workflow_service import WebAppNotWorkflowError, WebWorkflowUnavailableError
from services.end_user_connections.errors import ConnectionError
from services.end_user_connections.execution import ConnectionRunInput
from services.errors.app import (
    TriggerWorkflowServiceModeUnavailableError as TriggerWorkflowServiceModeUnavailableServiceError,
)
from services.errors.llm import InvokeRateLimitError
from services.errors.web_execution import EndUserBusyError, WebExecutionResourcesChangedError

logger = logging.getLogger(__name__)


class WorkflowRunPayload(BaseWorkflowRunPayload, ConnectionRunInput):
    pass


register_schema_models(web_ns, WorkflowRunPayload)
register_response_schema_models(web_ns, GeneratedAppResponse, SimpleResultResponse)


@web_ns.route("/workflows/run")
class WorkflowRunApi(Resource):
    @error_responses(
        ConnectionCheckUnavailableHTTPError,
        ConnectionConfigurationHTTPError,
        ConnectionLoginRequiredError,
        ConnectionConflictHTTPError,
        ConnectionCredentialsHTTPError,
        ConnectionNotFoundHTTPError,
        ConnectionReauthorizationHTTPError,
        ConnectionRequiredHTTPError,
        ConnectionSecretUnavailableHTTPError,
        ConnectionRevisionChangedHTTPError,
        EndUserBusyHTTPError,
        WebExecutionResourcesChangedHTTPError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotWorkflowAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        TriggerWorkflowServiceModeUnavailableError,
    )
    @web_ns.doc("Run Workflow")
    @web_ns.doc(
        description=(
            "Execute a workflow with provided inputs and files. With Account Passport enabled, "
            "current resource ownership "
            "is rechecked and the Run is registered before execution. Admission can reject identity contention "
            "or resources changed since preparation. Queued failures use the existing event stream; "
            "synchronous conflicts return 409. Refresh and retry."
        )
    )
    @web_ns.expect(web_ns.models[WorkflowRunPayload.__name__])
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            403: "Forbidden",
            404: "App Not Found",
            500: "Internal Server Error",
        }
    )
    @web_ns.response(200, "Success", web_ns.models[GeneratedAppResponse.__name__])
    @web_app_admission
    def post(self, request_context: WebAppRequestContext, app_mode: str) -> Response:
        """
        Run workflow
        """
        payload = WorkflowRunPayload.model_validate(web_ns.payload or {})
        args = payload.model_dump(mode="json", exclude_none=True)

        try:
            response = application_services().apps.web_workflows.run(
                request_context,
                app_mode=app_mode,
                args=args,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except WebAppNotWorkflowError as caught_error:
            raise NotWorkflowAppError() from caught_error
        except WebWorkflowUnavailableError as caught_error:
            raise NotFound() from caught_error
        except EndUserBusyError as error:
            raise EndUserBusyHTTPError() from error
        except WebExecutionResourcesChangedError as error:
            raise WebExecutionResourcesChangedHTTPError() from error
        except ConnectionError as error:
            raise_connection_error(error)
        except TriggerWorkflowServiceModeUnavailableServiceError as caught_error:
            raise TriggerWorkflowServiceModeUnavailableError() from caught_error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except InvokeRateLimitError as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@web_ns.route("/workflows/tasks/<string:task_id>/stop")
class WorkflowTaskStopApi(Resource):
    @error_responses(NotWorkflowAppError)
    @web_ns.doc("Stop Workflow Task")
    @web_ns.doc(description="Stop a running workflow task.")
    @web_ns.doc(
        params={
            "task_id": {"description": "Task ID to stop", "type": "string", "required": True},
        }
    )
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            404: "Task Not Found",
            500: "Internal Server Error",
        }
    )
    @web_ns.response(200, "Success", web_ns.models[SimpleResultResponse.__name__])
    @web_app_admission
    def post(self, request_context: WebAppRequestContext, app_mode: str, task_id: str) -> dict[str, object]:
        """
        Stop workflow task
        """
        try:
            application_services().apps.web_workflows.stop(request_context, app_mode=app_mode, task_id=task_id)
        except WebAppNotWorkflowError as caught_error:
            raise NotWorkflowAppError() from caught_error

        return SimpleResultResponse(result="success").model_dump(mode="json")
