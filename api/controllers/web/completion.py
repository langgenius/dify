import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, InternalServerError, NotFound

import services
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
    AgentNotPublishedError,
    AppDeploymentSuspendedError,
    AppDeploymentSuspensionUnavailableError,
    AppUnavailableError,
    CompletionRequestError,
    ConversationCompletedError,
    EndUserBusyHTTPError,
    NotChatAppError,
    NotCompletionAppError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    WebExecutionResourcesChangedHTTPError,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from controllers.web.wraps import WebApiResource
from core.app.apps.agent_app.errors import AgentAppNotPublishedError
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
from libs.helper import uuid_value
from models.model import App, AppMode, EndUser
from repositories.entities.web_execution import EndUserBusyError, WebExecutionResourcesChangedError
from services.app_task_service import AppTaskService
from services.conversation_service import ConversationService
from services.end_user_connections.errors import ConnectionError
from services.end_user_connections.execution import ConnectionRunInput
from services.end_user_connections.preflight import ConnectionId, NodeId
from services.errors.app import (
    AppDeploymentSuspendedError as AppDeploymentSuspendedServiceError,
)
from services.errors.app import (
    AppDeploymentSuspensionCheckError as AppDeploymentSuspensionCheckServiceError,
)
from services.errors.llm import InvokeRateLimitError

logger = logging.getLogger(__name__)


def _resolve_agent_app_streaming(*, app_mode: AppMode, response_mode: str | None) -> bool:
    """Agent App runtime is SSE-only until backend blocking runs are supported."""
    if app_mode != AppMode.AGENT:
        return response_mode == "streaming"
    if response_mode == "blocking":
        raise BadRequest("Agent App only supports streaming response mode.")
    return True


class CompletionMessagePayload(BaseModel):
    inputs: dict[str, Any] = Field(
        description="Input variables for the completion",
    )
    query: str = Field(default="", description="Query text for completion")
    files: list[dict[str, Any]] | None = Field(
        default=None,
        description="Files to be processed",
    )
    response_mode: Literal["blocking", "streaming"] | None = Field(
        default=None, description="Response mode: blocking or streaming"
    )
    retriever_from: str = Field(default="web_app", description="Source of retriever")


class ChatMessagePayload(ConnectionRunInput):
    connections: dict[NodeId, ConnectionId | None] | None = Field(
        default=None,
        description=(
            "Chatflow choices keyed by independent authorization node ID. Omit on an existing conversation to reuse "
            "its last accepted choices. Explicit choices replace the saved configuration after validation. "
            "An explicit null, empty map, or missing node does not inherit saved choices. "
            "Required for a new conversation with EndUser tool authentication."
        ),
    )
    inputs: dict[str, Any] = Field(
        description="Input variables for the chat",
    )
    query: str = Field(description="User query/message")
    files: list[dict[str, Any]] | None = Field(
        default=None,
        description="Files to be processed",
    )
    response_mode: Literal["blocking", "streaming"] | None = Field(
        default=None, description="Response mode: blocking or streaming"
    )
    conversation_id: str | None = Field(default=None, description="Conversation ID")
    parent_message_id: str | None = Field(default=None, description="Parent message ID")
    retriever_from: str = Field(default="web_app", description="Source of retriever")

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: str | None) -> str | None:
        # An empty ID starts a new conversation, including connection preflight and queued execution.
        return uuid_value(value) if value else None

    @field_validator("parent_message_id")
    @classmethod
    def validate_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return uuid_value(value)


register_schema_models(web_ns, CompletionMessagePayload, ChatMessagePayload)
register_response_schema_models(web_ns, GeneratedAppResponse, SimpleResultResponse)


# define completion api for user
@web_ns.route("/completion-messages")
class CompletionApi(WebApiResource):
    @error_responses(
        AppDeploymentSuspendedError,
        AppDeploymentSuspensionUnavailableError,
        AppUnavailableError,
        CompletionRequestError,
        NotCompletionAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @web_ns.doc("Create Completion Message")
    @web_ns.doc(description="Create a completion message for text generation applications.")
    @web_ns.expect(web_ns.models[CompletionMessagePayload.__name__])
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            404: "App Not Found",
            500: "Internal Server Error",
        }
    )
    @web_ns.response(200, "Success", web_ns.models[GeneratedAppResponse.__name__])
    @with_session
    def post(self, session: Session, app_model: App, end_user: EndUser):
        if app_model.mode != AppMode.COMPLETION:
            raise NotCompletionAppError()

        payload = CompletionMessagePayload.model_validate(web_ns.payload or {})
        args = payload.model_dump(exclude_none=True)

        streaming = payload.response_mode == "streaming"
        args["auto_generate_name"] = False

        try:
            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from=InvokeFrom.WEB_APP,
                streaming=streaming,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except AppDeploymentSuspendedServiceError as caught_error:
            raise AppDeploymentSuspendedError() from caught_error
        except AppDeploymentSuspensionCheckServiceError as caught_error:
            raise AppDeploymentSuspensionUnavailableError() from caught_error
        except services.errors.conversation.ConversationNotExistsError as caught_error:
            raise NotFound("Conversation Not Exists.") from caught_error
        except services.errors.conversation.ConversationCompletedError as caught_error:
            raise ConversationCompletedError() from caught_error
        except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
            logger.exception("App model config broken.")
            raise AppUnavailableError() from caught_error
        except AgentAppNotPublishedError as caught_error:
            raise AgentNotPublishedError() from caught_error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except ValueError as e:
            raise e
        except Exception as e:
            logger.exception("internal server error.")
            raise InternalServerError() from e


