from collections.abc import Generator
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.tools.entities.tool_entities import ToolInvokeMessage
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.agent.exceptions import ToolFileNotFoundError
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from graphon.enums import BuiltinNodeTypes
from graphon.file import File, FileTransferMethod, FileType
from graphon.node_events import StreamChunkEvent, StreamCompletedEvent
from graphon.variables.segments import ArrayFileSegment
from models import ToolFile
from services.tools.builtin_tools_manage_service import BuiltinToolManageService


def _file() -> File:
    return File(
        type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.TOOL_FILE,
        reference=build_file_reference(record_id="tool-file-id"),
        related_id="tool-file-id",
        filename="report.docx",
        extension=".docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size=12,
    )


def _message_stream(messages: list[ToolInvokeMessage]) -> Generator[ToolInvokeMessage]:
    yield from messages


@pytest.fixture
def transformer(sqlite_session_factory: sessionmaker[Session]) -> AgentMessageTransformer:
    return AgentMessageTransformer(sqlite_session_factory)


def _run_transform(
    transformer: AgentMessageTransformer, messages: list[ToolInvokeMessage]
) -> tuple[str, ArrayFileSegment]:
    events = list(
        transformer.transform(
            messages=_message_stream(messages),
            tool_info={},
            parameters_for_log={},
            user_id="user-id",
            tenant_id="tenant-id",
            conversation_id=None,
            node_type=BuiltinNodeTypes.AGENT,
            node_id="node-id",
            node_execution_id="execution-id",
        )
    )
    completed = next(event for event in events if isinstance(event, StreamCompletedEvent))
    outputs = completed.node_run_result.outputs
    assert isinstance(outputs["files"], ArrayFileSegment)
    return outputs["text"], outputs["files"]


def _persist_tool_file(session: Session, *, file_id: str = "tool-file-id", tenant_id: str = "tenant-id") -> ToolFile:
    tool_file = ToolFile(
        user_id="user-id",
        tenant_id=tenant_id,
        conversation_id=None,
        file_key="tools/report.docx",
        name="stored-report.docx",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    tool_file.id = file_id
    session.add(tool_file)
    session.commit()
    return tool_file


def test_transform_passes_conversation_id_to_tool_file_message_transformer(
    transformer: AgentMessageTransformer,
) -> None:
    messages = _message_stream([])

    with patch.object(ToolFileMessageTransformer, "transform_tool_invoke_messages", return_value=iter(())) as transform:
        result = list(
            transformer.transform(
                messages=messages,
                tool_info={},
                parameters_for_log={},
                user_id="user-id",
                tenant_id="tenant-id",
                conversation_id="conversation-id",
                node_type=BuiltinNodeTypes.AGENT,
                node_id="node-id",
                node_execution_id="execution-id",
            )
        )

    assert len(result) == 2
    transform.assert_called_once_with(
        messages=messages,
        user_id="user-id",
        tenant_id="tenant-id",
        conversation_id="conversation-id",
    )


def test_transform_promotes_tool_file_message_to_files_output(transformer: AgentMessageTransformer) -> None:
    file = _file()
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.FILE,
        message=ToolInvokeMessage.FileMessage(file_marker="file_marker"),
        meta={"file": file},
    )

    text, files = _run_transform(transformer, [message])

    assert text == "File: /files/tools/tool-file-id.docx\n"
    assert files.value == [file]


def test_transform_promotes_serialized_tool_file_link_to_files_output(
    transformer: AgentMessageTransformer, sqlite_session: Session
) -> None:
    file = _file()
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="/files/tools/tool-file-id.docx"),
        meta={"file": file.model_dump(mode="json"), "tool_file_id": "tool-file-id"},
    )
    tool_file = _persist_tool_file(sqlite_session)

    text, files = _run_transform(transformer, [message])

    assert text == "File: /files/tools/tool-file-id.docx\n"
    (result,) = files.value
    assert result.reference == build_file_reference(record_id=tool_file.id)
    assert result.filename == tool_file.name
    assert result.mime_type == tool_file.mimetype


def test_transform_promotes_serialized_file_mapping_without_tool_file_id(transformer: AgentMessageTransformer) -> None:
    file = _file()
    file_mapping = file.model_dump(mode="json")
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="https://example.com/report.docx"),
        meta={"file": file_mapping},
    )

    with patch(
        "core.workflow.nodes.agent.message_transformer.file_factory.build_from_mapping",
        return_value=file,
    ) as build_file:
        text, files = _run_transform(transformer, [message])

    assert text == "File: https://example.com/report.docx\n"
    assert files.value == [file]
    build_file.assert_called_once()


