from __future__ import annotations

from collections.abc import Generator
from datetime import timedelta
from decimal import Decimal
from typing import Any, override
from unittest.mock import patch
from uuid import uuid4

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import ToolInvoked, TraceCorrelation, TraceEvent
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import InvokeFrom
from core.callback_handler.agent_tool_callback_handler import DifyAgentCallbackHandler
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolEntity,
    ToolIdentity,
    ToolInvokeMessage,
    ToolInvokeMessageBinary,
    ToolInvokeMeta,
    ToolParameter,
    ToolProviderType,
)
from core.tools.errors import (
    ToolEngineInvokeError,
    ToolInvokeError,
    ToolParameterValidationError,
)
from models.enums import ConversationFromSource
from models.enums import InvokeFrom as ModelInvokeFrom
from models.model import App, AppMode, Conversation, Message, MessageFile
from repositories.app.generation_repository import AppGenerationRepository
from services.tools.tool_engine import ToolEngine
from tests.helpers.unit.model_factories import make_app, make_conversation


class _Recorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


def _trace_scope(recorder: _Recorder) -> TraceScope:
    return TraceScope(
        emitter=recorder,
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="u1",
        correlation=TraceCorrelation(
            external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


def _message() -> Message:
    message = Message(
        app_id=str(uuid4()),
        model_provider="provider",
        model_id="model",
        override_model_configs=None,
        conversation_id=str(uuid4()),
        _inputs={},
        query="query",
        message="",
        message_tokens=0,
        message_unit_price=Decimal(0),
        message_price_unit=Decimal(0),
        answer="",
        answer_tokens=0,
        answer_unit_price=Decimal(0),
        answer_price_unit=Decimal(0),
        parent_message_id=None,
        provider_response_latency=0,
        total_price=Decimal(0),
        currency="USD",
        invoke_from=ModelInvokeFrom.DEBUGGER,
        from_source=ConversationFromSource.CONSOLE,
        from_end_user_id=None,
        from_account_id=str(uuid4()),
        app_mode=AppMode.CHAT,
    )
    message.id = str(uuid4())
    return message


class _DummyTool(Tool):
    result: Any
    raise_error: Exception | None

    def __init__(self, entity: ToolEntity, runtime: ToolRuntime):
        super().__init__(entity=entity, runtime=runtime)
        self.result = [self.create_text_message("ok")]
        self.raise_error = None

    def tool_provider_type(self) -> ToolProviderType:
        return ToolProviderType.BUILT_IN

    @override
    def _invoke(
        self,
        session: Session,
        user_id: str,
        tool_parameters: dict[str, Any],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        del session
        if self.raise_error:
            raise self.raise_error
        if isinstance(self.result, (list, Generator)):
            yield from self.result
        else:
            yield self.result


def _build_tool(with_llm_parameter: bool = False) -> _DummyTool:
    parameters: list[ToolParameter] = []
    if with_llm_parameter:
        parameters = [
            ToolParameter.get_simple_instance(
                name="query",
                llm_description="query",
                typ=ToolParameter.ToolParameterType.STRING,
                required=False,
            )
        ]
    entity = ToolEntity(
        identity=ToolIdentity(author="author", name="tool-a", label=I18nObject(en_US="tool-a"), provider="provider-a"),
        parameters=parameters,
    )
    runtime = ToolRuntime(tenant_id="tenant-1", invoke_from=InvokeFrom.DEBUGGER, runtime_parameters={"rt": 1})
    return _DummyTool(entity=entity, runtime=runtime)


def test_convert_tool_response_to_str_and_extract_binary_messages() -> None:
    tool = _build_tool()
    messages = [
        tool.create_text_message("hello"),
        tool.create_link_message("https://example.com"),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/a.png"),
            meta={"mime_type": "image/png"},
        ),
        tool.create_json_message({"a": 1}),
        tool.create_json_message({"a": 1}, suppress_output=True),
    ]
    text = ToolEngine.tool_response_to_str(messages)
    assert "hello" in text
    assert "result link: https://example.com." in text
    assert '"a": 1' in text

    blob_message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.BLOB,
        message=ToolInvokeMessage.TextMessage(text="https://example.com/blob.bin"),
        meta={"mime_type": "application/octet-stream"},
    )
    link_message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.LINK,
        message=ToolInvokeMessage.TextMessage(text="https://example.com/file.pdf"),
        meta={"mime_type": "application/pdf"},
    )
    binaries = list(ToolEngine._extract_tool_response_binary_and_text([messages[2], blob_message, link_message]))
    assert [b.mimetype for b in binaries] == ["image/png", "application/octet-stream", "application/pdf"]

    with pytest.raises(ValueError, match="missing meta data"):
        list(
            ToolEngine._extract_tool_response_binary_and_text(
                [
                    ToolInvokeMessage(
                        type=ToolInvokeMessage.MessageType.IMAGE,
                        message=ToolInvokeMessage.TextMessage(text="x"),
                    )
                ]
            )
        )


