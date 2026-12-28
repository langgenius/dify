from socket import socket
from struct import Struct

from dify_app_proto.application.v1 import application_pb2 as app

HEADER = Struct("!BBI")
FRAME_VERSION = 1
FRAME_INVOKE = 0x01
FRAME_EVENT = 0x11
FRAME_RESULT = 0x13
FRAME_STOP = 0x21
FRAME_TIMEOUT = 0x22
MAX_FRAME_BYTES = 4 * 1024 * 1024


def read_exact(conn: socket, size: int) -> bytes:
    data = bytearray(size)
    remaining = memoryview(data)
    while remaining:
        count = conn.recv_into(remaining)
        if not count:
            raise EOFError("incomplete frame")
        remaining = remaining[count:]
    return bytes(data)


def read_request(conn: socket) -> app.InvokeRequest:
    version, kind, size = HEADER.unpack(read_exact(conn, HEADER.size))
    # Inline requests consist of exactly one frame, including the DSL.
    if version != FRAME_VERSION or kind != FRAME_INVOKE or size > MAX_FRAME_BYTES:
        raise ValueError("invalid invoke frame")
    return app.InvokeRequest.FromString(read_exact(conn, size))


def read_control(conn: socket) -> int:
    version, kind, size = HEADER.unpack(read_exact(conn, HEADER.size))
    if version != FRAME_VERSION or kind not in (FRAME_STOP, FRAME_TIMEOUT) or size != 0:
        raise ValueError("invalid control frame")
    return kind


def send(conn: socket, message: app.ApplicationEvent | app.InvokeResponse) -> None:
    kind = FRAME_EVENT if isinstance(message, app.ApplicationEvent) else FRAME_RESULT
    if message.ByteSize() > MAX_FRAME_BYTES:
        raise ValueError("frame too large")
    payload = message.SerializeToString()
    conn.sendall(HEADER.pack(FRAME_VERSION, kind, len(payload)) + payload)