def test_transform_rejects_unknown_tool_file_link(
    transformer: AgentMessageTransformer, sqlite_session: Session
) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="/files/tools/missing.docx"),
        meta={"tool_file_id": "missing"},
    )
    _persist_tool_file(sqlite_session)  # an unrelated file exists; "missing" does not

    with pytest.raises(ToolFileNotFoundError, match="missing"):
        _run_transform(transformer, [message])


def test_file_from_link_message_ignores_non_text_message(transformer: AgentMessageTransformer) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.JSON,
        message=ToolInvokeMessage.JsonMessage(json_object={}),
    )

    assert transformer._file_from_link_message(message=message, tenant_id="tenant-id") is None


def test_transform_rejects_tool_file_from_another_tenant(
    transformer: AgentMessageTransformer, sqlite_session: Session
) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="/files/tools/other.docx"),
        meta={"tool_file_id": "other-tenant-file"},
    )
    _persist_tool_file(sqlite_session, file_id="other-tenant-file", tenant_id="other-tenant")

    with pytest.raises(ToolFileNotFoundError, match="other-tenant-file"):
        _run_transform(transformer, [message])


def test_transform_keeps_fileless_link_metadata_as_text(transformer: AgentMessageTransformer) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="https://dify.ai/docs"),
        meta={"tool_file_id": "", "description": "documentation"},
    )

    text, files = _run_transform(transformer, [message])

    assert text == "Link: https://dify.ai/docs\n"
    assert files.value == []


def test_transform_keeps_plain_link_as_text(transformer: AgentMessageTransformer) -> None:
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="https://dify.ai"),
    )

    text, files = _run_transform(transformer, [message])

    assert text == "Link: https://dify.ai\n"
    assert files.value == []


def _text(content: str) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.TEXT,
        message=ToolInvokeMessage.TextMessage(text=content),
    )


def _log(*, message_id: str = "log-1", label: str = "ROUND 1") -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LOG,
        message=ToolInvokeMessage.LogMessage(
            id=message_id,
            label=label,
            status=ToolInvokeMessage.LogMessage.LogStatus.START,
            data={},
        ),
    )


# --- #41143: Agent LOG icon enrichment caching ---------------------------


def _log_message(provider: str | None = None) -> ToolInvokeMessage:
    """Build a minimal ``LOG``-typed ``ToolInvokeMessage`` for icon enrichment tests."""
    metadata: dict[str, str] | None = None
    if provider is not None:
        metadata = {"provider": provider}
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LOG,
        message=ToolInvokeMessage.LogMessage(
            id="log-1",
            parent_id=None,
            label="log",
            error=None,
            status=ToolInvokeMessage.LogMessage.LogStatus.START,
            data={},
            metadata=metadata,
        ),
    )


def test_transform_closes_think_tag_before_nested_open(transformer: AgentMessageTransformer) -> None:
    text, _ = _run_transform(
        transformer,
        [
            _text("<think>first pass\n"),
            _text("<think>second pass"),
        ],
    )

    assert text == "<think>first pass\n</think><think>second pass</think>"


def test_transform_closes_think_tag_when_tool_log_interrupts(transformer: AgentMessageTransformer) -> None:
    text, _ = _run_transform(
        transformer,
        [
            _text("<think>need to search"),
            _log(label="CALL search"),
            _text("search result summary"),
        ],
    )

    assert text == "<think>need to search</think>search result summary"


def test_transform_streams_close_tag_before_post_tool_text(transformer: AgentMessageTransformer) -> None:
    events = list(
        transformer.transform(
            messages=_message_stream(
                [
                    _text("<think>need to search"),
                    _log(label="CALL search"),
                    _text("visible reply"),
                ]
            ),
            tool_info={},
            parameters_for_log={},
            user_id="user-id",
            tenant_id="tenant-id",
            conversation_id=None,
            node_type=BuiltinNodeTypes.AGENT,
            node_id="node-id",
            node_execution_id="execution-id",
        )
    )
    text_chunks = [
        event.chunk for event in events if isinstance(event, StreamChunkEvent) and event.selector == ["node-id", "text"]
    ]

    assert text_chunks == ["<think>need to search", "</think>", "visible reply", ""]


def _variable(name: str, value: object, *, stream: bool = False) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.VARIABLE,
        message=ToolInvokeMessage.VariableMessage(variable_name=name, variable_value=value, stream=stream),
    )


