"""Adapt Agent tool declarations to the API tool runtime and its domain errors."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from urllib.parse import urlsplit

from dify_agent.agent_stub.protocol import AgentStubFileMapping, format_media_observation

from core.agent.entities import AgentToolEntity
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolInvokeMessage, ToolProviderType
from core.tools.errors import (
    ToolInvokeError,
    ToolNotFoundError,
    ToolNotSupportedError,
    ToolParameterValidationError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow.file_reference import build_file_reference, is_canonical_file_reference
from graphon.file import File, FileTransferMethod
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.entities.agent_tool_inner import AgentToolInvokeRequest, AgentToolInvokeResponse
from services.errors.agent_tool_inner import AgentToolInnerServiceError
from services.tools.tool_engine import ToolEngine
from services.tools.tool_manager import ToolManager
from services.workflow.execution.ports import WorkflowRuntime
from services.workflow.variable_contracts import WorkflowExecutionVariables

type ToolFileMetadataReader = Callable[[str, set[str]], Mapping[str, tuple[str, str, str, int]]]

_TOOL_FILE_LINK_TYPES = frozenset(
    {
        ToolInvokeMessage.MessageType.IMAGE_LINK,
        ToolInvokeMessage.MessageType.BINARY_LINK,
        ToolInvokeMessage.MessageType.LINK,
    }
)


class AgentToolInvocationGateway:
    """Invoke one API-owned Agent tool declaration, including explicit plugin-via-core calls."""

    def __init__(
        self,
        *,
        variables: WorkflowExecutionVariables,
        runtime: WorkflowRuntime,
        load_tool_files: ToolFileMetadataReader,
    ) -> None:
        self._load_tool_files = load_tool_files
        self._variables = variables
        self._runtime = runtime

    def invoke(self, request: AgentToolInvokeRequest) -> AgentToolInvokeResponse:
        agent_tool = AgentToolEntity(
            provider_type=ToolProviderType.value_of(request.tool.provider_type),
            provider_id=request.tool.provider_id,
            tool_name=request.tool.tool_name,
            tool_parameters=dict(request.tool.runtime_parameters),
            credential_id=request.tool.credential_id,
        )
        try:
            dify_run_context = DifyRunContext(
                tenant_id=request.caller.tenant_id,
                app_id=request.caller.app_id,
                user_id=request.caller.user_id,
                user_from=UserFrom(request.caller.user_from),
                invoke_from=InvokeFrom.value_of(request.caller.invoke_from),
                trace_session_id=request.caller.trace_session_id,
            )
            tool_runtime = ToolManager.get_agent_tool_runtime(
                tool_providers=self._runtime.tool_providers,
                workflow_queries=self._runtime.tools,
                workflow_runtime=self._runtime,
                draft_variable_saver=self._variables.saver_factory,
                tenant_id=request.caller.tenant_id,
                app_id=request.caller.app_id,
                agent_tool=agent_tool,
                user_id=request.caller.user_id,
                invoke_from=dify_run_context.invoke_from,
                variable_pool=None,
                allow_file_parameters=True,
                use_default_for_missing_form_parameters=True,
            )
            tool_runtime.runtime.dify_run_context = dify_run_context
            tool_runtime.runtime.tool_invoke_from = (
                ToolInvokeFrom.WORKFLOW if request.caller.workflow_id is not None else ToolInvokeFrom.AGENT
            )
            with closing(
                self._runtime.tool_invoker(
                    tool=tool_runtime,
                    tool_parameters=dict(request.tool.tool_parameters),
                    user_id=request.caller.user_id,
                    workflow_tool_callback=DifyWorkflowCallbackHandler(),
                    workflow_call_depth=0,
                    conversation_id=request.caller.conversation_id,
                    app_id=request.caller.app_id,
                )
            ) as messages:
                with closing(
                    ToolFileMessageTransformer.transform_tool_invoke_messages(
                        messages=messages,
                        user_id=request.caller.user_id,
                        tenant_id=request.caller.tenant_id,
                        conversation_id=request.caller.conversation_id,
                    )
                ) as transformed:
                    transformed_messages = list(transformed)
        except CredentialRefreshUnavailableError:
            raise
        except ToolProviderNotFoundError as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_declaration_not_found",
                description=str(exc),
                status_code=404,
            ) from exc
        except ToolProviderCredentialValidationError as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_credential_invalid",
                description=str(exc),
                status_code=422,
            ) from exc
        except ToolParameterValidationError as exc:
            raise AgentToolInnerServiceError(
                error_code="tool_parameters_invalid",
                description=str(exc),
                status_code=422,
            ) from exc
        except (ToolInvokeError, ToolNotFoundError, ToolNotSupportedError) as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_invoke_failed",
                description=str(exc),
                status_code=422,
            ) from exc
        except ValueError as exc:
            raise _map_value_error(exc) from exc
        except Exception as exc:
            raise AgentToolInnerServiceError(
                error_code="agent_tool_invoke_unexpected_error",
                description=str(exc),
                status_code=500,
            ) from exc

        return AgentToolInvokeResponse(
            messages=[message.model_dump(mode="json") for message in transformed_messages],
            observation=_format_agent_tool_observation(
                transformed_messages, load_tool_files=self._load_tool_files, tenant_id=request.caller.tenant_id
            ),
            metadata={
                "provider_type": request.tool.provider_type,
                "provider_id": request.tool.provider_id,
                "tool_name": request.tool.tool_name,
            },
        )


def _format_agent_tool_observation(
    messages: Sequence[ToolInvokeMessage],
    *,
    load_tool_files: ToolFileMetadataReader,
    tenant_id: str,
) -> str:
    """Format transformed media as handles, preserving shared text/JSON behavior.

    Requires completed file transformation and the invoking tenant. Committed
    ``ToolFile`` metadata is batch-loaded in a fresh session scoped to
    ``tenant_id`` so an outer ``REPEATABLE READ`` snapshot cannot hide files
    saved in separate transactions. No file bytes are read, and unsupported or
    missing media becomes a text hint.
    """
    tool_file_ids = {
        str(tool_file_id)
        for message in messages
        if message.type in _TOOL_FILE_LINK_TYPES and (tool_file_id := (message.meta or {}).get("tool_file_id"))
    }
    tool_files = load_tool_files(tenant_id, tool_file_ids) if tool_file_ids else {}

    observations: list[ToolInvokeMessage] = []
    for message in messages:
        meta = message.meta or {}
        tool_file_id = meta.get("tool_file_id")
        mapping: AgentStubFileMapping | None = None
        filename: str | None = None
        mime_type: str | None = None
        size: int | None = None
        if tool_file_id and message.type in _TOOL_FILE_LINK_TYPES:
            record = tool_files.get(str(tool_file_id))
            if record is not None:
                record_id, filename, mime_type, size = record
                mapping = AgentStubFileMapping(
                    transfer_method="tool_file", reference=build_file_reference(record_id=record_id)
                )
            else:
                message = ToolInvokeMessage(
                    type=ToolInvokeMessage.MessageType.TEXT,
                    message=ToolInvokeMessage.TextMessage(text="Tool media file is no longer accessible."),
                )
        elif message.type == ToolInvokeMessage.MessageType.FILE and isinstance(file := meta.get("file"), File):
            if file.transfer_method == FileTransferMethod.REMOTE_URL:
                assert file.remote_url is not None
                mapping = AgentStubFileMapping(transfer_method="remote_url", url=file.remote_url)
            else:
                assert file.reference is not None
                reference = (
                    file.reference
                    if is_canonical_file_reference(file.reference)
                    else build_file_reference(record_id=file.reference)
                )
                mapping = AgentStubFileMapping(transfer_method=file.transfer_method.value, reference=reference)
            filename, mime_type, size = file.filename, file.mime_type, file.size
        elif message.type in {
            ToolInvokeMessage.MessageType.IMAGE_LINK,
            ToolInvokeMessage.MessageType.BINARY_LINK,
        } and isinstance(message.message, ToolInvokeMessage.TextMessage):
            url = message.message.text
            parsed = urlsplit(url)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                mapping = AgentStubFileMapping(transfer_method="remote_url", url=url)
        if mapping is not None:
            text = format_media_observation(mapping, filename=filename, mime_type=mime_type, size=size)
            message = ToolInvokeMessage(
                type=ToolInvokeMessage.MessageType.TEXT, message=ToolInvokeMessage.TextMessage(text=text)
            )
        observations.append(message)
    return ToolEngine.tool_response_to_str(observations)


def _map_value_error(error: ValueError) -> AgentToolInnerServiceError:
    description = str(error)
    if description == "app not found":
        return AgentToolInnerServiceError(
            error_code="app_not_found",
            description="App not found.",
            status_code=404,
        )
    return AgentToolInnerServiceError(
        error_code="agent_tool_invoke_failed",
        description=description,
        status_code=422,
    )
