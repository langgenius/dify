from __future__ import annotations

from collections.abc import Callable, Generator, Mapping
from typing import Any

from dify_runner_core.nodes.agent_stream import AgentStream
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.app.file_access import DatabaseFileAccessController
from core.tools.entities.tool_entities import ToolInvokeMessage
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow.agent_log_events import AgentLogEvent
from factories import file_factory
from graphon.enums import NodeType
from graphon.file import File, FileTransferMethod, get_file_type_by_mime_type
from graphon.node_events import NodeEventPayload, StreamChunkEvent
from models import ToolFile
from services.tools.builtin_tools_manage_service import BuiltinToolManageService

from .exceptions import AgentNodeError, AgentVariableTypeError, ToolFileNotFoundError

_file_access_controller = DatabaseFileAccessController()


class AgentMessageTransformer:
    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def transform(
        self,
        *,
        messages: Generator[ToolInvokeMessage],
        tool_info: Mapping[str, Any],
        parameters_for_log: dict[str, Any],
        user_id: str,
        tenant_id: str,
        conversation_id: str | None,
        node_type: NodeType,
        node_id: str,
        node_execution_id: str,
    ) -> Generator[NodeEventPayload]:
        """Resolve host files and icons before yielding shared stream events. Invalid variables fail the node."""
        from core.plugin.impl.plugin import PluginInstaller

        message_stream = ToolFileMessageTransformer.transform_tool_invoke_messages(
            messages=messages,
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
        )

        stream = AgentStream(node_id, node_type)
        files: list[File] = []

        for message in message_stream:
            if message.type in {
                ToolInvokeMessage.MessageType.IMAGE_LINK,
                ToolInvokeMessage.MessageType.BINARY_LINK,
                ToolInvokeMessage.MessageType.IMAGE,
            }:
                assert isinstance(message.message, ToolInvokeMessage.TextMessage)

                url = message.message.text
                if message.meta:
                    transfer_method = message.meta.get("transfer_method", FileTransferMethod.TOOL_FILE)
                    tool_file_id = message.meta.get("tool_file_id")
                else:
                    transfer_method = FileTransferMethod.TOOL_FILE
                    tool_file_id = None
                if not isinstance(tool_file_id, str) or not tool_file_id:
                    raise ToolFileNotFoundError("missing tool_file_id metadata")

                with self._session_factory() as session:
                    stmt = select(ToolFile).where(ToolFile.id == tool_file_id)
                    tool_file = session.scalar(stmt)
                    if tool_file is None:
                        raise ToolFileNotFoundError(tool_file_id)

                mapping = {
                    "tool_file_id": tool_file_id,
                    "type": get_file_type_by_mime_type(tool_file.mimetype),
                    "transfer_method": transfer_method,
                    "url": url,
                }
                file = file_factory.build_from_mapping(
                    mapping=mapping,
                    tenant_id=tenant_id,
                    access_controller=_file_access_controller,
                )
                files.append(file)
            elif message.type == ToolInvokeMessage.MessageType.BLOB:
                assert isinstance(message.message, ToolInvokeMessage.TextMessage)
                assert message.meta

                tool_file_id = message.meta.get("tool_file_id")
                if not isinstance(tool_file_id, str) or not tool_file_id:
                    raise ToolFileNotFoundError("missing tool_file_id metadata")
                with self._session_factory() as session:
                    stmt = select(ToolFile).where(ToolFile.id == tool_file_id)
                    tool_file = session.scalar(stmt)
                    if tool_file is None:
                        raise ToolFileNotFoundError(tool_file_id)

                mapping = {
                    "tool_file_id": tool_file_id,
                    "transfer_method": FileTransferMethod.TOOL_FILE,
                }
                files.append(
                    file_factory.build_from_mapping(
                        mapping=mapping,
                        tenant_id=tenant_id,
                        access_controller=_file_access_controller,
                    )
                )
            elif message.type == ToolInvokeMessage.MessageType.TEXT:
                assert isinstance(message.message, ToolInvokeMessage.TextMessage)
                chunk = stream.text.feed_text(message.message.text)
                yield StreamChunkEvent(
                    selector=[node_id, "text"],
                    chunk=chunk,
                    is_final=False,
                )
            elif message.type == ToolInvokeMessage.MessageType.JSON:
                assert isinstance(message.message, ToolInvokeMessage.JsonMessage)
                stream.add_json(message.message.json_object)
            elif message.type == ToolInvokeMessage.MessageType.LINK:
                assert isinstance(message.message, ToolInvokeMessage.TextMessage)
                linked_file = self._file_from_link_message(message=message, tenant_id=tenant_id)
                if linked_file is not None:
                    files.append(linked_file)
                yield from stream.close_think()
                stream_text = f"{'File' if linked_file is not None else 'Link'}: {message.message.text}\n"
                stream.text.feed_text(stream_text)
                yield StreamChunkEvent(
                    selector=[node_id, "text"],
                    chunk=stream_text,
                    is_final=False,
                )
            elif message.type == ToolInvokeMessage.MessageType.VARIABLE:
                assert isinstance(message.message, ToolInvokeMessage.VariableMessage)
                variable_name = message.message.variable_name
                variable_value = message.message.variable_value
                if message.message.stream and not isinstance(variable_value, str):
                    raise AgentVariableTypeError(
                        "When 'stream' is True, 'variable_value' must be a string.",
                        variable_name=variable_name,
                        expected_type="str",
                        actual_type=type(variable_value).__name__,
                    )
                yield from stream.variable(variable_name, variable_value, stream=message.message.stream)
            elif message.type == ToolInvokeMessage.MessageType.FILE:
                assert message.meta is not None
                assert isinstance(message.meta, dict)
                if "file" not in message.meta:
                    raise AgentNodeError("File message is missing 'file' key in meta")

                if not isinstance(message.meta["file"], File):
                    raise AgentNodeError(f"Expected File object but got {type(message.meta['file']).__name__}")
                files.append(message.meta["file"])
            elif message.type == ToolInvokeMessage.MessageType.LOG:
                assert isinstance(message.message, ToolInvokeMessage.LogMessage)
                if message.message.metadata:
                    icon = tool_info.get("icon", "")
                    dict_metadata = dict(message.message.metadata)
                    if dict_metadata.get("provider"):
                        manager = PluginInstaller()
                        plugins = manager.list_plugins(tenant_id)
                        try:
                            current_plugin = next(
                                plugin
                                for plugin in plugins
                                if f"{plugin.plugin_id}/{plugin.name}" == dict_metadata["provider"]
                            )
                            icon = current_plugin.declaration.icon
                        except StopIteration:
                            pass
                        icon_dark = None
                        try:
                            builtin_tool = next(
                                provider
                                for provider in BuiltinToolManageService.list_builtin_tools(
                                    user_id,
                                    tenant_id,
                                )
                                if provider.name == dict_metadata["provider"]
                            )
                            icon = builtin_tool.icon
                            icon_dark = builtin_tool.icon_dark
                        except StopIteration:
                            pass

                        dict_metadata["icon"] = icon
                        dict_metadata["icon_dark"] = icon_dark
                        message.message.metadata = dict_metadata
                agent_log = AgentLogEvent(
                    message_id=message.message.id,
                    node_execution_id=node_execution_id,
                    parent_id=message.message.parent_id,
                    error=message.message.error,
                    status=message.message.status.value,
                    data=message.message.data,
                    label=message.message.label,
                    metadata=message.message.metadata,
                    node_id=node_id,
                )

                yield from stream.add_log(agent_log)

        yield from stream.finish(files, tool_info, parameters_for_log)

    def _file_from_link_message(self, *, message: ToolInvokeMessage, tenant_id: str) -> File | None:
        if not isinstance(message.message, ToolInvokeMessage.TextMessage):
            return None
        meta = message.meta
        if not isinstance(meta, Mapping):
            return None

        file_value = meta.get("file")
        if isinstance(file_value, File):
            return file_value

        tool_file_id = meta.get("tool_file_id")
        if isinstance(tool_file_id, str) and tool_file_id:
            with self._session_factory() as session:
                tool_file = session.scalar(
                    select(ToolFile).where(ToolFile.id == tool_file_id, ToolFile.tenant_id == tenant_id)
                )
                if tool_file is None:
                    raise ToolFileNotFoundError(tool_file_id)

            return file_factory.build_from_mapping(
                mapping={
                    "tool_file_id": tool_file_id,
                    "type": get_file_type_by_mime_type(tool_file.mimetype),
                    "transfer_method": meta.get("transfer_method", FileTransferMethod.TOOL_FILE),
                    "url": message.message.text,
                },
                tenant_id=tenant_id,
                access_controller=_file_access_controller,
            )

        if isinstance(file_value, Mapping):
            return file_factory.build_from_mapping(
                mapping=dict(file_value),
                tenant_id=tenant_id,
                access_controller=_file_access_controller,
            )
        return None