@web_ns.route("/completion-messages/<string:task_id>/stop")
class CompletionStopApi(WebApiResource):
    @error_responses(NotCompletionAppError)
    @web_ns.doc("Stop Completion Message")
    @web_ns.doc(description="Stop a running completion message task.")
    @web_ns.doc(params={"task_id": {"description": "Task ID to stop", "type": "string", "required": True}})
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
        if app_model.mode != AppMode.COMPLETION:
            raise NotCompletionAppError()

        AppTaskService.stop_task(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            task_id=task_id,
            invoke_from=InvokeFrom.WEB_APP,
            user_id=end_user.id,
            app_mode=AppMode.value_of(app_model.mode),
        )

        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@web_ns.route("/chat-messages")
class ChatApi(WebApiResource):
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
        AgentNotPublishedError,
        AppDeploymentSuspendedError,
        AppDeploymentSuspensionUnavailableError,
        AppUnavailableError,
        EndUserBusyHTTPError,
        WebExecutionResourcesChangedHTTPError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotChatAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @web_ns.doc("Create Chat Message")
    @web_ns.doc(description="Create a chat message for conversational applications.")
    @web_ns.expect(web_ns.models[ChatMessagePayload.__name__])
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            404: "App Not Found",
            500: "Internal Server Error",
        }
    )
    @web_ns.response(200, "Success", web_ns.models[GeneratedAppResponse.__name__])
    @with_session
    def post(self, session: Session, app_model: App, end_user: EndUser):
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode not in {AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT}:
            raise NotChatAppError()

        payload = ChatMessagePayload.model_validate(web_ns.payload or {})
        if app_mode != AppMode.ADVANCED_CHAT and (
            payload.connection_revision is not None or payload.connections is not None
        ):
            raise ValueError("Connection selections require a Chatflow app.")
        args = payload.model_dump(mode="json", exclude_none=True)
        if "connections" in payload.model_fields_set and payload.connections is None:
            args["connections"] = None

        streaming = _resolve_agent_app_streaming(app_mode=app_mode, response_mode=payload.response_mode)
        args["auto_generate_name"] = False

        try:
            # Eagerly validate conversation to avoid hanging on invalid conversation_id
            if payload.conversation_id:
                ConversationService.get_conversation(
                    app_model=app_model,
                    conversation_id=payload.conversation_id,
                    user=end_user,
                    session=session,
                )

            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from=InvokeFrom.WEB_APP,
                streaming=streaming,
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
        except services.errors.conversation.ConversationNotExistsError as caught_error:
            raise NotFound("Conversation Not Exists.") from caught_error
        except services.errors.conversation.ConversationCompletedError as caught_error:
            raise ConversationCompletedError() from caught_error
        except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
            logger.exception("App model config broken.")
            raise AppUnavailableError() from caught_error
        except AgentAppNotPublishedError as caught_error:
            raise AgentNotPublishedError() from caught_error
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
        except Exception as e:
            logger.exception("internal server error.")
            raise InternalServerError() from e


@web_ns.route("/chat-messages/<string:task_id>/stop")
class ChatStopApi(WebApiResource):
    @error_responses(NotChatAppError)
    @web_ns.doc("Stop Chat Message")
    @web_ns.doc(description="Stop a running chat message task.")
    @web_ns.doc(params={"task_id": {"description": "Task ID to stop", "type": "string", "required": True}})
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
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode not in {AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT}:
            raise NotChatAppError()

        AppTaskService.stop_task(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            task_id=task_id,
            invoke_from=InvokeFrom.WEB_APP,
            user_id=end_user.id,
            app_mode=app_mode,
        )

        return SimpleResultResponse(result="success").model_dump(mode="json"), 200
