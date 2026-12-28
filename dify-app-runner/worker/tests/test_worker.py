import socket

import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from graphon.engine.command import InMemoryChannel

from dify_app_runner import ipc
from dify_app_runner.control import AbortBroadcaster
from dify_app_runner.execution import execute
from dify_app_runner.worker import listen_for_control


@pytest.mark.parametrize("header", [b"\x01\x01\x00\x40\x00\x01", b"\x02\x01\0\0\0\0", b"\x01\x11\0\0\0\0"])
def test_invalid_header_rejected_before_payload(header: bytes) -> None:
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(header)
        writer.shutdown(socket.SHUT_WR)
        with pytest.raises(ValueError):
            ipc.read_request(reader)


def test_truncated_request() -> None:
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b"\x01\x01\0\0\0\x04abc")
        writer.shutdown(socket.SHUT_WR)
        with pytest.raises(EOFError):
            ipc.read_request(reader)


@pytest.mark.parametrize(
    "source", [b"not a workflow", b'{"graph":{"nodes":[{"id":"x","data":{"type":"http-request"}}],"edges":[]}}']
)
def test_invalid_workflow_fails_closed(source: bytes) -> None:
    events: list[app.ApplicationEvent] = []
    response = execute(app.InvokeRequest(run_id="bad", inline_dsl=source), events.append, InMemoryChannel())
    assert response.state == app.RUN_STATE_FAILED and response.error
    (finished,) = events
    assert finished.run_id == "bad" and finished.WhichOneof("event") == "workflow_finished"
    assert finished.workflow_finished.status == "failed"
    assert finished.workflow_finished.error == response.error


@pytest.mark.parametrize(("kind", "reason"), [(0x21, "Stop requested"), (0x22, "Execution timed out")])
def test_graphon_abort(kind: int, reason: str) -> None:
    request = app.InvokeRequest(
        app_id="demo",
        run_id="abort",
        inline_dsl=b"""
kind: graph
graph:
  nodes:
    - {id: entry, data: {type: start, title: Start, variables: []}}
    - {id: exit, data: {type: end, title: End, outputs: []}}
  edges: [{source: entry, target: exit}]
""",
    )
    commands = AbortBroadcaster()
    child = commands.channel()
    events: list[app.ApplicationEvent] = []
    reader, writer = socket.socketpair()
    with reader, writer:

        def observe(event: app.ApplicationEvent) -> None:
            events.append(event)
            if event.HasField("workflow_started"):
                writer.sendall(bytes([1, kind, 0, 0, 0, 0]))
                listen_for_control(reader, commands)

        result = execute(request, observe, commands.channel())
    for channel in (child, commands.channel()):
        (command,) = channel.fetch_commands()
        assert command.command_type == "abort" and command.reason == reason
    assert result.state == app.RUN_STATE_STOPPED and result.status == "STOPPED"
    assert reason in result.error
    assert events[-1].workflow_finished.status == "stopped"
    assert events[-1].workflow_finished.error == result.error


def test_control_must_be_empty() -> None:
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b"\x01\x21\0\0\0\x01")
        with pytest.raises(ValueError):
            ipc.read_control(reader)
