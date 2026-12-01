import logging

from sqlalchemy.orm import Session
from werkzeug.exceptions import InternalServerError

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
from controllers.console.app.wraps import with_session
from controllers.web import web_ns
from controllers.web.error import (
    AppDeploymentSuspendedError,
    AppDeploymentSuspensionUnavailableError,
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
from controllers.web.wraps import WebApiResource
from core.app.entities.app_invoke_entities import InvokeFrom
from core.errors.error import (
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from extensions.ext_application_services import application_services
from graphon.model_runtime.errors.invoke import InvokeError
from libs import helper
from libs.external_api import error_responses
from models.model import App, AppMode, EndUser
from repositories.entities.web_execution import EndUserBusyError, WebExecutionResourcesChangedError
from services.app_task_service import AppTaskService
from services.end_user_connections.errors import ConnectionError
from services.end_user_connections.execution import ConnectionRunInput
from services.errors.app import (
    AppDeploymentSuspendedError as AppDeploymentSuspendedServiceError,
)
from services.errors.app import (
    AppDeploymentSuspensionCheckError as AppDeploymentSuspensionCheckServiceError,
)
from services.errors.app import (
    TriggerWorkflowServiceModeUnavailableError as TriggerWorkflowServiceModeUnavailableServiceError,
)
from services.errors.llm import InvokeRateLimitError

logger = logging.getLogger(__name__)


class WorkflowRunPayload(BaseWorkflowRunPayload, ConnectionRunInput):
    pass


register_schema_models(web_ns, WorkflowRunPayload)
register_response_schema_models(web_ns, GeneratedAppResponse, SimpleResultResponse)


@web_ns.route("/workflows/run")
class WorkflowRunApi(WebApiResource):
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
    @with_session
    def post(self, session: Session, app_model: App, end_user: EndUser):
        """
        Run workflow
        """
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode != AppMode.WORKFLOW:
            raise NotWorkflowAppError()

        payload = WorkflowRunPayload.model_validate(web_ns.payload or {})
        args = payload.model_dump(mode="json", exclude_none=True)

        try:
            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from=InvokeFrom.WEB_APP,
                streaming=True,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except EndUserBusyError as error:
            raise EndUserBusyHTTPError() from error
        except WebExecutionResourcesChangedError as error:
            raise WebExecutionResourcesChangedHTTPError() from error
        except ConnectionError as error:
            raise_connection_error(error)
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
class WorkflowTaskStopApi(WebApiResource):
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
    def post(self, app_model: App, end_user: EndUser, task_id: str):
        """
        Stop workflow task
        """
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

        return SimpleResultResponse(result="success").model_dump(mode="json")
