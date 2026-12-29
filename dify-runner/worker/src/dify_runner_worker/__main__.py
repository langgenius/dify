"""Supervise pre-forked, single-use workers. Only children accept run data."""

import multiprocessing as mp
import socket
import sys
from multiprocessing.connection import wait

from .job import serve

_PRELOAD_MODULES = [
    "dify_runner_worker.execution",
    "dify_runner_core.node_factory",
    "dify_runner_core.bundled_tools",
    "dify_runner_core.nodes.host_form",
    "dify_runner_core.nodes.host_knowledge",
    "dify_runner_core.nodes.text_extractor",
    "dify_runner_core.nodes.workflow_tool",
]


def supervise(path: str, size: int, port: int) -> None:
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
                    child = ctx.Process(target=serve, args=(listener, port, writer))
                    child.start()
                    workers[child.sentinel] = child
                    writer.close()
                    pending_readers.append(reader)
                for reader in pending_readers:
                    with reader:
                        reader.recv_bytes()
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
    supervise(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
