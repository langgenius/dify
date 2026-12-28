import signal
from socket import socket

from . import ipc
from .execution import execute

# Go allows another five seconds for IPC before closing the connection.
EXECUTION_TIMEOUT_SECONDS = 60


def serve_once(listener: socket) -> None:
    with listener:
        conn, _ = listener.accept()
    with conn:
        signal.alarm(EXECUTION_TIMEOUT_SECONDS)
        request = ipc.read_request(conn)
        result = execute(request, lambda event: ipc.send(conn, event))
        ipc.send(conn, result)