@pytest.mark.parametrize("mime_type", [None, ""], ids=["none", "empty"])
def test_extract_binary_messages_treat_an_empty_mimetype_as_missing(mime_type: str | None) -> None:
    """Empty MIME metadata must preserve URLs and use the inferred or default type."""
    messages = [
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/a.png"),
            meta={"mime_type": mime_type},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE_LINK,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/b.png"),
            meta={"mime_type": mime_type},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BINARY_LINK,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/c.unknown-ext"),
            meta={"mime_type": mime_type},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/d.unknown-ext"),
            meta={"mime_type": mime_type, "filename": "d"},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.LINK,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/e.unknown-ext"),
            meta={"mime_type": mime_type},
        ),
    ]

    binaries = list(ToolEngine._extract_tool_response_binary_and_text(messages))

    # the image paths keep guessing from the url, the others fall back to octet-stream
    assert [b.mimetype for b in binaries] == [
        "image/png",
        "image/png",
        "application/octet-stream",
        "application/octet-stream",
        "application/octet-stream",
    ]
    assert [b.url for b in binaries] == [
        "https://example.com/a.png",
        "https://example.com/b.png",
        "https://example.com/c.unknown-ext",
        "https://example.com/d.unknown-ext",
        "https://example.com/e.unknown-ext",
    ]


def test_extract_binary_messages_keep_an_explicit_mimetype() -> None:
    messages = [
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.IMAGE,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/a.png"),
            meta={"mime_type": "image/gif"},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/b.docx"),
            meta={"mime_type": "text/plain"},
        ),
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.LINK,
            message=ToolInvokeMessage.TextMessage(text="https://example.com/c.txt"),
            meta={"mime_type": "application/pdf"},
        ),
    ]

    binaries = list(ToolEngine._extract_tool_response_binary_and_text(messages))

    assert [b.mimetype for b in binaries] == ["image/gif", "text/plain", "application/pdf"]


