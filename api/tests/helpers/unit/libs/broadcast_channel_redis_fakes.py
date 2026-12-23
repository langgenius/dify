"""In-memory Redis servers for the broadcast channel unit tests.

Reads block on a condition instead of sleeping, and only end when the test delivers something.
A subscription that relied on its poll interval to notice a close would therefore stay blocked.
"""

from __future__ import annotations

import queue
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from redis import Redis, RedisCluster
from redis.client import PubSub
from redis.cluster import ClusterNode
from redis.typing import ChannelT, EncodableT

type PubSubMessage = dict[str, object]
type StreamFields = dict[bytes, bytes | bytearray | str | int] | list[tuple[bytes, bytes]]
type StreamEntry = tuple[bytes, StreamFields]

# Upper bound for waits that end immediately unless the code under test is broken.
GUARD_SECONDS = 5.0

if TYPE_CHECKING:
    _RedisBase = Redis[bytes]
    _RedisClusterBase = RedisCluster[bytes]
else:
    _RedisBase = Redis
    _RedisClusterBase = RedisCluster


def run_in_thread[T](func: Callable[[], T]) -> Future[T]:
    """Run ``func`` in a daemon thread, so a stuck call fails its test instead of blocking the exit."""
    future: Future[T] = Future()

    def run() -> None:
        try:
            future.set_result(func())
        except BaseException as error:
            future.set_exception(error)

    threading.Thread(target=run, daemon=True).start()
    return future


def find_thread(name: str) -> threading.Thread:
    """Return the only live thread called ``name``."""
    (thread,) = [thread for thread in threading.enumerate() if thread.name == name]
    return thread


class SignallingQueue[T](queue.Queue[T]):
    """Queue that reports when a consumer has entered ``get``."""

    def __init__(self, maxsize: int = 0) -> None:
        super().__init__(maxsize)
        self.consumer_waiting = threading.Event()

    @override
    def get(self, block: bool = True, timeout: float | None = None) -> T:
        self.consumer_waiting.set()
        return super().get(block, timeout)


class TimesOutOnceQueue[T](queue.Queue[T]):
    """Queue whose first ``get`` ends without an item, as if its timeout had expired."""

    def __init__(self, maxsize: int = 0) -> None:
        super().__init__(maxsize)
        self.timed_out = False

    @override
    def get(self, block: bool = True, timeout: float | None = None) -> T:
        if not self.timed_out:
            self.timed_out = True
            raise queue.Empty
        return super().get(block, timeout)


@dataclass(frozen=True)
class PubSubRead:
    command: str
    ignore_subscribe_messages: bool
    timeout: float
    target_node: ClusterNode | None = None


