import contextlib
import json
import logging
from collections.abc import Generator, Iterable
from copy import deepcopy
from datetime import UTC, datetime
from mimetypes import guess_type
from typing import Any

from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import ToolInvoked, json_safe
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session
from yarl import URL

from core.app.entities.app_invoke_entities import InvokeFrom
from core.callback_handler.agent_tool_callback_handler import DifyAgentCallbackHandler
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.tools.__base.tool import Tool
from core.tools.entities.tool_entities import (
    ToolInvokeMessage,
    ToolInvokeMessageBinary,
    ToolInvokeMeta,
    ToolParameter,
)
from core.tools.errors import (
    ToolEngineInvokeError,
    ToolInvokeError,
    ToolNotFoundError,
    ToolNotSupportedError,
    ToolParameterValidationError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.tools.utils.message_transformer import ToolFileMessageTransformer, safe_json_value
from graphon.file import FileTransferMethod, FileType
from libs.datetime_utils import utc_now
from models.enums import CreatorUserRole, MessageFileBelongsTo
from models.model import Message
from services.app.generation.ports import MessageFileWriter
from services.tools.workflow.contracts import NestedWorkflowTool

logger = logging.getLogger(__name__)

_tool_parameters_adapter: TypeAdapter[dict[str, Any]] = TypeAdapter(dict[str, Any])


def _legacy_parameter_text(raw: str) -> str:
    """Reproduce the pre-adapter message text, which interpolated the parsed value.

    The old handler parsed the string in place before raising, so the message showed
    the parsed value for valid JSON and the raw string otherwise. Parsing here is for
    the message only; the value that reaches the tool is decided by the adapter above.
    """
    with contextlib.suppress(Exception):
        return str(json.loads(raw))
    return raw


class ToolEngine:
    """
    Tool runtime engine take care of the tool executions.
    """

    @staticmethod
    def agent_invoke(
        session: Session,
        tool: Tool,
        tool_parameters: str | dict[str, Any],
        user_id: str,
        tenant_id: str,
        message: Message,
        invoke_from: InvokeFrom,
        agent_tool_callback: DifyAgentCallbackHandler,
        trace_scope: TraceScope | None,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
        *,
        records: MessageFileWriter,
    ) -> tuple[str, list[str], ToolInvokeMeta]:
        """
        Agent invokes the tool with the given arguments.

        Preconditions: ``session`` is owned by the caller for this invocation;
        ``trace_scope`` is the invocation's scope, or ``None`` when nothing
        consumes its events.
        Postconditions: Return the observation, committed message file IDs,
        and invocation meta. Only a completed tool call emits one
        ``ToolInvoked`` event, after ``records`` commits its message files and
        carrying the meta's tool config, error, and time cost. A raised tool or
        engine error is returned as an error observation and meta and emits no
        event; tracing failures never fail the tool call.
        """
        # check if arguments is a string
        if isinstance(tool_parameters, str):
            # check if this tool has only one parameter
            parameters = [
                parameter
                for parameter in tool.get_runtime_parameters()
                if parameter.form == ToolParameter.ToolParameterForm.LLM
            ]
            if parameters and len(parameters) == 1:
                tool_parameters = {parameters[0].name: tool_parameters}
            else:
                raw_parameters = tool_parameters
                try:
                    tool_parameters = _tool_parameters_adapter.validate_json(tool_parameters)
                except ValidationError:
                    raise ValueError(
                        f"tool_parameters should be a dict, but got a string: {_legacy_parameter_text(raw_parameters)}"
                    ) from None

        try:
            # hit the callback handler
            agent_tool_callback.on_tool_start(tool_name=tool.entity.identity.name, tool_inputs=tool_parameters)

            started_at = utc_now()
            messages = ToolEngine._invoke(
                session=session,
                tool=tool,
                tool_parameters=tool_parameters,
                user_id=user_id,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
            )
            invocation_meta_dict: dict[str, ToolInvokeMeta] = {}

            def message_callback(
                invocation_meta_dict: dict[str, ToolInvokeMeta],
                messages: Generator[ToolInvokeMessage | ToolInvokeMeta],
            ):
                for message in messages:
                    if isinstance(message, ToolInvokeMeta):
                        invocation_meta_dict["meta"] = message
                    else:
                        yield message

            messages = ToolFileMessageTransformer.transform_tool_invoke_messages(
                messages=message_callback(invocation_meta_dict, messages),
                user_id=user_id,
                tenant_id=tenant_id,
                conversation_id=message.conversation_id,
            )

            message_list = list(messages)

            # extract binary data from tool invoke message
            binary_files = ToolEngine._extract_tool_response_binary_and_text(message_list)
            # create message file
            message_files = ToolEngine._create_message_files(
                tool_messages=binary_files,
                agent_message=message,
                invoke_from=invoke_from,
                user_id=user_id,
                records=records,
                tenant_id=tenant_id,
            )

            plain_text = ToolEngine.tool_response_to_str(message_list)

            meta = invocation_meta_dict["meta"]

            # hit the callback handler
            agent_tool_callback.on_tool_end(
                tool_name=tool.entity.identity.name,
                tool_inputs=tool_parameters,
                tool_outputs=plain_text,
            )
            if trace_scope is not None:
                trace_scope.emit(
                    ToolInvoked(
                        message_id=message.id,
                        tool_name=tool.entity.identity.name,
                        tool_inputs={key: json_safe(value) for key, value in tool_parameters.items()},
                        tool_outputs=plain_text,
                        tool_config={key: json_safe(value) for key, value in (meta.tool_config or {}).items()},
                        error=meta.error,
                        time_cost=meta.time_cost,
                        started_at=started_at,
                        ended_at=utc_now(),
                    )
                )

            # transform tool invoke message to get LLM friendly message
            return plain_text, message_files, meta
        except ToolProviderCredentialValidationError as e:
            logger.error(e, exc_info=True)
            error_response = "Please check your tool provider credentials"
            agent_tool_callback.on_tool_error(e)
        except (ToolNotFoundError, ToolNotSupportedError, ToolProviderNotFoundError) as e:
            error_response = f"there is not a tool named {tool.entity.identity.name}"
            logger.error(e, exc_info=True)
            agent_tool_callback.on_tool_error(e)
        except ToolParameterValidationError as e:
            error_response = f"tool parameters validation error: {e}, please check your tool parameters"
            agent_tool_callback.on_tool_error(e)
            logger.error(e, exc_info=True)
        except ToolInvokeError as e:
            error_response = f"tool invoke error: {e}"
            agent_tool_callback.on_tool_error(e)
            logger.error(e, exc_info=True)
        except ToolEngineInvokeError as e:
            meta = e.meta
            error_response = f"tool invoke error: {meta.error}"
            agent_tool_callback.on_tool_error(e)
            logger.error(e, exc_info=True)
            return error_response, [], meta
        except Exception as e:
            error_response = f"unknown error: {e}"
            agent_tool_callback.on_tool_error(e)
            logger.error(e, exc_info=True)

        return error_response, [], ToolInvokeMeta.error_instance(error_response)

    @staticmethod
    def generic_invoke(
        session: Session,
        tool: Tool,
        tool_parameters: dict[str, Any],
        user_id: str,
        workflow_tool_callback: DifyWorkflowCallbackHandler,
        workflow_call_depth: int,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        """
        Invoke an API-owned provider without carrying a database transaction.
        """
        try:
            # hit the callback handler
            workflow_tool_callback.on_tool_start(tool_name=tool.entity.identity.name, tool_inputs=tool_parameters)

            if isinstance(tool, NestedWorkflowTool):
                tool.workflow_call_depth = workflow_call_depth + 1

            if tool.runtime and tool.runtime.runtime_parameters:
                tool_parameters = {**tool.runtime.runtime_parameters, **tool_parameters}

            response = tool.invoke(
                session=session,
                user_id=user_id,
                tool_parameters=tool_parameters,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
            )

            # hit the callback handler
            response = workflow_tool_callback.on_tool_execution(
                tool_name=tool.entity.identity.name,
                tool_inputs=tool_parameters,
                tool_outputs=response,
            )

            return response
        except Exception as e:
            workflow_tool_callback.on_tool_error(e)
            raise e

    @staticmethod
    def _invoke(
        session: Session,
        tool: Tool,
        tool_parameters: dict[str, Any],
        user_id: str,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage | ToolInvokeMeta]:
        """
        Invoke the tool with the given arguments.
        """
        started_at = datetime.now(UTC)
        meta = ToolInvokeMeta(
            time_cost=0.0,
            error=None,
            tool_config={
                "tool_name": tool.entity.identity.name,
                "tool_provider": tool.entity.identity.provider,
                "tool_provider_type": tool.tool_provider_type().value,
                "tool_parameters": deepcopy(tool.runtime.runtime_parameters),
                "tool_icon": tool.entity.identity.icon,
            },
        )
        try:
            yield from tool.invoke(
                session=session,
                user_id=user_id,
                tool_parameters=tool_parameters,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
            )
        except Exception as e:
            meta.error = str(e)
            raise ToolEngineInvokeError(meta) from e
        finally:
            ended_at = datetime.now(UTC)
            meta.time_cost = (ended_at - started_at).total_seconds()
            yield meta

    @staticmethod
    def _text_message_url(message: object) -> str:
        if not isinstance(message, ToolInvokeMessage.TextMessage):
            raise TypeError(f"Expected TextMessage, got {type(message).__name__}")
        return message.text

    @staticmethod
    def tool_response_to_str(tool_response: list[ToolInvokeMessage]) -> str:
        """Convert tool invoke messages into the plain-text observation shown to the model/user."""
        parts: list[str] = []
        json_parts: list[str] = []

        for response in tool_response:
            if response.type == ToolInvokeMessage.MessageType.TEXT:
                parts.append(ToolEngine._text_message_url(response.message))
            elif response.type == ToolInvokeMessage.MessageType.LINK:
                parts.append(
                    f"result link: {ToolEngine._text_message_url(response.message)}." + " please tell user to check it."
                )
            elif response.type in {ToolInvokeMessage.MessageType.IMAGE_LINK, ToolInvokeMessage.MessageType.IMAGE}:
                parts.append(
                    "image has been created and sent to user already, "
                    + "you do not need to create it, just tell the user to check it now."
                )
            elif response.type == ToolInvokeMessage.MessageType.JSON:
                if not isinstance(response.message, ToolInvokeMessage.JsonMessage):
                    raise TypeError(f"Expected JsonMessage, got {type(response.message).__name__}")
                json_message = response.message
                if json_message.suppress_output:
                    continue
                json_parts.append(
                    json.dumps(
                        safe_json_value(json_message.json_object),
                        ensure_ascii=False,
                    )
                )
            elif response.type == ToolInvokeMessage.MessageType.VARIABLE:
                continue
            else:
                parts.append(str(response.message))

        # Add JSON parts, avoiding duplicates from text parts.
        if json_parts:

            def normalize_json(text: str) -> str:
                try:
                    return json.dumps(json.loads(text), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                except (ValueError, RecursionError):
                    return text

            existing_parts = {normalize_json(p) for p in parts}
            parts.extend(p for p in json_parts if normalize_json(p) not in existing_parts)

        return "".join(parts)

    @staticmethod
    def _extract_tool_response_binary_and_text(
        tool_response: list[ToolInvokeMessage],
    ) -> Generator[ToolInvokeMessageBinary]:
        """
        Extract tool response binary
        """
        for response in tool_response:
            if response.type in {
                ToolInvokeMessage.MessageType.IMAGE_LINK,
                ToolInvokeMessage.MessageType.IMAGE,
                ToolInvokeMessage.MessageType.BINARY_LINK,
            }:
                mimetype = None
                if not response.meta:
                    raise ValueError("missing meta data")
                if response.meta.get("mime_type"):
                    mimetype = response.meta.get("mime_type")
                else:
                    with contextlib.suppress(Exception):
                        url = URL(ToolEngine._text_message_url(response.message))
                        extension = url.suffix
                        guess_type_result, _ = guess_type(f"a{extension}")
                        if guess_type_result:
                            mimetype = guess_type_result

                if not mimetype:
                    mimetype = (
                        "image/jpeg"
                        if response.type != ToolInvokeMessage.MessageType.BINARY_LINK
                        else "application/octet-stream"
                    )

                yield ToolInvokeMessageBinary(
                    # a meta that carries ``mime_type: None`` must behave like a missing key
                    mimetype=response.meta.get("mime_type") or mimetype,
                    url=ToolEngine._text_message_url(response.message),
                )
            elif response.type == ToolInvokeMessage.MessageType.BLOB:
                if not response.meta:
                    raise ValueError("missing meta data")

                yield ToolInvokeMessageBinary(
                    mimetype=response.meta.get("mime_type") or "application/octet-stream",
                    url=ToolEngine._text_message_url(response.message),
                )
            elif response.type == ToolInvokeMessage.MessageType.LINK:
                # check if there is a mime type in meta
                if response.meta and "mime_type" in response.meta:
                    yield ToolInvokeMessageBinary(
                        mimetype=response.meta.get("mime_type") or "application/octet-stream",
                        url=ToolEngine._text_message_url(response.message),
                    )

    @staticmethod
    def _create_message_files(
        tool_messages: Iterable[ToolInvokeMessageBinary],
        agent_message: Message,
        invoke_from: InvokeFrom,
        user_id: str,
        *,
        tenant_id: str,
        records: MessageFileWriter,
    ) -> list[str]:
        """Prepare tool attachments, then commit them through the invocation's message store."""
        files = [
            {
                "type": ToolEngine._resolve_tool_file_type(message),
                "transfer_method": FileTransferMethod.TOOL_FILE,
                "belongs_to": MessageFileBelongsTo.ASSISTANT,
                "url": message.url,
                "upload_file_id": message.url.split("/")[-1].split(".")[0],
                "created_by_role": CreatorUserRole.ACCOUNT
                if invoke_from in {InvokeFrom.EXPLORE, InvokeFrom.DEBUGGER}
                else CreatorUserRole.END_USER,
                "created_by": user_id,
            }
            for message in tool_messages
        ]
        if not files:
            return []
        return records.create_message_files(tenant_id=tenant_id, message_id=agent_message.id, files=files)

    @staticmethod
    def _resolve_tool_file_type(message: ToolInvokeMessageBinary) -> FileType:
        if "image" in message.mimetype:
            return FileType.IMAGE
        elif "video" in message.mimetype:
            return FileType.VIDEO
        elif "audio" in message.mimetype:
            return FileType.AUDIO
        elif "text" in message.mimetype or "pdf" in message.mimetype:
            return FileType.DOCUMENT
        else:
            return FileType.CUSTOM