@pytest.mark.parametrize("json_first", [True, False])
@pytest.mark.parametrize(
    ("text", "json_object"),
    [
        pytest.param('{"a":1,"b":2}', {"a": 1, "b": 2}, id="compact"),
        pytest.param(' \r\n{\n  "a": 1,\n  "b": 2\n}\t', {"a": 1, "b": 2}, id="whitespace"),
        pytest.param('{"b": 2, "a": 1}', {"a": 1, "b": 2}, id="key-order"),
        pytest.param(
            '{"items":[{"b":2,"a":1}],"nested":{"y":2,"x":1}}',
            {"nested": {"x": 1, "y": 2}, "items": [{"a": 1, "b": 2}]},
            id="nested-key-order",
        ),
        pytest.param(r'{"\u540d\u79f0":"\u4e2d\u6587"}', {"名称": "中文"}, id="unicode-escapes"),
        pytest.param(r'{"path":"\/a\/b"}', {"path": "/a/b"}, id="slash-escapes"),
        pytest.param('{"a":1e0}', {"a": 1.0}, id="exponent"),
        pytest.param(" { } ", {}, id="empty-object"),
        pytest.param('[ {"b":2,"a":1},null,true ]', [{"a": 1, "b": 2}, None, True], id="array"),
    ],
)
def test_convert_tool_response_deduplicates_equivalent_json(
    text: str, json_object: dict[str, Any] | list[Any], json_first: bool
) -> None:
    tool = _build_tool()
    messages = [
        ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.JSON,
            message=ToolInvokeMessage.JsonMessage(json_object=json_object),
        ),
        tool.create_text_message(text),
    ]
    if not json_first:
        messages.reverse()

    assert ToolEngine.tool_response_to_str(messages) == text


@pytest.mark.parametrize(
    ("text", "json_object", "json_text"),
    [
        pytest.param("plain text", {"a": 1}, '{"a": 1}', id="plain-text"),
        pytest.param("[" * 2000 + "0" + "]" * 2000, {"a": 1}, '{"a": 1}', id="deeply-nested-text"),
        pytest.param("9" * 5000, {"a": 1}, '{"a": 1}', id="oversized-integer"),
        pytest.param("{'a': 1}", {"a": 1}, '{"a": 1}', id="invalid-json"),
        pytest.param('result: {"a":1}', {"a": 1}, '{"a": 1}', id="embedded-json"),
        pytest.param('{"a":1}{"a":1}', {"a": 1}, '{"a": 1}', id="concatenated-json"),
        pytest.param('{"a":1}', {"a": 2}, '{"a": 2}', id="different-value"),
        pytest.param('{"a":1}', {"b": 1}, '{"b": 1}', id="different-key"),
        pytest.param('{"a":[1,2]}', {"a": [2, 1]}, '{"a": [2, 1]}', id="array-order"),
        pytest.param('{"a":true}', {"a": 1}, '{"a": 1}', id="boolean-vs-number"),
        pytest.param('{"a":null}', {"a": False}, '{"a": false}', id="null-vs-boolean"),
        pytest.param('{"a":"1"}', {"a": 1}, '{"a": 1}', id="string-vs-number"),
        pytest.param('{"a":"a b"}', {"a": "ab"}, '{"a": "ab"}', id="string-whitespace"),
    ],
)
def test_convert_tool_response_preserves_distinct_json(text: str, json_object: dict[str, Any], json_text: str) -> None:
    tool = _build_tool()
    messages = [tool.create_json_message(json_object), tool.create_text_message(text)]

    assert ToolEngine.tool_response_to_str(messages) == text + json_text


@pytest.mark.parametrize("suppress_output", [True, False])
def test_convert_tool_response_preserves_json_only_output(suppress_output: bool) -> None:
    tool = _build_tool()
    messages = [tool.create_json_message({"b": 2, "a": "中文"}, suppress_output=suppress_output)]

    assert ToolEngine.tool_response_to_str(messages) == ("" if suppress_output else '{"b": 2, "a": "中文"}')


def test_convert_tool_response_deduplicates_only_matching_json() -> None:
    tool = _build_tool()
    text = '{"b":2,"a":1}'
    messages = [
        tool.create_json_message({"a": 1, "b": 2}),
        tool.create_text_message(text),
        tool.create_text_message("result"),
        tool.create_text_message(text),
        tool.create_json_message({"c": 3}),
        tool.create_json_message({"c": 3}),
    ]

    assert ToolEngine.tool_response_to_str(messages) == text + "result" + text + '{"c": 3}{"c": 3}'