class FakePubSub(PubSub):
    """One Pub/Sub connection.

    ``commands`` lists what was sent, in order. PubSub is not thread-safe, so a ``close`` that
    overlaps a read is listed as ``close-during-read``.
    """

    def __init__(self, *, auto_acknowledge: bool = True) -> None:
        self.auto_acknowledge = auto_acknowledge
        self.commands: list[tuple[str, ...]] = []
        self.reads: list[PubSubRead] = []
        self.command_errors: dict[str, Exception] = {}
        self._changed = threading.Condition()
        self._inbox: deque[PubSubMessage | Exception | None] = deque()
        self._reading = False

    def deliver(self, message_type: str, channel: ChannelT | None, data: EncodableT) -> None:
        self._put({"type": message_type, "pattern": None, "channel": channel, "data": data})

    def time_out_read(self) -> None:
        """Let one read return without a message."""
        self._put(None)

    def fail_read(self, error: Exception) -> None:
        self._put(error)

    def acknowledge(self) -> None:
        command, channel = self.commands[0]
        self.deliver(command, channel.encode(), 1)

    def wait_until_idle(self) -> None:
        """Wait until everything delivered was processed and the reader is blocked again."""
        with self._changed:
            assert self._changed.wait_for(lambda: self._reading and not self._inbox, GUARD_SECONDS)

    def wait_for_command_count(self, count: int, timeout: float) -> bool:
        with self._changed:
            return self._changed.wait_for(lambda: len(self.commands) >= count, timeout)

    def _put(self, item: PubSubMessage | Exception | None) -> None:
        with self._changed:
            self._inbox.append(item)
            self._changed.notify_all()

    def _send(self, *command: str) -> None:
        with self._changed:
            self.commands.append(command)
            self._changed.notify_all()
        if command[0] in self.command_errors:
            raise self.command_errors[command[0]]

    def _subscribe(self, command: str, channels: tuple[ChannelT, ...]) -> None:
        self._send(command, *map(str, channels))
        if self.auto_acknowledge:
            self.acknowledge()

    def _read(self, read: PubSubRead) -> PubSubMessage | None:
        with self._changed:
            self.reads.append(read)
            self._reading = True
            self._changed.notify_all()
            try:
                # Listener polls use a one second timeout. Ignoring it proves what woke them up.
                wait_seconds = GUARD_SECONDS if read.timeout == 1 else read.timeout
                if not self._changed.wait_for(lambda: self._inbox, wait_seconds):
                    return None
                item = self._inbox.popleft()
            finally:
                self._reading = False
        if isinstance(item, Exception):
            raise item
        return item

    @override
    def subscribe(self, *args: ChannelT, **kwargs: Callable[[PubSubMessage], None]) -> None:
        del kwargs
        self._subscribe("subscribe", args)

    def ssubscribe(self, *args: ChannelT, **kwargs: Callable[[PubSubMessage], None]) -> None:
        del kwargs
        self._subscribe("ssubscribe", args)

    @override
    def unsubscribe(self, *args: ChannelT) -> None:
        self._send("unsubscribe", *map(str, args))

    def sunsubscribe(self, *args: ChannelT) -> None:
        self._send("sunsubscribe", *map(str, args))

    @override
    def get_message(self, ignore_subscribe_messages: bool = False, timeout: float = 0.0) -> PubSubMessage | None:
        return self._read(PubSubRead("get_message", ignore_subscribe_messages, timeout))

    def get_sharded_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float = 0.0,
        target_node: ClusterNode | None = None,
    ) -> PubSubMessage | None:
        return self._read(PubSubRead("get_sharded_message", ignore_subscribe_messages, timeout, target_node))

    @override
    def close(self) -> None:
        self._send("close-during-read" if self._reading else "close")

    @override
    def reset(self) -> None:
        """Called on garbage collection; there is no connection to release."""


class PubSubServer:
    """Routes published messages. Regular and sharded channels are separate, as in Redis."""

    def __init__(self, *, auto_acknowledge: bool = True) -> None:
        self.auto_acknowledge = auto_acknowledge
        self.connections: list[FakePubSub] = []
        self.published: list[tuple[str, ChannelT, EncodableT]] = []
        self.publish_error: Exception | None = None

    def connect(self) -> FakePubSub:
        connection = FakePubSub(auto_acknowledge=self.auto_acknowledge)
        self.connections.append(connection)
        return connection

    def route(self, command: str, message_type: str, channel: ChannelT, payload: EncodableT) -> int:
        self.published.append((command, channel, payload))
        if self.publish_error is not None:
            # Redis is unreachable: the blocked reads end without a message.
            for connection in self.connections:
                connection.time_out_read()
            raise self.publish_error
        subscribe_command = "subscribe" if message_type == "message" else "ssubscribe"
        receivers = [
            connection for connection in self.connections if (subscribe_command, channel) in connection.commands
        ]
        for connection in receivers:
            connection.deliver(message_type, str(channel).encode(), payload)
        return len(receivers)


class FakePubSubRedis(_RedisBase):
    def __init__(self, server: PubSubServer) -> None:
        self._server = server

    @override
    def pubsub(self, *, shard_hint: str | None = None, ignore_subscribe_messages: bool = False) -> FakePubSub:
        del shard_hint, ignore_subscribe_messages
        return self._server.connect()

    @override
    def publish(self, channel: ChannelT, message: EncodableT, **kwargs: object) -> int:
        del kwargs
        return self._server.route("publish", "message", channel, message)

    def spublish(self, shard_channel: ChannelT, message: EncodableT) -> int:
        return self._server.route("spublish", "smessage", shard_channel, message)

    @override
    def close(self) -> None:
        """Called on garbage collection; there is no connection to release."""


