from socket import AF_UNIX, SHUT_RD, socket
from threading import Thread

from graphon.engine.command import AbortCommand, InMemoryChannel

from . import ipc
from .execution import execute


def listen_for_abort(conn: socket, commands: InMemoryChannel) -> None:
    try:
        kind = ipc.read_control(conn)
    except (EOFError, ConnectionResetError):
        return
    reason = "Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested"
    commands.send_command(AbortCommand(reason=reason))


def serve_once(path: str) -> None:
    with socket(AF_UNIX) as conn:
        conn.connect(path)
        request = ipc.read_request(conn)
        commands = InMemoryChannel()
        reader = Thread(target=listen_for_abort, args=(conn, commands), daemon=True)
        reader.start()
        result = execute(request, lambda event: ipc.send(conn, event), commands)
        ipc.send(conn, result)
        conn.shutdown(SHUT_RD)
        reader.join()