@pytest.mark.parametrize("sqlite_session", [(App, Conversation, Message, MessageFile)], indirect=True)
def test_create_message_files_and_invoke_generator(
    sqlite_session: Session, *, app_records: AppGenerationRepository
) -> None:
    binaries = [
        ToolInvokeMessageBinary(mimetype="image/png", url="https://example.com/abc.png"),
        ToolInvokeMessageBinary(mimetype="audio/wav", url="https://example.com/def.wav"),
    ]
    agent_message = _message()
    sqlite_session.add_all(
        [
            make_app(app_id=agent_message.app_id, tenant_id="tenant-1"),
            make_conversation(
                conversation_id=agent_message.conversation_id,
                app_id=agent_message.app_id,
                inputs={},
                from_source=ConversationFromSource.CONSOLE,
            ),
            agent_message,
        ]
    )
    sqlite_session.commit()
    ids = ToolEngine._create_message_files(
        records=app_records,
        tenant_id="tenant-1",
        tool_messages=binaries,
        agent_message=agent_message,
        invoke_from=InvokeFrom.DEBUGGER,
        user_id=str(uuid4()),
    )
    message_files = list(sqlite_session.scalars(select(MessageFile).order_by(MessageFile.created_at)).all())
    assert ids == [message_file.id for message_file in message_files]
    assert len(message_files) == 2
    assert {message_file.message_id for message_file in message_files} == {agent_message.id}

    tool = _build_tool()
    invoked = list(ToolEngine._invoke(sqlite_session, tool, {"a": 1}, user_id="u"))
    assert isinstance(invoked[0], ToolInvokeMessage)
    assert invoked[0].type == ToolInvokeMessage.MessageType.TEXT
    assert isinstance(invoked[-1], ToolInvokeMeta)
    assert invoked[-1].error is None


def test_generic_invoke_success_and_error_paths(unbound_session: Session) -> None:
    tool = _build_tool()
    callback = DifyWorkflowCallbackHandler()
    response = list(
        ToolEngine.generic_invoke(
            session=unbound_session,
            tool=tool,
            tool_parameters={"x": 1},
            user_id="u1",
            workflow_tool_callback=callback,
            workflow_call_depth=0,
            conversation_id="c1",
            app_id="a1",
            message_id="m1",
        )
    )
    assert isinstance(response[0].message, ToolInvokeMessage.TextMessage)
    assert response[0].message.text == "ok"

    tool.raise_error = RuntimeError("boom")
    error_callback = DifyWorkflowCallbackHandler()
    with pytest.raises(RuntimeError, match="boom"):
        list(
            ToolEngine.generic_invoke(
                session=unbound_session,
                tool=tool,
                tool_parameters={"x": 1},
                user_id="u1",
                workflow_tool_callback=error_callback,
                workflow_call_depth=0,
            )
        )


def test_agent_invoke_success(unbound_session: Session, app_records: AppGenerationRepository) -> None:
    tool = _build_tool(with_llm_parameter=True)
    callback = DifyAgentCallbackHandler()
    message = _message()
    meta = ToolInvokeMeta.empty()

    with patch.object(ToolEngine, "_invoke", return_value=iter([tool.create_text_message("ok"), meta])):
        with patch(
            "services.tools.tool_engine.ToolFileMessageTransformer.transform_tool_invoke_messages",
            side_effect=lambda messages, **kwargs: messages,
        ):
            with patch.object(ToolEngine, "_extract_tool_response_binary_and_text", return_value=iter([])):
                with patch.object(ToolEngine, "_create_message_files", return_value=[]):
                    result_text, message_files, result_meta = ToolEngine.agent_invoke(
                        session=unbound_session,
                        records=app_records,
                        tool=tool,
                        tool_parameters="hello",
                        user_id="u1",
                        tenant_id="tenant-1",
                        message=message,
                        invoke_from=InvokeFrom.DEBUGGER,
                        agent_tool_callback=callback,
                        trace_scope=None,
                    )

    assert result_text == "ok"
    assert message_files == []
    assert result_meta.error is None


