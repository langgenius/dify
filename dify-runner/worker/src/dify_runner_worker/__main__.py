"""Supervise pre-forked Graphon workers with clean-run reuse and dirty-run retirement."""

import multiprocessing as mp
import socket
import sys
from multiprocessing.connection import wait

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


def supervise(
    path: str, size: int, runtime_target: int | str, max_runs: int = DEFAULT_MAX_RUNS
) -> None:
    mp.set_forkserver_preload(_PRELOAD_MODULES)
    ctx = mp.get_context("forkserver")
    workers = {}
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
                    child.start()
                    workers[child.sentinel] = child
                    writer.close()
                    pending_readers.append((reader, child))
                for reader, child in pending_readers:
                    with reader:
                        readable = wait([reader, sys.stdin], timeout=15)
                        if sys.stdin in readable:
                            return
                        try:
                            if reader in readable and reader.recv_bytes() == b"ready":
                                continue
                        except (EOFError, OSError):
                            pass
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
                    child.close()
        finally:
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
