"""Supervise pre-forked Graphon workers with clean-run reuse and dirty-run retirement."""

import json
import multiprocessing as mp
import os
import socket
import struct
import sys
import time
from contextlib import suppress
from multiprocessing.connection import wait
from uuid import UUID

from .job import DEFAULT_MAX_RUNS, serve

_PRELOAD_MODULES = [
    "dify_runner_worker.execution",
    "dify_runner_core.node_factory",
    "dify_runner_core.bundled_tools",
    "dify_runner_core.nodes.host_form",
    "dify_runner_core.nodes.host_knowledge",
    "dify_runner_core.nodes.text_extractor",
    "dify_runner_core.nodes.workflow_tool",
]


def _record_exit(reader, pid, startup_ms):
    """Consume at most one fixed-size retirement notice after child exit; never print child data."""
    with reader, suppress(EOFError, OSError, ValueError, struct.error):
        if reader.poll():
            raw, retiring = struct.unpack("!36sd", reader.recv_bytes(44))
            run_id = str(UUID(raw.decode("ascii")))
            if run_id.encode() == raw:
                print(
                    json.dumps(
                        {
                            "audit": "runner_rpc",
                            "role": "supervisor",
                            "method": "worker_retire",
                            "replica": socket.gethostname(),
                            "pid": pid,
                            "run_id": run_id,
                            "startup_ms": startup_ms,
                            "duration_ms": (time.monotonic() - retiring) * 1000,
                        }
                    ),
                    file=sys.stderr,
                    flush=True,
                )


def supervise(
    path: str, size: int, runtime_target: int | str, max_runs: int = DEFAULT_MAX_RUNS
) -> None:
    mp.set_forkserver_preload(_PRELOAD_MODULES)
    ctx = mp.get_context("forkserver")
    workers = {}
    timings = os.environ.get("DIFY_WORKER_TIMINGS") == "1"
    notices = {}
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(path)
        listener.listen(max(size * 4, 32))
        ready = False
        try:
            while True:
                pending_readers = []
                while len(workers) < size:
                    reader, writer = ctx.Pipe(duplex=False)
                    child = ctx.Process(
                        target=serve,
                        args=(listener, runtime_target, writer, max_runs),
                    )
                    started = time.monotonic()
                    child.start()
                    workers[child.sentinel] = child
                    writer.close()
                    pending_readers.append((reader, child, started))
                for reader, child, started in pending_readers:
                    try:
                        readable = wait([reader, sys.stdin], timeout=15)
                        if sys.stdin in readable:
                            return
                        try:
                            if reader in readable and reader.recv_bytes() == b"ready":
                                if timings:
                                    notices[child.sentinel] = (
                                        reader,
                                        (time.monotonic() - started) * 1000,
                                    )
                                continue
                        except (EOFError, OSError):
                            pass
                    finally:
                        if child.sentinel not in notices:
                            reader.close()
                    workers.pop(child.sentinel)
                    if child.is_alive():
                        child.kill()
                    child.join()
                    child.close()
                if len(workers) < size:
                    if wait([sys.stdin], timeout=0.25):
                        return
                    continue
                if not ready:
                    print("READY", flush=True)
                    ready = True
                finished = wait([sys.stdin, *workers])
                if sys.stdin in finished:
                    return
                for sentinel in finished:
                    child = workers.pop(sentinel)
                    child.join()
                    if sentinel in notices:
                        reader, startup_ms = notices.pop(sentinel)
                        _record_exit(reader, child.pid, startup_ms)
                    child.close()
        finally:
            for reader, _ in notices.values():
                reader.close()
            for child in workers.values():
                child.kill()
                child.join()
                child.close()


if __name__ == "__main__":
    raw_target: int | str = sys.argv[3]
    if raw_target.isdigit():
        raw_target = int(raw_target)
    max_runs = int(sys.argv[4]) if len(sys.argv) > 4 else DEFAULT_MAX_RUNS
    supervise(sys.argv[1], int(sys.argv[2]), raw_target, max_runs)