def test_agent_invoke_emits_tool_invoked_from_meta(
    unbound_session: Session, monkeypatch: pytest.MonkeyPatch, app_records: AppGenerationRepository
) -> None:
    tool = _build_tool(with_llm_parameter=True)
    message = _message()
    meta = ToolInvokeMeta(
        time_cost=1.25,
        error="partial failure",
        tool_config={"tool_name": "tool-a", "tool_provider": "provider-a", "tool_parameters": {"rt": 1}},
    )
    recorder = _Recorder()
    monkeypatch.setattr(
        ToolEngine, "_invoke", staticmethod(lambda **_kwargs: iter([tool.create_text_message("ok"), meta]))
    )

    ToolEngine.agent_invoke(
        session=unbound_session,
        tool=tool,
        tool_parameters="hello",
        user_id="u1",
        tenant_id="tenant-1",
        message=message,
        invoke_from=InvokeFrom.DEBUGGER,
        agent_tool_callback=DifyAgentCallbackHandler(),
        trace_scope=_trace_scope(recorder),
        records=app_records,
    )

    [event] = recorder.events
    payload = event.payload
    assert isinstance(payload, ToolInvoked)
    assert payload == ToolInvoked(
        message_id=message.id,
        tool_name="tool-a",
        tool_inputs={"query": "hello"},
        tool_outputs="ok",
        tool_config={"tool_name": "tool-a", "tool_provider": "provider-a", "tool_parameters": {"rt": 1}},
        error="partial failure",
        time_cost=1.25,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
    )
    assert payload.started_at.utcoffset() == timedelta(0)
    assert payload.ended_at.utcoffset() == timedelta(0)
    assert payload.ended_at >= payload.started_at


def test_agent_invoke_param_validation_error(unbound_session: Session, app_records: AppGenerationRepository) -> None:
    tool = _build_tool(with_llm_parameter=True)
    callback = DifyAgentCallbackHandler()
    message = _message()

    with patch.object(ToolEngine, "_invoke", side_effect=ToolParameterValidationError("bad-param")):
        error_text, files, error_meta = ToolEngine.agent_invoke(
            session=unbound_session,
            records=app_records,
            tool=tool,
            tool_parameters={"a": 1},
            user_id="u1",
            tenant_id="tenant-1",
            message=message,
            invoke_from=InvokeFrom.DEBUGGER,
            agent_tool_callback=callback,
            trace_scope=None,
        )

    assert "tool parameters validation error" in error_text
    assert files == []
    assert error_meta.error


def test_agent_invoke_engine_meta_error(unbound_session: Session, app_records: AppGenerationRepository) -> None:
    tool = _build_tool(with_llm_parameter=True)
    callback = DifyAgentCallbackHandler()
    message = _message()
    engine_error = ToolEngineInvokeError(ToolInvokeMeta.error_instance("meta failure"))

    with patch.object(ToolEngine, "_invoke", side_effect=engine_error):
        error_text, files, error_meta = ToolEngine.agent_invoke(
            session=unbound_session,
            records=app_records,
            tool=tool,
            tool_parameters={"a": 1},
            user_id="u1",
            tenant_id="tenant-1",
            message=message,
            invoke_from=InvokeFrom.DEBUGGER,
            agent_tool_callback=callback,
            trace_scope=None,
        )

    assert "meta failure" in error_text
    assert files == []
    assert error_meta.error == "meta failure"


def test_convert_tool_response_excludes_variable_messages() -> None:
    """Regression test for issue #34723.

    WorkflowTool._invoke yields VARIABLE, TEXT, and suppressed-JSON messages.
    tool_response_to_str must skip VARIABLE messages so that the
    returned string contains only the TEXT representation and not a
    duplicated, garbled Pydantic repr of the same data.
    """
    tool = _build_tool()
    outputs = {"reports": "hello"}
    messages = [
        tool.create_variable_message(variable_name="reports", variable_value="hello"),
        tool.create_text_message('{"reports": "hello"}'),
        tool.create_json_message(outputs, suppress_output=True),
    ]

    result = ToolEngine.tool_response_to_str(messages)

    assert result == '{"reports": "hello"}'
    assert "variable_name" not in result


