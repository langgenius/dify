import json
import logging
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import contextmanager
from http import HTTPStatus
from typing import Any, Literal, NoReturn, Protocol, runtime_checkable
from uuid import UUID

from flask import Response, has_request_context, request
from flask_restx import Resource
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, InternalServerError, NotFound

import services
from clients.agent_backend import AgentBackendError, backend_error_http_relay
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import AgentId, PlainApp, RBACCheck
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import (
    AgentPreviewUnavailableError,
    AppUnavailableError,
    CompletionRequestError,
    ConversationCompletedError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
)
from controllers.console.app.wraps import get_app_model, with_session
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import (
    RBACPermission,
    account_initialization_required,
    edit_permission_required,
    model_validate,
    rbac_permission_required,
    setup_required,
    with_current_user,
    with_current_user_id,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.agent.workspace import AgentWorkspaceError
from core.app.entities.app_invoke_entities import InvokeFrom
from core.errors.error import (
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from core.helper.trace_id_helper import get_external_trace_id
from core.logging.context import get_request_id, get_trace_id
from extensions.ext_application_services import application_services
from graphon.model_runtime.errors.invoke import (
    InvokeAuthorizationError,
    InvokeError,
)
from graphon.model_runtime.errors.invoke import (
    InvokeRateLimitError as ModelInvokeRateLimitError,
)
from libs import helper
from libs.exception import BaseHTTPException, RelayedHTTPError
from libs.external_api import error_responses
from libs.helper import uuid_value
from libs.login import login_required
from machinery.context import RequestContext
from models import Account
from models.account import TenantAccountRole
from models.agent import AgentConfigDraftType
from models.model import App, AppMode
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.console_runtime import (
    AgentConsoleBlockingUnsupportedError,
    AgentConsoleConversationMissingError,
    AgentConsolePreviewDisabledError,
)
from services.agent.errors import AgentNotFoundError
from services.app_task_service import AppTaskService
from services.errors.llm import InvokeRateLimitError

logger = logging.getLogger(__name__)
_AGENT_EDIT_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


@runtime_checkable
class _ClosableStream(Protocol):
    def close(self) -> None: ...


class AgentChatConversationNotFoundError(BaseHTTPException):
    """Preserve the Console's not-found response for an unavailable debug conversation."""

    error_code = "not_found"
    description = "Conversation Not Exists."
    code = HTTPStatus.NOT_FOUND


class BaseMessagePayload(BaseModel):
    inputs: dict[str, Any]
    # Agent Apps (AppMode.AGENT) derive their model + prompt from the bound Agent
    # Soul, so no override ``model_config`` is sent; chat / agent-chat / completion
    # debugging still pass it. Optional here, required in practice by those modes
    # downstream when their config is built from args.
    model_config_data: dict[str, Any] = Field(
        default_factory=dict,
        alias="model_config",
    )
    files: list[Any] | None = Field(
        default=None,
        description="Uploaded files",
    )
    response_mode: Literal["blocking", "streaming"] = Field(default="blocking", description="Response mode")
    retriever_from: str = Field(default="dev", description="Retriever source")


class CompletionMessagePayload(BaseMessagePayload):
    query: str = Field(default="", description="Query text")


class ChatMessagePayload(BaseMessagePayload):
    query: str = Field(..., description="User query")
    conversation_id: str | None = Field(default=None, description="Conversation ID")
    parent_message_id: str | None = Field(default=None, description="Parent message ID")
    draft_type: Literal["draft", "debug_build"] = Field(
        default="draft",
        description="Agent App debug config source. Use debug_build while the Agent is in build mode.",
    )

    @field_validator("conversation_id", "parent_message_id")
    @classmethod
    def validate_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return uuid_value(value)


def _is_explicit_blocking_request(raw_payload: object, payload: ChatMessagePayload) -> bool:
    """Distinguish an explicit blocking request from the legacy payload default."""
    return isinstance(raw_payload, dict) and "response_mode" in raw_payload and payload.response_mode == "blocking"


register_schema_models(console_ns, CompletionMessagePayload, ChatMessagePayload)
register_response_schema_models(console_ns, SimpleResultResponse)


# define completion message api for user
@console_ns.route("/apps/<uuid:app_id>/completion-messages")
class CompletionMessageApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.doc("create_completion_message")
    @console_ns.doc(description="Generate completion message for debugging")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[CompletionMessagePayload.__name__])
    @console_ns.response(200, "Completion generated successfully")
    @console_ns.response(400, "Invalid request parameters")
    @console_ns.response(404, "App not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @rbac_permission_required(RBACCheck(RBACPermission.APP_TEST_AND_RUN, PlainApp()))
    @with_session
    @get_app_model(mode=AppMode.COMPLETION)
    @model_validate(CompletionMessagePayload)
    def post(self, req_data: CompletionMessagePayload, session: Session, current_user: Account, app_model: App):
        args = req_data.model_dump(exclude_none=True, by_alias=True)

        streaming = req_data.response_mode != "blocking"
        args["auto_generate_name"] = False

        try:
            response = application_services().app_generation.generate(
                session=session,
                app_model=app_model,
                user=current_user,
                args=args,
                invoke_from=InvokeFrom.DEBUGGER,
                streaming=streaming,
            )

            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except services.errors.conversation.ConversationNotExistsError as caught_error:
            raise NotFound("Conversation Not Exists.") from caught_error
        except services.errors.conversation.ConversationCompletedError as caught_error:
            raise ConversationCompletedError() from caught_error
        except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
            logger.exception("App model config broken.")
            raise AppUnavailableError() from caught_error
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


@console_ns.route("/apps/<uuid:app_id>/completion-messages/<string:task_id>/stop")
class CompletionMessageStopApi(Resource):
    @console_ns.doc("stop_completion_message")
    @console_ns.doc(description="Stop a running completion message generation")
    @console_ns.doc(params={"app_id": "Application ID", "task_id": "Task ID to stop"})
    @console_ns.response(200, "Task stopped successfully", console_ns.models[SimpleResultResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user_id
    @get_app_model(mode=AppMode.COMPLETION)
    def post(self, current_user_id: str, app_model: App, task_id: str):
        AppTaskService.stop_task(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            task_id=task_id,
            invoke_from=InvokeFrom.DEBUGGER,
            user_id=current_user_id,
            app_mode=AppMode.value_of(app_model.mode),
        )

        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route("/apps/<uuid:app_id>/chat-messages")
class ChatMessageApi(Resource):
    @error_responses(
        AgentNotFoundError,
        AgentPreviewUnavailableError,
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        RelayedHTTPError,
    )
    @console_ns.doc("create_chat_message")
    @console_ns.doc(description="Generate chat message for debugging")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[ChatMessagePayload.__name__])
    @console_ns.response(200, "Chat message generated successfully")
    @console_ns.response(400, "Invalid request parameters")
    @console_ns.response(404, "App or conversation not found")
    @setup_required
    @login_required
    @account_initialization_required
    @edit_permission_required
    @with_current_user
    @rbac_permission_required(RBACCheck(RBACPermission.APP_TEST_AND_RUN, PlainApp()))
    @with_session
    @get_app_model(mode=[AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.AGENT])
    def post(self, session: Session, current_user: Account, app_model: App):
        return _create_chat_message(session=session, current_user=current_user, app_model=app_model)


@console_ns.route("/agent/<uuid:agent_id>/chat-messages")
class AgentChatMessageApi(Resource):
    @error_responses(
        AgentNotFoundError,
        AgentPreviewUnavailableError,
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        RelayedHTTPError,
    )
    @console_ns.doc("create_agent_chat_message")
    @console_ns.doc(description="Generate an Agent App chat message for debugging")
    @console_ns.doc(params={"agent_id": "Agent ID"})
    @console_ns.expect(console_ns.models[ChatMessagePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Chat message generated successfully")
    @console_ns.response(HTTPStatus.BAD_REQUEST, "Invalid request parameters")
    @console_ns.response(HTTPStatus.NOT_FOUND, "Agent or conversation not found")
    @console_account_admission(
        allowed_roles=_AGENT_EDIT_ROLES, rbac_checks=[RBACCheck(RBACPermission.AGENT_TEST_AND_RUN, AgentId())]
    )
    def post(self, context: RequestContext, agent_id: UUID) -> Response:
        """Start the admitted Agent's debug conversation and preflight its stream before responding."""
        raw = console_ns.payload or {}
        payload = ChatMessagePayload.model_validate(raw)
        if _is_explicit_blocking_request(raw, payload):
            raise BadRequest("Agent App only supports streaming response mode.")
        args = payload.model_dump(exclude_none=True, by_alias=True)
        args.update(response_mode="streaming", auto_generate_name=False)
        trace_id = get_external_trace_id(request)
        if trace_id:
            args["external_trace_id"] = trace_id
        with _chat_generation_errors():
            stream = application_services().agent_apps.runtime.generate_chat(
                context,
                str(agent_id),
                args=args,
                draft_type=AgentConfigDraftType(payload.draft_type),
                conversation_id=payload.conversation_id,
            )
        # response-contract:ignore compact_generate_response
        return helper.compact_generate_response(_raise_agent_stream_error_before_response(stream))


@console_ns.route("/agent/<uuid:agent_id>/build-chat/finalize")
class AgentBuildChatFinalizeApi(Resource):
    @error_responses(
        AgentNotFoundError,
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        RelayedHTTPError,
    )
    @console_ns.doc("finalize_agent_build_chat")
    @console_ns.doc(description="Finalize Build chat synchronously without recording a chat message")
    @console_ns.doc(params={"agent_id": "Agent ID"})
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_ns.response(HTTPStatus.BAD_REQUEST, "Invalid request parameters")
    @console_ns.response(HTTPStatus.NOT_FOUND, "Agent, build draft, or conversation not found")
    @console_account_admission(
        allowed_roles=_AGENT_EDIT_ROLES, rbac_checks=[RBACCheck(RBACPermission.AGENT_TEST_AND_RUN, AgentId())]
    )
    def post(self, context: RequestContext, agent_id: UUID) -> tuple[dict[str, str], HTTPStatus]:
        """Finalize the admitted account's Build draft and return success without creating a chat message."""
        default_error_message = "Build chat finalization failed."
        external_trace_id = get_external_trace_id(request)
        resolved_conversation_id: str | None = None

        def remember_conversation_id(conversation_id: str) -> None:
            nonlocal resolved_conversation_id
            resolved_conversation_id = conversation_id

        with _chat_generation_errors(
            default_agent_error_message=default_error_message,
            conversation_id_getter=lambda: resolved_conversation_id,
        ):
            try:
                application_services().agent_apps.runtime.finalize_build_chat(
                    context,
                    str(agent_id),
                    external_trace_id=external_trace_id,
                    on_conversation_resolved=remember_conversation_id,
                )
            except AgentWorkspaceError as e:
                raise CompletionRequestError(str(e) or default_error_message) from e
        return {"result": "success"}, HTTPStatus.OK


@console_ns.route("/apps/<uuid:app_id>/chat-messages/<string:task_id>/stop")
class ChatMessageStopApi(Resource):
    @console_ns.doc("stop_chat_message")
    @console_ns.doc(description="Stop a running chat message generation")
    @console_ns.doc(params={"app_id": "Application ID", "task_id": "Task ID to stop"})
    @console_ns.response(200, "Task stopped successfully", console_ns.models[SimpleResultResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user_id
    @get_app_model(mode=[AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT])
    def post(self, current_user_id: str, app_model: App, task_id: str):
        return _stop_chat_message(current_user_id=current_user_id, app_model=app_model, task_id=task_id)


@console_ns.route("/agent/<uuid:agent_id>/chat-messages/<string:task_id>/stop")
class AgentChatMessageStopApi(Resource):
    @error_responses(AgentNotFoundError)
    @console_ns.doc("stop_agent_chat_message")
    @console_ns.doc(description="Stop a running Agent App chat message generation")
    @console_ns.doc(params={"agent_id": "Agent ID", "task_id": "Task ID to stop"})
    @console_ns.response(HTTPStatus.OK, "Task stopped successfully", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(rbac_checks=[RBACCheck(RBACPermission.AGENT_TEST_AND_RUN, AgentId())])
    def post(self, context: RequestContext, agent_id: UUID, task_id: str) -> tuple[dict[str, str], HTTPStatus]:
        """Stop a task owned by the admitted account after resolving the Agent's runtime App."""
        try:
            application_services().agent_apps.access.resolve_runtime_app_id(context, str(agent_id))
        except AgentAppNotFoundError as exc:
            raise AgentNotFoundError from exc
        application_services().app_tasks.stop_task(task_id, InvokeFrom.DEBUGGER, context.account_id)
        return {"result": "success"}, HTTPStatus.OK


def _create_chat_message(*, session: Session, current_user: Account, app_model: App):
    """Generate debug chat for an admitted App; Agent generation always streams."""
    raw_payload = console_ns.payload or {}
    args_model = ChatMessagePayload.model_validate(raw_payload)
    args = args_model.model_dump(exclude_none=True, by_alias=True)
    args["auto_generate_name"] = False

    external_trace_id = get_external_trace_id(request)
    if external_trace_id:
        args["external_trace_id"] = external_trace_id

    if AppMode.value_of(app_model.mode) == AppMode.AGENT:
        args["response_mode"] = "streaming"
        with _chat_generation_errors():
            stream = application_services().agent_apps.runtime.generate_chat_for_app(
                session=session,
                app_model=app_model,
                user=current_user,
                args=args,
                draft_type=AgentConfigDraftType(args_model.draft_type),
                conversation_id=args_model.conversation_id,
                blocking_requested=_is_explicit_blocking_request(raw_payload, args_model),
            )
        return helper.compact_generate_response(_raise_agent_stream_error_before_response(stream))

    return _generate_chat_message_response(
        session=session,
        current_user=current_user,
        app_model=app_model,
        args=args,
        streaming=args_model.response_mode != "blocking",
    )


def _relay_error_details(
    *,
    conversation_id: str | None = None,
    payload: Mapping[str, Any] | None = None,
) -> dict[str, str] | None:
    """Collect non-empty correlation IDs from request context and any SSE error payload."""
    details: dict[str, str] = {}
    if payload is not None:
        for key in ("conversation_id", "message_id", "task_id"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                details[key] = value
    if "conversation_id" not in details and conversation_id:
        details["conversation_id"] = conversation_id
    trace_id = (get_external_trace_id(request) if has_request_context() else None) or get_trace_id()
    if trace_id:
        details["trace_id"] = trace_id
    request_id = get_request_id()
    if request_id:
        details["request_id"] = request_id
    return details or None


def _raise_http_error_from_sse_error(payload: Mapping[str, Any], *, fallback_message: str) -> NoReturn:
    """Relay a parsed SSE error with valid status/code/message and existing correlation IDs only.

    Invalid fields use boundary defaults.
    """
    status = payload.get("status")
    code = payload.get("code")
    message = payload.get("message")
    details = _relay_error_details(payload=payload)
    raise RelayedHTTPError(
        status=status if isinstance(status, int) and not isinstance(status, bool) else 400,
        error_code=code if isinstance(code, str) and code else "completion_request_error",
        message=message if isinstance(message, str) and message else fallback_message,
        details=details,
    )


def _generate_chat_message(
    *,
    session: Session,
    current_user: Account,
    app_model: App,
    args: dict[str, Any],
    streaming: bool,
):
    """Generate an admitted Console chat request using the shared error contract."""
    with _chat_generation_errors():
        return application_services().app_generation.generate(
            session=session,
            app_model=app_model,
            user=current_user,
            args=args,
            invoke_from=InvokeFrom.DEBUGGER,
            streaming=streaming,
        )


@contextmanager
def _chat_generation_errors(
    *,
    default_agent_error_message: str = "Agent request failed.",
    conversation_id_getter: Callable[[], str | None] | None = None,
) -> Generator[None]:
    """Translate synchronous chat and finalization failures to Console response errors.

    Configuration ValueErrors propagate. Model-runtime rate limits relay as 429
    ``rate_limit_error`` and downstream Agent backend failures selected by
    ``backend_error_http_relay`` relay their HTTP status, error code, and correlation
    IDs through ``RelayedHTTPError`` (matching ``AppGenerateResponseConverter._error_to_stream_response``).
    Empty backend errors use the supplied fallback; synchronous workspace persistence errors
    remain 500 unless translated by the caller.
    """

    def correlation_details() -> dict[str, str] | None:
        conversation_id = conversation_id_getter() if conversation_id_getter is not None else None
        return _relay_error_details(conversation_id=conversation_id)

    try:
        yield
    except AgentConsoleConversationMissingError as exc:
        raise AgentChatConversationNotFoundError from exc
    except AgentConsolePreviewDisabledError as exc:
        raise AgentPreviewUnavailableError from exc
    except AgentConsoleBlockingUnsupportedError as exc:
        raise BadRequest("Agent App only supports streaming response mode.") from exc
    except services.errors.conversation.ConversationNotExistsError as caught_error:
        raise NotFound("Conversation Not Exists.") from caught_error
    except services.errors.conversation.ConversationCompletedError as caught_error:
        raise ConversationCompletedError() from caught_error
    except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
        logger.exception("App model config broken.")
        raise AppUnavailableError() from caught_error
    except ProviderTokenNotInitError as ex:
        raise ProviderNotInitializeError(ex.description) from ex
    except QuotaExceededError as caught_error:
        raise ProviderQuotaExceededError() from caught_error
    except ModelCurrentlyNotSupportError as caught_error:
        raise ProviderModelCurrentlyNotSupportError() from caught_error
    except InvokeRateLimitError as ex:
        raise InvokeRateLimitHttpError(ex.description) from ex
    except AgentAppNotFoundError as exc:
        raise AgentNotFoundError from exc
    except AgentNotFoundError:
        raise
    except CompletionRequestError:
        raise
    except InvokeAuthorizationError as e:
        raise CompletionRequestError("Incorrect API key provided") from e
    except ModelInvokeRateLimitError as e:
        raise RelayedHTTPError(
            status=int(HTTPStatus.TOO_MANY_REQUESTS),
            error_code="rate_limit_error",
            message=e.description or str(e) or InvokeRateLimitHttpError.description or "Rate Limit Error",
            details=correlation_details(),
        ) from e
    except InvokeError as e:
        raise CompletionRequestError(e.description) from e
    except AgentBackendError as e:
        relayed = backend_error_http_relay(e)
        if relayed is not None:
            status, error_code = relayed
            raise RelayedHTTPError(
                status=status,
                error_code=error_code,
                message=str(e) or default_agent_error_message,
                details=correlation_details(),
            ) from e
        raise CompletionRequestError(str(e) or default_agent_error_message) from e
    except ValueError:
        raise
    except Exception as e:
        logger.exception("internal server error.")
        raise InternalServerError() from e


def _generate_chat_message_response(
    *,
    session: Session,
    current_user: Account,
    app_model: App,
    args: dict[str, Any],
    streaming: bool,
):
    response = _generate_chat_message(
        session=session,
        current_user=current_user,
        app_model=app_model,
        args=args,
        streaming=streaming,
    )
    return helper.compact_generate_response(response)


def _stop_chat_message(*, current_user_id: str, app_model: App, task_id: str):
    AppTaskService.stop_task(
        tenant_id=app_model.tenant_id,
        app_id=app_model.id,
        task_id=task_id,
        invoke_from=InvokeFrom.DEBUGGER,
        user_id=current_user_id,
        app_mode=AppMode.value_of(app_model.mode),
    )

    return SimpleResultResponse(result="success").model_dump(mode="json"), 200


def _raise_agent_stream_error_before_response(response):
    """Surface immediate Agent App stream errors as HTTP errors before SSE starts.

    The shared streaming helper always returns HTTP 200 once the SSE response is
    created. Agent v2 configuration errors, such as an invalid model API key,
    can be the first real stream event after the initial ping; pre-reading that
    first non-ping event lets the console API relay the downstream error status,
    code and existing correlation IDs before committing the SSE response.
    """
    if isinstance(response, Mapping):
        return response

    buffered: list[str] = []
    iterator = iter(response)
    while True:
        try:
            chunk = next(iterator)
        except StopIteration:
            return iter(buffered)

        if not isinstance(chunk, str):
            return _prepend_stream_chunks(buffered, chunk, iterator)

        if _is_sse_ping(chunk):
            buffered.append(chunk)
            continue

        error_payload = _extract_sse_error_payload(chunk)
        if error_payload is not None:
            if isinstance(response, _ClosableStream):
                response.close()
            _raise_http_error_from_sse_error(error_payload, fallback_message="Agent App chat failed.")

        return _prepend_stream_chunks(buffered, chunk, iterator)


def _prepend_stream_chunks(buffered: list[Any], first: Any, iterator: Iterator[Any]) -> Generator[Any]:
    yield from buffered
    yield first
    yield from iterator


def _is_sse_ping(chunk: str) -> bool:
    return chunk.strip() == "event: ping"


def _extract_sse_error_payload(chunk: str) -> dict[str, Any] | None:
    for raw_event in chunk.split("\n\n"):
        data_lines: list[str] = []
        for line in raw_event.splitlines():
            if line.startswith("data: "):
                data_lines.append(line.removeprefix("data: "))
        if not data_lines:
            continue
        try:
            payload = json.loads("\n".join(data_lines))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("event") == "error":
            return payload
    return None
