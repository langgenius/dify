import socket

import pytest
from dify_app_proto.application.v1 import application_pb2 as app

from dify_app_runner import ipc
from dify_app_runner.execution import execute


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
    response = execute(app.InvokeRequest(run_id="bad", inline_dsl=source), events.append)
    assert response.state == app.RUN_STATE_FAILED and response.error
    (finished,) = events
    assert finished.run_id == "bad" and finished.WhichOneof("event") == "workflow_finished"
    assert finished.workflow_finished.status == "failed"
    assert finished.workflow_finished.error == response.error
