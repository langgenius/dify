import os
import signal
import socket
from contextlib import suppress

from .worker import serve_once


def serve(path: str, size: int) -> None:
    # Keep the parent single-threaded. Never create a gRPC channel before fork.
    # Wait synchronously so exits cannot be lost between fork and bookkeeping.
    signals = {signal.SIGCHLD, signal.SIGTERM, signal.SIGINT}
    signal.pthread_sigmask(signal.SIG_BLOCK, signals)
    children: set[int] = set()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(path)
        listener.listen(size)
        ready = False
        while True:
            while len(children) < size:
                pid = os.fork()
                if pid == 0:
                    signal.pthread_sigmask(signal.SIG_UNBLOCK, signals)
                    exit_code = 1
                    try:
                        serve_once(listener)
                        exit_code = 0
                    finally:
                        # Never run inherited cleanup handlers or print tenant data in tracebacks.
                        os._exit(exit_code)
                children.add(pid)
            if not ready:
                print("ready", flush=True)
                ready = True
            if signal.sigwait(signals) != signal.SIGCHLD:
                break
            while children:
                try:
                    pid, _ = os.waitpid(-1, os.WNOHANG)
                except ChildProcessError:
                    children.clear()
                    break
                if not pid:
                    break
                children.discard(pid)
    for pid in children:
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
    for pid in children:
        with suppress(ChildProcessError):
            os.waitpid(pid, 0)
