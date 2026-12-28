"""Supervise pre-forked, single-use workers. Only children accept run data."""

import multiprocessing as mp
import socket
import sys
from multiprocessing.connection import wait

from .job import serve


def supervise(path: str, size: int, port: int) -> None:
    mp.set_forkserver_preload(["dify_runner_worker.execution"])
    ctx = mp.get_context("forkserver")
    workers = {}
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(path)
        listener.listen(size)
        ready = False
        try:
            while True:
                while len(workers) < size:
                    reader, writer = ctx.Pipe(duplex=False)
                    child = ctx.Process(target=serve, args=(listener, port, writer))
                    child.start()
                    workers[child.sentinel] = child
                    writer.close()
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