def test_agent_invoke_tool_invoke_error(unbound_session: Session, app_records: AppGenerationRepository) -> None:
    tool = _build_tool(with_llm_parameter=True)
    callback = DifyAgentCallbackHandler()
    message = _message()

    with patch.object(ToolEngine, "_invoke", side_effect=ToolInvokeError("invoke boom")):
        error_text, files, _ = ToolEngine.agent_invoke(
            session=unbound_session,
            records=app_records,
            tool=tool,
            tool_parameters={"a": 1},
            user_id="u1",
            tenant_id="tenant-1",
            message=message,
            invoke_from=InvokeFrom.DEBUGGER,
            agent_tool_callback=callback,
            trace_scope=None,
        )

    assert "tool invoke error" in error_text
    assert files == []


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_agent_invoke_parses_json_string_parameters(
    sqlite_session: Session, app_records: AppGenerationRepository
) -> None:
    # No single LLM parameter, so the JSON-parse branch runs instead of the
    # pass-through that wraps the raw string.
    tool = _build_tool()
    callback = DifyAgentCallbackHandler()
    message = _message()
    meta = ToolInvokeMeta.empty()

    with patch.object(ToolEngine, "_invoke", return_value=iter([tool.create_text_message("ok"), meta])) as invoke:
        with patch(
            "services.tools.tool_engine.ToolFileMessageTransformer.transform_tool_invoke_messages",
            side_effect=lambda messages, **kwargs: messages,
        ):
            with patch.object(ToolEngine, "_extract_tool_response_binary_and_text", return_value=iter([])):
                with patch.object(ToolEngine, "_create_message_files", return_value=[]):
                    result_text, message_files, result_meta = ToolEngine.agent_invoke(
                        records=app_records,
                        session=sqlite_session,
                        tool=tool,
                        tool_parameters='{"a": 1, "b": 2}',
                        user_id="u1",
                        tenant_id="tenant-1",
                        message=message,
                        invoke_from=InvokeFrom.DEBUGGER,
                        agent_tool_callback=callback,
                        trace_scope=None,
                    )

    assert invoke.call_args.kwargs["tool_parameters"] == {"a": 1, "b": 2}
    assert result_text == "ok"
    assert result_meta.error is None


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
@pytest.mark.parametrize(
    ("bad_parameters", "interpolated_value"),
    [
        pytest.param("[1, 2]", "[1, 2]", id="array"),
        pytest.param('"quoted"', "quoted", id="json-string"),
        pytest.param("null", "None", id="null"),
        pytest.param("true", "True", id="boolean"),
        pytest.param('["a"]', "['a']", id="string-array"),
        pytest.param("not json", "not json", id="invalid-json"),
        pytest.param("", "", id="empty-string"),
    ],
)
def test_agent_invoke_rejects_non_dict_parameter_string(
    sqlite_session: Session, app_records: AppGenerationRepository, bad_parameters: str, interpolated_value: str
) -> None:
    tool = _build_tool()
    callback = DifyAgentCallbackHandler()
    message = _message()

    with pytest.raises(ValueError, match="should be a dict") as exc_info:
        ToolEngine.agent_invoke(
            records=app_records,
            session=sqlite_session,
            tool=tool,
            tool_parameters=bad_parameters,
            user_id="u1",
            tenant_id="tenant-1",
            message=message,
            invoke_from=InvokeFrom.DEBUGGER,
            agent_tool_callback=callback,
            trace_scope=None,
        )

    assert str(exc_info.value) == f"tool_parameters should be a dict, but got a string: {interpolated_value}"
