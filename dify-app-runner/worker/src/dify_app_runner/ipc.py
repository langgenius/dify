from dataclasses import dataclass, field
from socket import socket
from struct import Struct

from dify_app_proto.application.v1 import application_pb2 as app
from google.protobuf.message import Message

HEADER = Struct("!BBI")
CURSOR = Struct("!Q")
FRAME_VERSION = 1
FRAME_INVOKE = 0x01
FRAME_BUNDLE = 0x02
FRAME_RESUME = 0x03
FRAME_ACCEPTED = 0x10
FRAME_EVENT = 0x11
FRAME_PREPARE = 0x12
FRAME_RESULT = 0x13
FRAME_REJECT = 0x14
FRAME_COMMIT = 0x20
FRAME_STOP = 0x21
FRAME_TIMEOUT = 0x22
MAX_FRAME_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    endpoint: str
    key: str = field(repr=False)
    ca: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.endpoint, str) or not self.endpoint.strip() or not isinstance(self.ca, str):
            raise ValueError("Invalid runtime endpoint or CA")
        if (
            not isinstance(self.key, str)
            or not self.key
            or not self.key.isascii()
            or not self.key.isprintable()
            or " " in self.key
        ):
            raise ValueError("Invalid runtime key")


def read_exact(conn: socket, size: int) -> bytes:
    data = bytearray(size)
    remaining = memoryview(data)
    while remaining:
        count = conn.recv_into(remaining)
        if not count:
            raise EOFError("incomplete frame")
        remaining = remaining[count:]
    return bytes(data)


def read_frame(conn: socket, *expected: int) -> tuple[int, bytes]:
    version, kind, size = HEADER.unpack(read_exact(conn, HEADER.size))
    if version != FRAME_VERSION or kind not in expected or size > MAX_FRAME_BYTES:
        raise ValueError("invalid request frame")
    return kind, read_exact(conn, size)


def read_request(conn: socket) -> tuple[app.InvokeRequest | app.ResumeRunRequest, bytes]:
    kind, data = read_frame(conn, FRAME_INVOKE, FRAME_RESUME)
    if kind == FRAME_RESUME:
        return app.ResumeRunRequest.FromString(data), b""
    request = app.InvokeRequest.FromString(data)
    return request, read_frame(conn, FRAME_BUNDLE)[1] if request.revision_id else b""


def read_control(conn: socket) -> tuple[int, int]:
    version, kind, size = HEADER.unpack(read_exact(conn, HEADER.size))
    if version != FRAME_VERSION:
        raise ValueError("invalid control frame")
    if kind == FRAME_COMMIT and size == CURSOR.size:
        return kind, CURSOR.unpack(read_exact(conn, size))[0]
    if kind in (FRAME_STOP, FRAME_TIMEOUT) and size == 0:
        return kind, 0
    raise ValueError("invalid control frame")


def send(conn: socket, kind: int, message: Message | None = None) -> None:
    if message is not None and message.ByteSize() > MAX_FRAME_BYTES:
        raise ValueError("frame too large")
    payload = message.SerializeToString() if message is not None else b""
    conn.sendall(HEADER.pack(FRAME_VERSION, kind, len(payload)) + payload)
