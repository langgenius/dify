import logging
import queue
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from pydantic import AnyUrl, FileUrl

from configs import dify_config
from core.mcp import types
from core.mcp.entities import RequestContext
from core.mcp.session.base_session import RequestResponder
from core.mcp.session.client_session import (
    ClientSession,
    ListRootsFnT,
    SamplingFnT,
    _default_message_handler,
)

# A request without a response waits forever, so every test is bounded.
# Waiting on after a read timeout is a suspected defect, not a promise.
pytestmark = pytest.mark.timeout(15)

Streams = tuple[queue.Queue[types.SessionMessage | Exception], queue.Queue[types.SessionMessage]]

INITIALIZE_RESULT: dict[str, object] = {
    "protocolVersion": types.LATEST_PROTOCOL_VERSION,
    "capabilities": {},
    "serverInfo": {"name": "mock-server", "version": "0.1.0"},
}

IncomingMessage = RequestResponder[types.ServerRequest, types.ClientResult] | types.ServerNotification | Exception


@pytest.fixture
def streams() -> Streams:
    return queue.Queue(), queue.Queue()


def _message(payload: dict[str, Any]) -> types.SessionMessage:
    return types.SessionMessage(message=types.JSONRPCMessage.model_validate({"jsonrpc": "2.0", **payload}))


def _written(streams: Streams) -> list[dict[str, Any] | None]:
    """Return everything written so far; None is the end-of-stream marker."""
    return [None if message is None else message.message.root.model_dump() for message in streams[1].queue]


def _responses(streams: Streams) -> list[dict[str, Any]]:
    """Return the messages written so far, without the end-of-stream marker.

    Leaving the session writes the marker while the receive loop may still be answering, so its position varies.
    """
    return [message for message in _written(streams) if message is not None]


def _answer(streams: Streams, result: dict[str, Any]) -> dict[str, Any]:
    """Answer the next request as the server would and return the request."""
    read_stream, write_stream = streams
    request = write_stream.get(timeout=5).message.root
    assert isinstance(request, types.JSONRPCRequest)
    read_stream.put(_message({"id": request.id, "result": result}))
    return request.model_dump()


def _custom_sampling_callback(
    context: RequestContext["ClientSession", object],
    params: types.CreateMessageRequestParams,
) -> types.CreateMessageResult | types.ErrorData:
    del context, params
    return types.ErrorData(code=types.INVALID_REQUEST, message="not supported")


def _custom_list_roots_callback(
    context: RequestContext["ClientSession", object],
) -> types.ListRootsResult | types.ErrorData:
    del context
    return types.ErrorData(code=types.INVALID_REQUEST, message="not supported")


