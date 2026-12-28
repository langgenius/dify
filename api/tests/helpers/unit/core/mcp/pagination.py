"""Queue-backed JSON-RPC peer for real MCP client pagination tests."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import timedelta
from queue import Queue
from threading import Thread

from core.mcp.mcp_client import MCPClient
from core.mcp.session.client_session import ClientSession
from core.mcp.types import (
    ErrorData,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCRequest,
    JSONRPCResponse,
    ListToolsRequest,
    ListToolsResult,
    SessionMessage,
)


@contextmanager
def client_for_pages(
    pages: Mapping[str | None, ListToolsResult | ErrorData], client: MCPClient | None = None
) -> Generator[tuple[MCPClient, list[ListToolsRequest]]]:
    incoming: Queue[SessionMessage | Exception | None] = Queue()
    outgoing: Queue[SessionMessage | None] = Queue()
    requests: list[ListToolsRequest] = []
    errors: list[Exception] = []

    def serve_pages() -> None:
        while (message := outgoing.get()) is not None:
            request = message.message.root
            assert isinstance(request, JSONRPCRequest)
            try:
                payload = ListToolsRequest.model_validate({"method": request.method, "params": request.params})
                requests.append(payload)
                cursor = payload.params.cursor if payload.params is not None else None
                page = pages[cursor]
                response: JSONRPCResponse | JSONRPCError
                if isinstance(page, ErrorData):
                    response = JSONRPCError(jsonrpc="2.0", id=request.id, error=page)
                else:
                    response = JSONRPCResponse(
                        jsonrpc="2.0",
                        id=request.id,
                        result=page.model_dump(mode="json", by_alias=True, exclude_none=True),
                    )
            except Exception as error:
                errors.append(error)
                response = JSONRPCError(
                    jsonrpc="2.0", id=request.id, error=ErrorData(code=500, message="Unexpected pagination request")
                )
            incoming.put(SessionMessage(message=JSONRPCMessage(response)))

    thread = Thread(target=serve_pages, daemon=True)
    thread.start()
    client = client if client is not None else MCPClient("http://127.0.0.1:1/mcp")
    try:
        with client._exit_stack:
            client._session = client._exit_stack.enter_context(
                ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=2))
            )
            yield client, requests
    finally:
        outgoing.put(None)
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert not errors, errors
