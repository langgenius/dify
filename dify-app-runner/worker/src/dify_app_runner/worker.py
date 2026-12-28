from concurrent.futures import ThreadPoolExecutor
from socket import AF_UNIX, SHUT_RD, socket

from dify_app_proto.application.v1 import application_pb2 as app

from . import ipc
from .control import AbortBroadcaster
from .execution import execute


def listen_for_control(conn: socket, commands: AbortBroadcaster) -> tuple[int, int]:
    kind, next_seq = ipc.read_control(conn)
    if kind != ipc.FRAME_COMMIT:
        reason = "Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested"
        commands.abort(reason)
    return kind, next_seq


def serve_once(path: str, config: ipc.RuntimeConfig | None) -> None:
    with socket(AF_UNIX) as conn:
        conn.connect(path)
        request, bundle = ipc.read_request(conn)
        commands = AbortBroadcaster()
        with ThreadPoolExecutor(max_workers=1) as reader:
            decision = reader.submit(listen_for_control, conn, commands)
            try:
                if isinstance(request, app.ResumeRunRequest) or request.revision_id:
                    from .runtime import run_hosted

                    if config is None:
                        raise ValueError("missing runtime configuration")
                    result = run_hosted(config, conn, request, bundle, commands, decision)
                else:
                    result = execute(request, lambda event: ipc.send(conn, ipc.FRAME_EVENT, event), commands.channel())
                if result is not None:
                    ipc.send(conn, ipc.FRAME_RESULT, result)
            finally:
                conn.shutdown(SHUT_RD)