class TestInitialize:
    @staticmethod
    def test_handshake(streams: Streams) -> None:
        server_result = {**INITIALIZE_RESULT, "instructions": "The server instructions."}

        with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams) as session:
            answered = server.submit(_answer, streams, server_result)
            result = session.initialize()
            request = answered.result(timeout=5)

        # Without custom callbacks no capability is announced.
        assert request == {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": types.LATEST_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "Dify", "version": dify_config.project.version},
            },
        }
        assert result == types.InitializeResult(
            protocolVersion=types.LATEST_PROTOCOL_VERSION,
            capabilities=types.ServerCapabilities(),
            serverInfo=types.Implementation(name="mock-server", version="0.1.0"),
            instructions="The server instructions.",
        )
        assert _responses(streams) == [
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": None},
        ]

    @staticmethod
    @pytest.mark.parametrize(("name", "version"), [("test-client", "1.2.3"), ("Custom", "1.0")])
    def test_custom_client_info(streams: Streams, name: str, version: str) -> None:
        client_info = types.Implementation(name=name, version=version)

        with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams, client_info=client_info) as session:
            answered = server.submit(_answer, streams, INITIALIZE_RESULT)
            session.initialize()
            request = answered.result(timeout=5)

        assert request["params"]["clientInfo"] == {"name": name, "version": version}

    @staticmethod
    @pytest.mark.parametrize(
        ("sampling_callback", "list_roots_callback", "capabilities"),
        [
            pytest.param(_custom_sampling_callback, None, {"sampling": {}}, id="sampling"),
            pytest.param(None, _custom_list_roots_callback, {"roots": {"listChanged": True}}, id="roots"),
            pytest.param(
                _custom_sampling_callback,
                _custom_list_roots_callback,
                {"sampling": {}, "roots": {"listChanged": True}},
                id="both",
            ),
        ],
    )
    def test_capabilities_follow_custom_callbacks(
        streams: Streams,
        sampling_callback: SamplingFnT | None,
        list_roots_callback: ListRootsFnT | None,
        capabilities: dict[str, Any],
    ) -> None:
        with (
            ThreadPoolExecutor(max_workers=1) as server,
            ClientSession(
                *streams, sampling_callback=sampling_callback, list_roots_callback=list_roots_callback
            ) as session,
        ):
            answered = server.submit(_answer, streams, INITIALIZE_RESULT)
            session.initialize()
            request = answered.result(timeout=5)

        assert request["params"]["capabilities"] == capabilities

    @staticmethod
    def test_all_customizations_together(streams: Streams) -> None:
        logged: list[types.LoggingMessageNotificationParams] = []
        handled: list[IncomingMessage] = []

        def log(params: types.LoggingMessageNotificationParams) -> None:
            logged.append(params)

        def handle(message: IncomingMessage) -> None:
            handled.append(message)

        with (
            ThreadPoolExecutor(max_workers=1) as server,
            ClientSession(
                *streams,
                sampling_callback=_custom_sampling_callback,
                list_roots_callback=_custom_list_roots_callback,
                logging_callback=log,
                message_handler=handle,
                client_info=types.Implementation(name="Custom", version="1.0"),
            ) as session,
        ):
            answered = server.submit(_answer, streams, INITIALIZE_RESULT)
            session.initialize()
            request = answered.result(timeout=5)
            params: dict[str, object] = {"messages": [], "maxTokens": 100}
            streams[0].put(_message({"id": 1, "method": "sampling/createMessage", "params": params}))
            streams[0].put(_message({"id": 2, "method": "roots/list"}))
            streams[0].put(_message({"method": "notifications/message", "params": {"level": "info", "data": "x"}}))

        assert request["params"] == {
            "protocolVersion": types.LATEST_PROTOCOL_VERSION,
            "capabilities": {"sampling": {}, "roots": {"listChanged": True}},
            "clientInfo": {"name": "Custom", "version": "1.0"},
        }
        error = {"code": -32600, "message": "not supported", "data": None}
        assert _responses(streams) == [
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": None},
            {"jsonrpc": "2.0", "id": 1, "error": error},
            {"jsonrpc": "2.0", "id": 2, "error": error},
        ]
        assert logged == [types.LoggingMessageNotificationParams(level="info", data="x")]
        assert len(handled) == 1
        assert isinstance(handled[0], types.ServerNotification)

    @staticmethod
    def test_server_result_with_null_fields(streams: Streams) -> None:
        expected = types.InitializeResult(
            protocolVersion=types.LATEST_PROTOCOL_VERSION,
            capabilities=types.ServerCapabilities(),
            serverInfo=types.Implementation(name="test-server", version="1.0"),
        )

        with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams) as session:
            # Optional fields are sent as null instead of being left out.
            server.submit(_answer, streams, expected.model_dump(by_alias=True))
            assert session.initialize() == expected

    @staticmethod
    @pytest.mark.parametrize("version", ["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"])
    def test_supported_server_version(streams: Streams, version: str) -> None:
        with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams) as session:
            server.submit(_answer, streams, {**INITIALIZE_RESULT, "protocolVersion": version})
            assert session.initialize().protocolVersion == version

    @staticmethod
    @pytest.mark.parametrize("version", ["99.99.99", "0.0.1"])
    def test_unsupported_server_version(streams: Streams, version: str) -> None:
        with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams) as session:
            server.submit(_answer, streams, {**INITIALIZE_RESULT, "protocolVersion": version})
            with pytest.raises(RuntimeError) as exc:
                session.initialize()

        assert str(exc.value) == f"Unsupported protocol version from the server: {version}"
        # The handshake is not completed.
        assert _written(streams) == [None]


FILE_URI = AnyUrl("file:///test")
DOCS_URI = AnyUrl("https://docs.test/guide")


