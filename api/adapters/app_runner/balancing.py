"""Transport-only replica selection. Never persist an address or retry an admitted invocation."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import blake2b
from socket import SOCK_STREAM, getaddrinfo
from threading import Lock
from time import monotonic

import grpc


def resolve(host: str, port: int) -> set[str]:
    records = getaddrinfo(host, port, type=SOCK_STREAM)
    ips = {str(record[4][0]) for record in records}
    return {f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}" for ip in ips}


@dataclass(slots=True)
class _Replica:
    channel: grpc.Channel
    active: int = 0
    unavailable_until: float = 0


class ReplicaPool:
    """Prefer the same app's warm replica among equally busy peers. Load is process-local."""

    def __init__(self, host: str, port: int, connect: Callable[[str], grpc.Channel]) -> None:
        self._host = host
        self._port = port
        self._connect = connect
        self._lock = Lock()
        self._refresh_lock = Lock()
        self._expires = 0.0
        self._addresses: set[str] = set()
        self._live: dict[str, _Replica] = {}

    def _refresh(self) -> None:
        if monotonic() < self._expires:
            return
        with self._refresh_lock:
            if monotonic() < self._expires:
                return
            try:
                addresses = resolve(self._host, self._port)
            except OSError as exc:
                raise RuntimeError("Runner DNS lookup failed") from exc
            if not addresses:
                raise RuntimeError("No Ready Runner addresses")
            with self._lock:
                removed = [self._live.pop(addr) for addr in self._live.keys() - addresses]
                idle = [peer for peer in removed if not peer.active]
                self._addresses = addresses
                self._expires = monotonic() + 15
            for peer in idle:
                peer.channel.close()

    @contextmanager
    def acquire(self, app_id: str) -> Generator[grpc.Channel]:
        self._refresh()
        with self._lock:
            now = monotonic()

            def rank(addr: str) -> tuple[bool, int, bytes]:
                peer = self._live.get(addr)
                score = blake2b(f"{app_id}\0{addr}".encode(), digest_size=8).digest()
                return (peer is not None and peer.unavailable_until > now, peer.active if peer else 0, score)

            addr = min(self._addresses, key=rank)
            if addr not in self._live:
                self._live[addr] = _Replica(self._connect(addr))
            peer = self._live[addr]
            peer.active += 1
        try:
            yield peer.channel
        except grpc.RpcError as exc:
            # Only influence subsequent calls. A failed Invoke may already have committed.
            if isinstance(exc, grpc.Call) and exc.code() == grpc.StatusCode.UNAVAILABLE:
                with self._lock:
                    peer.unavailable_until = monotonic() + 5
            raise
        finally:
            with self._lock:
                peer.active -= 1
                drained = not peer.active and self._live.get(addr) is not peer
            if drained:
                peer.channel.close()
