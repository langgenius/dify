from threading import Lock
from typing import TYPE_CHECKING
from weakref import WeakSet

from graphon.engine.command import AbortCommand, InMemoryChannel

if TYPE_CHECKING:
    import grpc


class AbortBroadcaster:
    """Each Graphon dispatcher drains its own queue. Remember cancellation for late subscribers."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._command: AbortCommand | None = None
        self._channels: WeakSet[InMemoryChannel] = WeakSet()
        self._calls: WeakSet[grpc.Call] = WeakSet()

    def channel(self) -> InMemoryChannel:
        channel = InMemoryChannel()
        with self._lock:
            if self._command is None:
                self._channels.add(channel)
            else:
                channel.send_command(self._command)
        return channel

    def track(self, call: "grpc.Call") -> None:
        with self._lock:
            if self._command is None:
                self._calls.add(call)
                return
        call.cancel()

    def abort(self, reason: str) -> None:
        with self._lock:
            self._command = AbortCommand(reason=reason)
            for channel in self._channels:
                channel.send_command(self._command)
            calls = list(self._calls)
        # A blocked stream can outlive Graphon's entire worker join timeout.
        for call in calls:
            call.cancel()