@pytest.mark.parametrize(
    ("call", "method", "params", "result_type", "payload"),
    [
        pytest.param(lambda s: s.send_ping(), "ping", None, types.EmptyResult, {}, id="ping"),
        pytest.param(
            lambda s: s.set_logging_level("debug"),
            "logging/setLevel",
            {"level": "debug"},
            types.EmptyResult,
            {},
            id="logging-debug",
        ),
        pytest.param(
            lambda s: s.set_logging_level("error"),
            "logging/setLevel",
            {"level": "error"},
            types.EmptyResult,
            {},
            id="logging-error",
        ),
        pytest.param(
            lambda s: s.list_resources(),
            "resources/list",
            None,
            types.ListResourcesResult,
            {"resources": [{"name": "readme", "uri": "file:///readme"}]},
            id="list-resources",
        ),
        pytest.param(
            lambda s: s.list_resources(),
            "resources/list",
            None,
            types.ListResourcesResult,
            {"resources": []},
            id="list-resources-empty",
        ),
        pytest.param(
            lambda s: s.list_resources(cursor="page-2"),
            "resources/list",
            {"cursor": "page-2"},
            types.ListResourcesResult,
            {"resources": [], "nextCursor": "page-3"},
            id="list-resources-cursor",
        ),
        pytest.param(
            lambda s: s.list_resources(cursor=""),
            "resources/list",
            {"cursor": ""},
            types.ListResourcesResult,
            {"resources": [], "nextCursor": "page-3"},
            id="list-resources-empty-cursor",
        ),
        pytest.param(
            lambda s: s.list_resource_templates(),
            "resources/templates/list",
            None,
            types.ListResourceTemplatesResult,
            {"resourceTemplates": [{"name": "file", "uriTemplate": "file:///{path}"}]},
            id="list-resource-templates",
        ),
        pytest.param(
            lambda s: s.list_resource_templates(),
            "resources/templates/list",
            None,
            types.ListResourceTemplatesResult,
            {"resourceTemplates": []},
            id="list-resource-templates-empty",
        ),
        pytest.param(
            lambda s: s.list_resource_templates(cursor="page-2"),
            "resources/templates/list",
            {"cursor": "page-2"},
            types.ListResourceTemplatesResult,
            {"resourceTemplates": [], "nextCursor": "page-3"},
            id="list-resource-templates-cursor",
        ),
        pytest.param(
            lambda s: s.list_resource_templates(cursor=""),
            "resources/templates/list",
            {"cursor": ""},
            types.ListResourceTemplatesResult,
            {"resourceTemplates": [], "nextCursor": "page-3"},
            id="list-resource-templates-empty-cursor",
        ),
        pytest.param(
            lambda s: s.read_resource(FILE_URI),
            "resources/read",
            {"uri": "file:///test"},
            types.ReadResourceResult,
            {"contents": [{"uri": "file:///test", "text": "content"}]},
            id="read-resource",
        ),
        pytest.param(
            lambda s: s.read_resource(DOCS_URI),
            "resources/read",
            {"uri": "https://docs.test/guide"},
            types.ReadResourceResult,
            {"contents": []},
            id="read-resource-empty",
        ),
        pytest.param(
            lambda s: s.subscribe_resource(FILE_URI),
            "resources/subscribe",
            {"uri": "file:///test"},
            types.EmptyResult,
            {},
            id="subscribe-file",
        ),
        pytest.param(
            lambda s: s.subscribe_resource(DOCS_URI),
            "resources/subscribe",
            {"uri": "https://docs.test/guide"},
            types.EmptyResult,
            {},
            id="subscribe-https",
        ),
        pytest.param(
            lambda s: s.unsubscribe_resource(FILE_URI),
            "resources/unsubscribe",
            {"uri": "file:///test"},
            types.EmptyResult,
            {},
            id="unsubscribe-file",
        ),
        pytest.param(
            lambda s: s.unsubscribe_resource(DOCS_URI),
            "resources/unsubscribe",
            {"uri": "https://docs.test/guide"},
            types.EmptyResult,
            {},
            id="unsubscribe-https",
        ),
        pytest.param(
            lambda s: s.call_tool("test-tool", arguments={"arg": 1}),
            "tools/call",
            {"name": "test-tool", "arguments": {"arg": 1}},
            types.CallToolResult,
            {"content": [], "isError": False},
            id="call-tool",
        ),
        pytest.param(
            lambda s: s.call_tool("broken-tool"),
            "tools/call",
            {"name": "broken-tool"},
            types.CallToolResult,
            {"content": [{"type": "text", "text": "failed"}], "isError": True},
            id="call-tool-error",
        ),
        pytest.param(
            lambda s: s.list_prompts(),
            "prompts/list",
            None,
            types.ListPromptsResult,
            {"prompts": [{"name": "greeting"}]},
            id="list-prompts",
        ),
        pytest.param(
            lambda s: s.list_prompts(),
            "prompts/list",
            None,
            types.ListPromptsResult,
            {"prompts": []},
            id="list-prompts-empty",
        ),
        pytest.param(
            lambda s: s.list_prompts(cursor="page-2"),
            "prompts/list",
            {"cursor": "page-2"},
            types.ListPromptsResult,
            {"prompts": [], "nextCursor": "page-3"},
            id="list-prompts-cursor",
        ),
        pytest.param(
            lambda s: s.list_prompts(cursor=""),
            "prompts/list",
            {"cursor": ""},
            types.ListPromptsResult,
            {"prompts": [], "nextCursor": "page-3"},
            id="list-prompts-empty-cursor",
        ),
        pytest.param(
            lambda s: s.get_prompt("test-prompt"),
            "prompts/get",
            {"name": "test-prompt"},
            types.GetPromptResult,
            {"messages": []},
            id="get-prompt",
        ),
        pytest.param(
            lambda s: s.get_prompt("greeting", arguments={"who": "Ada"}),
            "prompts/get",
            {"name": "greeting", "arguments": {"who": "Ada"}},
            types.GetPromptResult,
            {"messages": [{"role": "user", "content": {"type": "text", "text": "Hello Ada"}}]},
            id="get-prompt-arguments",
        ),
        pytest.param(
            lambda s: s.complete(
                types.PromptReference(type="ref/prompt", name="test"), argument={"name": "val", "value": "x"}
            ),
            "completion/complete",
            {"ref": {"type": "ref/prompt", "name": "test"}, "argument": {"name": "val", "value": "x"}},
            types.CompleteResult,
            {"completion": {"values": [], "hasMore": False}},
            id="complete-prompt",
        ),
        pytest.param(
            lambda s: s.complete(
                types.ResourceTemplateReference(type="ref/resource", uri="file:///{path}"),
                argument={"name": "path", "value": "re"},
            ),
            "completion/complete",
            {"ref": {"type": "ref/resource", "uri": "file:///{path}"}, "argument": {"name": "path", "value": "re"}},
            types.CompleteResult,
            {"completion": {"values": ["readme"], "hasMore": True}},
            id="complete-resource",
        ),
        pytest.param(
            lambda s: s.list_tools(),
            "tools/list",
            None,
            types.ListToolsResult,
            {"tools": []},
            id="list-tools",
        ),
        pytest.param(
            lambda s: s.list_tools(cursor="page-2"),
            "tools/list",
            {"cursor": "page-2"},
            types.ListToolsResult,
            {"tools": [{"name": "search", "inputSchema": {"type": "object"}}], "nextCursor": "page-3"},
            id="list-tools-cursor",
        ),
        pytest.param(
            lambda s: s.list_tools(cursor=""),
            "tools/list",
            {"cursor": ""},
            types.ListToolsResult,
            {"tools": []},
            id="list-tools-empty-cursor",
        ),
    ],
)
def test_client_request(
    streams: Streams,
    call: Callable[[ClientSession], types.Result],
    method: str,
    params: dict[str, Any] | None,
    result_type: type[types.Result],
    payload: dict[str, Any],
) -> None:
    with ThreadPoolExecutor(max_workers=1) as server, ClientSession(*streams) as session:
        answered = server.submit(_answer, streams, payload)
        result = call(session)
        request = answered.result(timeout=5)

    assert request == {"jsonrpc": "2.0", "id": 0, "method": method, "params": params}
    assert type(result) is result_type
    assert result.model_dump(by_alias=True, mode="json", exclude_none=True) == payload


