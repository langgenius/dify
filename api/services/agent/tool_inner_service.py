"""Orchestrate trusted Agent core tool invocation and observation rendering.

The `dify.core.tools` layer exposes API-owned tool providers without revealing
their persistence or runtime internals to Dify Agent. Resolve App ownership
before invoking the tool. Read committed media metadata separately, and keep
the execution transaction open until response preparation succeeds.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

from dify_agent.agent_stub.protocol import AgentStubFileMapping, format_media_observation

from core.tools.entities.tool_entities import ToolInvokeMessage
from core.workflow.file_reference import build_file_reference, is_canonical_file_reference
from graphon.file import File, FileTransferMethod
from services.entities.agent_tool_inner import AgentToolInvokeRequest, AgentToolInvokeResponse
from services.errors.agent_tool_inner import AgentToolInnerServiceError

if TYPE_CHECKING:
    from services.app_definition_query_service import AppRuntimeIdentity
    from services.entities.file_access import ToolFileMetadata


_TOOL_FILE_LINK_TYPES = frozenset(
    {
        ToolInvokeMessage.MessageType.IMAGE_LINK,
        ToolInvokeMessage.MessageType.BINARY_LINK,
        ToolInvokeMessage.MessageType.LINK,
    }
)


class _ReadToolFiles(Protocol):
    def __call__(self, *, tenant_id: str, file_ids: Collection[str]) -> dict[str, ToolFileMetadata]:
        """Return committed, tenant-owned file metadata without opening a media stream."""
        ...


class AgentToolInnerService:
    """Invoke one API-owned Agent tool declaration, including explicit plugin-via-core calls."""

    def __init__(
        self,
        *,
        get_app_identity: Callable[[str], AppRuntimeIdentity | None],
        execute_tool: Callable[[AgentToolInvokeRequest], AbstractContextManager[list[ToolInvokeMessage]]],
        read_tool_files: _ReadToolFiles,
        render_messages: Callable[[list[ToolInvokeMessage]], str],
    ) -> None:
        """Bind App identity, tool execution, committed file reads and message rendering."""
        self._get_app_identity = get_app_identity
        self._execute_tool = execute_tool
        self._read_tool_files = read_tool_files
        self._render_messages = render_messages

    def invoke(self, request: AgentToolInvokeRequest) -> AgentToolInvokeResponse:
        """Execute one validated request and prepare its serialized messages and observation.

        Missing or foreign Apps are rejected before execution. A successful
        return commits the execution transaction; observation failure rolls it
        back. File metadata reads see independently committed transformed files.
        """
        app = self._get_app_identity(request.caller.app_id)
        if app is None:
            raise AgentToolInnerServiceError(
                error_code="app_not_found",
                description="App not found.",
                status_code=404,
            )
        if app.tenant_id != request.caller.tenant_id:
            raise AgentToolInnerServiceError(
                error_code="app_tenant_mismatch",
                description="App does not belong to the caller tenant.",
                status_code=403,
            )

        with self._execute_tool(request) as transformed_messages:
            return AgentToolInvokeResponse(
                messages=[message.model_dump(mode="json") for message in transformed_messages],
                observation=_format_agent_tool_observation(
                    transformed_messages,
                    tenant_id=request.caller.tenant_id,
                    read_tool_files=self._read_tool_files,
                    render_messages=self._render_messages,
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
    tenant_id: str,
    read_tool_files: _ReadToolFiles,
    render_messages: Callable[[list[ToolInvokeMessage]], str],
) -> str:
    """Format transformed media as handles, preserving shared text/JSON behavior.

    Requires completed file transformation and the invoking tenant. Committed
    ``ToolFile`` metadata is batch-loaded in a fresh session scoped to
    ``tenant_id`` so the execution transaction cannot hide separately committed
    files. No file bytes are read; unsupported or missing media becomes a text hint.
    """
    tool_file_ids = {
        str(tool_file_id)
        for message in messages
        if message.type in _TOOL_FILE_LINK_TYPES and (tool_file_id := (message.meta or {}).get("tool_file_id"))
    }
    tool_files = read_tool_files(tenant_id=tenant_id, file_ids=tool_file_ids) if tool_file_ids else {}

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
                filename, mime_type, size = record.name, record.mime_type, record.size
                mapping = AgentStubFileMapping(
                    transfer_method="tool_file", reference=build_file_reference(record_id=record.id)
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
    return render_messages(observations)