def test_transform_closes_only_the_custom_variable_streams_it_opened(
    transformer: AgentMessageTransformer,
) -> None:
    events = list(
        transformer.transform(
            messages=_message_stream(
                [
                    _variable("result", "FI", stream=True),
                    _variable("result", "N", stream=True),
                    _variable("summary", "one line"),
                ]
            ),
            tool_info={},
            parameters_for_log={},
            user_id="user-id",
            tenant_id="tenant-id",
            conversation_id=None,
            node_type=BuiltinNodeTypes.AGENT,
            node_id="node-id",
            node_execution_id="execution-id",
        )
    )
    chunks = [event for event in events if isinstance(event, StreamChunkEvent)]

    result_chunks = [(event.chunk, event.is_final) for event in chunks if event.selector == ["node-id", "result"]]
    assert result_chunks == [("FI", False), ("N", False), ("", True)]
    assert [event for event in chunks if event.selector == ["node-id", "summary"]] == []

    completed = next(event for event in events if isinstance(event, StreamCompletedEvent))
    outputs = completed.node_run_result.outputs
    assert outputs["result"] == "FIN"
    assert outputs["summary"] == "one line"


def test_close_unclosed_think_tags_helper() -> None:
    from core.workflow.nodes.agent.think_tags import close_unclosed_think_tags, has_unclosed_think

    assert has_unclosed_think("<think>open")
    assert not has_unclosed_think("<think>open</think>done")
    assert close_unclosed_think_tags("<think>a\n<think>b") == "<think>a\n</think><think>b</think>"


class TestLogMessageIconEnrichment:
    """Regression tests for #41143: Agent ``LOG`` messages with a
    ``provider`` used to synchronously hit the plugin daemon and walk
    every built-in provider on every message. The fix memoizes both
    lookups per ``transform()`` call and makes the enrichment
    best-effort so a plugin-daemon / credential error can no longer
    stall or fail an Agent run.
    """

    def test_plugin_daemon_called_once_for_multiple_log_messages(
        self, transformer: AgentMessageTransformer
    ) -> None:
        """#41143: ``PluginInstaller.list_plugins`` and
        ``BuiltinToolManageService.list_builtin_tools`` must each be
        called exactly once per ``transform()`` invocation, regardless
        of how many LOG messages share the same provider name.
        """
        log_messages = [_log_message(provider="anthropic/claude-sonnet-4") for _ in range(5)]
        with (
            patch(
                "core.plugin.impl.plugin.PluginInstaller.list_plugins",
                return_value=[],
            ) as mock_list_plugins,
            patch.object(
                BuiltinToolManageService,
                "list_builtin_tools",
                return_value=[],
            ) as mock_list_builtins,
        ):
            list(
                transformer.transform(
                    messages=_message_stream(log_messages),
                    tool_info={},
                    parameters_for_log={},
                    user_id="user-id",
                    tenant_id="tenant-id",
                    conversation_id=None,
                    node_type=BuiltinNodeTypes.AGENT,
                    node_id="node-id",
                    node_execution_id="execution-id",
                )
            )

        assert mock_list_plugins.call_count == 1, (
            "PluginInstaller.list_plugins must be called once per transform(), not once per LOG message."
        )
        assert mock_list_builtins.call_count == 1, (
            "BuiltinToolManageService.list_builtin_tools must be called once per transform()."
        )

    def test_icon_enrichment_is_best_effort(self, transformer: AgentMessageTransformer) -> None:
        """#41143: a plugin-daemon error must NOT propagate as an
        Agent message-transformation failure. The Agent run must
        continue even when icon enrichment can't reach the daemon.
        """
        log_message = _log_message(provider="anthropic/claude-sonnet-4")
        with patch(
            "core.plugin.impl.plugin.PluginInstaller.list_plugins",
            side_effect=RuntimeError("plugin daemon down"),
        ):
            # No exception should escape the transform generator.
            events = list(
                transformer.transform(
                    messages=_message_stream([log_message]),
                    tool_info={},
                    parameters_for_log={},
                    user_id="user-id",
                    tenant_id="tenant-id",
                    conversation_id=None,
                    node_type=BuiltinNodeTypes.AGENT,
                    node_id="node-id",
                    node_execution_id="execution-id",
                )
            )

        # The log event must still be emitted (run completed).
        assert any(isinstance(event, StreamCompletedEvent) for event in events)

    def test_builtin_icon_lookup_is_safe_on_failure(self, transformer: AgentMessageTransformer) -> None:
        """#41143: the built-in-tool enumeration must also fail open."""
        log_message = _log_message(provider="google/google")
        with (
            patch(
                "core.plugin.impl.plugin.PluginInstaller.list_plugins",
                return_value=[],
            ),
            patch.object(
                BuiltinToolManageService,
                "list_builtin_tools",
                side_effect=RuntimeError("decrypt failure"),
            ),
        ):
            events = list(
                transformer.transform(
                    messages=_message_stream([log_message]),
                    tool_info={},
                    parameters_for_log={},
                    user_id="user-id",
                    tenant_id="tenant-id",
                    conversation_id=None,
                    node_type=BuiltinNodeTypes.AGENT,
                    node_id="node-id",
                    node_execution_id="execution-id",
                )
            )

        assert any(isinstance(event, StreamCompletedEvent) for event in events)