@pytest.mark.parametrize(
    ("token", "progress", "total", "params"),
    [
        pytest.param(
            "token", 50.0, 100.0, {"progressToken": "token", "progress": 50.0, "total": 100.0}, id="with-total"
        ),
        pytest.param(7, 0.25, None, {"progressToken": 7, "progress": 0.25}, id="without-total"),
    ],
)
def test_send_progress_notification(
    streams: Streams, token: str | int, progress: float, total: float | None, params: dict[str, Any]
) -> None:
    ClientSession(*streams).send_progress_notification(progress_token=token, progress=progress, total=total)

    assert _written(streams) == [{"jsonrpc": "2.0", "method": "notifications/progress", "params": params}]


def test_send_roots_list_changed(streams: Streams) -> None:
    ClientSession(*streams).send_roots_list_changed()

    assert _written(streams) == [{"jsonrpc": "2.0", "method": "notifications/roots/list_changed", "params": None}]


class TestServerRequests:
    """Requests from the server go through the receive loop and are answered there."""

    SAMPLING_PARAMS = {
        "messages": [{"role": "user", "content": {"type": "text", "text": "hi"}}],
        "maxTokens": 100,
        "_meta": {"progressToken": "tok"},
    }

    @staticmethod
    def test_sampling_callback(streams: Streams) -> None:
        replies = [
            types.CreateMessageResult(
                role="assistant", content=types.TextContent(type="text", text="hello"), model="gpt-4"
            ),
        ]

        def sample(
            context: RequestContext[ClientSession, object], params: types.CreateMessageRequestParams
        ) -> types.CreateMessageResult | types.ErrorData:
            # A failed check stops the receive loop, and leaving the session raises it again.
            assert context.request_id == 5
            assert context.meta == types.RequestParams.Meta(progressToken="tok")
            assert context.session is session
            assert context.lifespan_context is None
            assert params == types.CreateMessageRequestParams(
                messages=[types.SamplingMessage(role="user", content=types.TextContent(type="text", text="hi"))],
                maxTokens=100,
                _meta=types.RequestParams.Meta(progressToken="tok"),
            )
            return replies.pop()

        with ClientSession(*streams, sampling_callback=sample) as session:
            params = TestServerRequests.SAMPLING_PARAMS
            streams[0].put(_message({"id": 5, "method": "sampling/createMessage", "params": params}))

        assert _responses(streams) == [
            {
                "jsonrpc": "2.0",
                "id": 5,
                "result": {
                    "role": "assistant",
                    "content": {"type": "text", "text": "hello"},
                    "model": "gpt-4",
                },
            },
        ]

    @staticmethod
    def test_sampling_callback_with_minimal_request(streams: Streams) -> None:
        replies = [
            types.CreateMessageResult(role="user", content=types.TextContent(type="text", text="short"), model="small"),
        ]

        def sample(
            context: RequestContext[ClientSession, object], params: types.CreateMessageRequestParams
        ) -> types.CreateMessageResult | types.ErrorData:
            assert context == RequestContext(request_id=1, meta=None, session=session, lifespan_context=None)
            assert params == types.CreateMessageRequestParams(messages=[], maxTokens=7)
            return replies.pop()

        with ClientSession(*streams, sampling_callback=sample) as session:
            request_params: dict[str, object] = {"messages": [], "maxTokens": 7}
            streams[0].put(_message({"id": 1, "method": "sampling/createMessage", "params": request_params}))

        result = {"role": "user", "content": {"type": "text", "text": "short"}, "model": "small"}
        assert _responses(streams) == [{"jsonrpc": "2.0", "id": 1, "result": result}]

    @staticmethod
    @pytest.mark.parametrize(
        ("roots", "expected"),
        [
            pytest.param([], [], id="empty"),
            pytest.param(
                [types.Root(uri=FileUrl("file:///workspace"), name="workspace")],
                [{"uri": "file:///workspace", "name": "workspace"}],
                id="one",
            ),
        ],
    )
    def test_list_roots_callback(streams: Streams, roots: list[types.Root], expected: list[dict[str, str]]) -> None:
        replies = [types.ListRootsResult(roots=roots)]

        def list_roots(context: RequestContext[ClientSession, object]) -> types.ListRootsResult | types.ErrorData:
            assert context == RequestContext(request_id="roots-1", meta=None, session=session, lifespan_context=None)
            return replies.pop()

        with ClientSession(*streams, list_roots_callback=list_roots) as session:
            streams[0].put(_message({"id": "roots-1", "method": "roots/list"}))

        assert _responses(streams) == [{"jsonrpc": "2.0", "id": "roots-1", "result": {"roots": expected}}]

    @staticmethod
    def test_default_callbacks(streams: Streams) -> None:
        """Unsupported requests get an error, ping an empty result, and none reaches the message handler."""
        handled: list[IncomingMessage] = []

        def handle(message: IncomingMessage) -> None:
            handled.append(message)

        with ClientSession(*streams, message_handler=handle) as session:
            params = TestServerRequests.SAMPLING_PARAMS
            streams[0].put(_message({"id": 1, "method": "sampling/createMessage", "params": params}))
            streams[0].put(_message({"id": 2, "method": "roots/list"}))
            streams[0].put(_message({"id": "ping-3", "method": "ping"}))

        assert _responses(streams) == [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {"code": -32600, "message": "Sampling not supported", "data": None},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "error": {"code": -32600, "message": "List roots not supported", "data": None},
            },
            {"jsonrpc": "2.0", "id": "ping-3", "result": {}},
        ]
        assert handled == []
        assert session._in_flight == {}