class FakePubSubRedisCluster(_RedisClusterBase):
    def __init__(self, server: PubSubServer, nodes_by_key: dict[EncodableT, ClusterNode]) -> None:
        self._server = server
        self._nodes_by_key = nodes_by_key

    @override
    def get_node_from_key(self, key: EncodableT, replica: bool = False) -> ClusterNode | None:
        assert not replica
        return self._nodes_by_key[key]

    @override
    def pubsub(
        self, node: ClusterNode | None = None, host: str | None = None, port: int | None = None, **kwargs: object
    ) -> FakePubSub:
        del node, host, port, kwargs
        return self._server.connect()

    def spublish(self, shard_channel: ChannelT, message: EncodableT) -> int:
        return self._server.route("spublish", "smessage", shard_channel, message)

    @override
    def close(self) -> None:
        """Called on garbage collection; there is no connection to release."""


@dataclass(frozen=True)
class StreamRead:
    key: str
    last_id: bytes | str
    block: int | None
    count: int | None


class FakeStreamsRedis:
    """Redis Streams commands used by the channel.

    ``$`` means the newest entry when the read starts, as in Redis.
    """

    def __init__(self) -> None:
        self.entries: dict[str, list[StreamEntry]] = {}
        self.added: list[tuple[str, StreamFields, int | None]] = []
        self.expirations: list[tuple[str, int]] = []
        self.reads: list[StreamRead] = []
        self.boundary_reads: list[tuple[str, int | None]] = []
        self.command_errors: dict[str, Exception] = {}
        self._changed = threading.Condition()
        self._read_results: deque[Exception | None] = deque()
        self._blocked_reads: list[Callable[[], bool]] = []

    def xadd(self, key: str, fields: StreamFields, *, maxlen: int | None = None) -> bytes:
        self.added.append((key, fields, maxlen))
        if "xadd" in self.command_errors:
            # Redis is unreachable: the blocked read ends without an entry.
            self.time_out_read()
            raise self.command_errors["xadd"]
        with self._changed:
            stream = self.entries.setdefault(key, [])
            entry_id = f"{len(stream) + 1}-0".encode()
            stream.append((entry_id, fields))
            self._changed.notify_all()
        return entry_id

    def expire(self, key: str, seconds: int) -> None:
        self.expirations.append((key, seconds))
        if "expire" in self.command_errors:
            raise self.command_errors["expire"]

    def xrevrange(self, key: str, count: int | None = None) -> list[StreamEntry]:
        self.boundary_reads.append((key, count))
        if "xrevrange" in self.command_errors:
            raise self.command_errors["xrevrange"]
        return self.entries.get(key, [])[::-1][:count]

    def xread(
        self, streams: dict[str, bytes | str], block: int | None = None, count: int | None = None
    ) -> list[tuple[bytes, list[StreamEntry]]]:
        ((key, last_id),) = streams.items()
        with self._changed:
            self.reads.append(StreamRead(key, last_id, block, count))
            position = self._position(key, last_id)

            def pending() -> list[StreamEntry]:
                return self.entries.get(key, [])[position:][:count]

            def ready() -> bool:
                return bool(pending() or self._read_results)

            self._blocked_reads.append(ready)
            self._changed.notify_all()
            try:
                assert self._changed.wait_for(ready, GUARD_SECONDS)
            finally:
                self._blocked_reads.remove(ready)
            if pending():
                return [(key.encode(), pending())]
            result = self._read_results.popleft()
        if result is not None:
            raise result
        return []

    def time_out_read(self) -> None:
        """Let one blocked read return without entries."""
        self._end_read(None)

    def fail_read(self, error: Exception) -> None:
        self._end_read(error)

    def wait_until_idle(self, readers: int = 1) -> None:
        """Wait until ``readers`` listeners processed everything and are blocked in ``xread``."""

        def idle() -> bool:
            return len(self._blocked_reads) == readers and not any(ready() for ready in self._blocked_reads)

        with self._changed:
            assert self._changed.wait_for(idle, GUARD_SECONDS)

    def _end_read(self, result: Exception | None) -> None:
        with self._changed:
            self._read_results.append(result)
            self._changed.notify_all()

    def _position(self, key: str, last_id: bytes | str) -> int:
        if last_id == "$":
            return len(self.entries.get(key, []))
        if last_id == "0-0":
            return 0
        entry_ids: list[bytes | str] = [entry_id for entry_id, _ in self.entries[key]]
        return entry_ids.index(last_id) + 1
