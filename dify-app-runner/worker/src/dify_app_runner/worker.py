from concurrent.futures import ThreadPoolExecutor
from socket import AF_UNIX, SHUT_RD, socket

from graphon.engine.command import AbortCommand, InMemoryChannel

from . import ipc
from .execution import execute


def listen_for_control(conn: socket, commands: InMemoryChannel) -> int:
    kind = ipc.read_control(conn)
    if kind != ipc.FRAME_COMMIT:
        reason = "Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested"
        commands.send_command(AbortCommand(reason=reason))
    return kind


def serve_once(path: str, config: ipc.RuntimeConfig | None) -> None:
    with socket(AF_UNIX) as conn:
        conn.connect(path)
        request, bundle = ipc.read_request(conn)
        commands = InMemoryChannel()
        with ThreadPoolExecutor(max_workers=1) as reader:
            decision = reader.submit(listen_for_control, conn, commands)
            try:
                if request.revision_id:
                    from .runtime import run_published

                    if config is None:
                        raise ValueError("missing runtime configuration")
                    result = run_published(config, conn, request, bundle, commands, decision)
                else:
                    result = execute(request, lambda event: ipc.send(conn, ipc.FRAME_EVENT, event), commands)
                if result is not None:
                    ipc.send(conn, ipc.FRAME_RESULT, result)
            finally:
                conn.shutdown(SHUT_RD)