class TestIncomingMessages:
    LOG_INFO = {"method": "notifications/message", "params": {"level": "info", "data": {"msg": "test"}}}
    LOG_ERROR = {"method": "notifications/message", "params": {"level": "error", "data": "disk full"}}
    RESOURCES_CHANGED = {"method": "notifications/resources/list_changed"}

    @staticmethod
    def test_custom_handlers(streams: Streams) -> None:
        logged: list[types.LoggingMessageNotificationParams] = []
        handled: list[IncomingMessage] = []
        error = ValueError("broken transport")

        def log(params: types.LoggingMessageNotificationParams) -> None:
            logged.append(params)

        def handle(message: IncomingMessage) -> None:
            handled.append(message)

        with ClientSession(*streams, logging_callback=log, message_handler=handle):
            streams[0].put(_message(TestIncomingMessages.LOG_INFO))
            streams[0].put(_message(TestIncomingMessages.LOG_ERROR))
            streams[0].put(_message(TestIncomingMessages.RESOURCES_CHANGED))
            streams[0].put(error)

        # Only log messages reach the logging callback; the handler gets everything in order.
        assert logged == [
            types.LoggingMessageNotificationParams(level="info", data={"msg": "test"}),
            types.LoggingMessageNotificationParams(level="error", data="disk full"),
        ]
        assert len(handled) == 4
        roots = [message.root for message in handled if isinstance(message, types.ServerNotification)]
        assert [type(root) for root in roots] == [
            types.LoggingMessageNotification,
            types.LoggingMessageNotification,
            types.ResourceListChangedNotification,
        ]
        assert [root.params for root in roots] == [*logged, None]
        assert handled[3] is error

    @staticmethod
    def test_only_logging_callback(streams: Streams) -> None:
        logged: list[types.LoggingMessageNotificationParams] = []

        def log(params: types.LoggingMessageNotificationParams) -> None:
            logged.append(params)

        with ClientSession(*streams, logging_callback=log):
            streams[0].put(_message(TestIncomingMessages.LOG_INFO))

        assert logged == [types.LoggingMessageNotificationParams(level="info", data={"msg": "test"})]

    @staticmethod
    def test_only_message_handler(streams: Streams) -> None:
        handled: list[IncomingMessage] = []
        error = ValueError("broken transport")

        def handle(message: IncomingMessage) -> None:
            handled.append(message)

        with ClientSession(*streams, message_handler=handle):
            streams[0].put(error)

        assert handled == [error]

    @staticmethod
    def test_default_handlers_ignore_notifications(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="core.mcp.session.base_session"):
            with ClientSession(*streams):
                streams[0].put(_message(TestIncomingMessages.LOG_INFO))
                streams[0].put(_message(TestIncomingMessages.RESOURCES_CHANGED))

        assert _written(streams) == [None]
        # A failing callback or handler would only be logged.
        assert "Failed to validate notification" not in caplog.text

    @staticmethod
    def test_default_message_handler(streams: Streams) -> None:
        # Exception case
        with pytest.raises(ValueError, match="test error"):
            _default_message_handler(Exception("test error"))

        # Notification case - should do nothing
        _default_message_handler(types.ServerNotification(root=types.ToolListChangedNotification()))

        # RequestResponder case - should do nothing
        read_stream, write_stream = streams
        session = ClientSession(read_stream, write_stream)
        with RequestResponder(
            request_id=1,
            request_meta=None,
            request=types.ServerRequest(root=types.PingRequest()),
            session=session,
            on_complete=lambda _responder: None,
        ) as responder:
            _default_message_handler(responder)
            assert not responder.completed

    @staticmethod
    def test_default_message_handler_stops_session_on_exception(streams: Streams) -> None:
        streams[0].put(Exception("test error"))
        session = ClientSession(*streams)
        session.__enter__()

        with pytest.raises(ValueError, match="test error"):
            session.__exit__(None, None, None)
