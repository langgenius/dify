import contextlib
import errno
import logging
import queue
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Generator, Mapping
from dataclasses import is_dataclass
from datetime import datetime
from enum import IntEnum, auto
from functools import cache
from typing import Any

from cachetools import TTLCache, cachedmethod
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy.orm import DeclarativeMeta

from core.app.apps.execution_coordinator import (
    AppExecutionCoordinator,
    AppExecutionState,
    set_app_task_stop_flag,
)
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    MessageQueueMessage,
    QueueErrorEvent,
    QueuePingEvent,
    QueueStopEvent,
    WorkflowQueueMessage,
)
from extensions.ext_redis import RedisClientWrapper, redis_client
from graphon.runtime import RuntimeState

logger = logging.getLogger(__name__)


def _is_broken_pipe_error(error: BaseException) -> bool:
    current_error: BaseException | None = error
    while current_error is not None:
        if isinstance(current_error, BrokenPipeError):
            return True
        if isinstance(current_error, OSError) and current_error.errno == errno.EPIPE:
            return True
        current_error = current_error.__cause__ or current_error.__context__
    return False


DEFAULT_QUEUE_MAXSIZE = 1024


class PublishFrom(IntEnum):
    APPLICATION_MANAGER = auto()
    TASK_PIPELINE = auto()


class AppQueueManager(ABC):
    def __init__(
        self,
        task_id: str,
        user_id: str,
        invoke_from: InvokeFrom,
        *,
        maxsize: int = DEFAULT_QUEUE_MAXSIZE,
    ):
        if not user_id:
            raise ValueError("user is required")
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")

        self._task_id = task_id
        self._user_id = user_id
        self._invoke_from = invoke_from
        self.invoke_from = invoke_from  # Public accessor for invoke_from

        user_prefix = "account" if self._invoke_from.runs_as_account() else "end-user"
        self._task_belong_cache_key = AppQueueManager._generate_task_belong_cache_key(self._task_id)
        redis_client.setex(self._task_belong_cache_key, 1800, f"{user_prefix}-{self._user_id}")

        q: queue.Queue[WorkflowQueueMessage | MessageQueueMessage | None] = queue.Queue(maxsize=maxsize)

        self._q = q
        self._graph_runtime_state: RuntimeState | None = None
        self._stopped_cache: TTLCache[tuple, bool] = TTLCache(maxsize=1, ttl=1)
        self._cache_lock = threading.Lock()
        self._listener_segment_completed = threading.Event()
        self._listener_closed = threading.Event()
        self._stop_when_empty = threading.Event()
        self._listener_thread_id: int | None = None
        self._execution_coordinator = AppExecutionCoordinator(
            task_id=self._task_id,
            on_timeout=self._publish_timeout_stop,
        )

    def _drain_queue(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _put_queue_message(self, message: WorkflowQueueMessage | MessageQueueMessage) -> None:
        if self._listener_closed.is_set():
            return
        if threading.get_ident() == self._listener_thread_id:
            try:
                self._q.put_nowait(message)
            except queue.Full:
                if isinstance(message.event, QueuePingEvent):
                    return
                with contextlib.suppress(queue.Empty):
                    self._q.get_nowait()
                with contextlib.suppress(queue.Full):
                    self._q.put_nowait(message)
            return

        while not self._listener_closed.is_set():
            try:
                self._q.put(message, timeout=0.1)
                break
            except queue.Full:
                continue
        if self._listener_closed.is_set():
            self._drain_queue()

    def _put_sentinel(self) -> None:
        if self._listener_closed.is_set():
            return
        try:
            self._q.put_nowait(None)
        except queue.Full:
            if threading.get_ident() == self._listener_thread_id:
                self._stop_when_empty.set()
                return
            while not self._listener_closed.is_set():
                try:
                    self._q.put(None, timeout=0.1)
                    break
                except queue.Full:
                    continue
        if self._listener_closed.is_set():
            self._drain_queue()

    def listen(self) -> Generator[MessageQueueMessage | WorkflowQueueMessage]:
        """
        Listen to queue
        :return:
        """
        self._execution_coordinator.start_watchdog()
        start_time = time.monotonic()
        last_ping_time: int | float = 0
        self._listener_thread_id = threading.get_ident()
        try:
            while True:
                try:
                    message = self._q.get_nowait() if self._stop_when_empty.is_set() else self._q.get(timeout=1)
                    if message is None:
                        break

                    yield message
                except queue.Empty:
                    if self._stop_when_empty.is_set():
                        break
                    continue
                finally:
                    elapsed_time = time.monotonic() - start_time
                    manually_stopped = self._is_stopped()
                    if manually_stopped and self._execution_coordinator.request_abort("App task was stopped"):
                        # publish two messages to make sure the client can receive the stop signal
                        # and stop listening after the stop signal processed
                        self.publish(
                            QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL), PublishFrom.TASK_PIPELINE
                        )

                    if elapsed_time // 10 > last_ping_time:
                        self.publish(QueuePingEvent(), PublishFrom.TASK_PIPELINE)
                        last_ping_time = elapsed_time // 10
        finally:
            self._listener_closed.set()
            self._listener_thread_id = None
            self._drain_queue()
            self._execution_coordinator.listener_closed(segment_completed=self._listener_segment_completed.is_set())
            self._graph_runtime_state = None  # Release reference once consumers finish or close the generator.

    def stop_listen(self, *, execution_state: AppExecutionState) -> None:
        """Complete the current listener segment with an explicit execution state."""
        if execution_state is AppExecutionState.PAUSED:
            self._execution_coordinator.mark_paused()
        elif execution_state is AppExecutionState.TERMINAL:
            self._execution_coordinator.mark_terminal()
        else:
            raise ValueError(f"Unsupported listener completion state: {execution_state}")

        self._listener_segment_completed.set()
        self._clear_task_belong_cache()
        self._put_sentinel()

    @property
    def execution_state(self) -> AppExecutionState:
        return self._execution_coordinator.state

    def _publish_timeout_stop(self, reason: str) -> None:
        self.publish(
            QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL, reason=reason),
            PublishFrom.TASK_PIPELINE,
        )

    def _clear_task_belong_cache(self) -> None:
        """
        Remove the task belong cache key once listening is finished.
        """
        try:
            redis_client.delete(self._task_belong_cache_key)
        except RedisError:
            logger.exception(
                "Failed to clear task belong cache for task %s (key: %s)", self._task_id, self._task_belong_cache_key
            )

    def publish_error(self, e, pub_from: PublishFrom) -> None:
        """
        Publish error
        :param e: error
        :param pub_from: publish from
        :return:
        """
        self.publish(QueueErrorEvent(error=e), pub_from)

    @property
    def graph_runtime_state(self) -> RuntimeState | None:
        """Retrieve the attached graph runtime state, if available."""
        return self._graph_runtime_state

    @graph_runtime_state.setter
    def graph_runtime_state(self, graph_runtime_state: RuntimeState | None) -> None:
        """Attach the live graph runtime state reference for downstream consumers."""
        self._graph_runtime_state = graph_runtime_state

    def publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        """
        Publish event to queue
        :param event:
        :param pub_from:
        :return:
        """
        self._check_for_sqlalchemy_models(event)
        self._publish(event, pub_from)

    def is_stopped(self) -> bool:
        """Return whether the current task has been manually stopped."""
        return self._is_stopped()

    @abstractmethod
    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        """
        Publish event to queue
        :param event:
        :param pub_from:
        :return:
        """
        raise NotImplementedError

    @classmethod
    def set_stop_flag(
        cls, task_id: str, invoke_from: InvokeFrom, user_id: str, *, redis: RedisClientWrapper | None = None
    ) -> bool:
        """Set the task stop flag only for its owner; return whether it was accepted."""
        client = redis if redis is not None else redis_client
        result: Any | None = client.get(cls._generate_task_belong_cache_key(task_id))
        if result is None:
            return False

        user_prefix = "account" if invoke_from in {InvokeFrom.EXPLORE, InvokeFrom.DEBUGGER} else "end-user"
        if result.decode("utf-8") != f"{user_prefix}-{user_id}":
            return False

        stopped_cache_key = cls._generate_stopped_cache_key(task_id)
        client.setex(stopped_cache_key, 600, 1)
        return True

    @classmethod
    def set_stop_flag_no_user_check(cls, task_id: str) -> None:
        """
        Set task stop flag without user permission check.
        This method allows stopping workflows without user context.

        :param task_id: The task ID to stop
        :return:
        """
        set_app_task_stop_flag(task_id)

    @cachedmethod(lambda self: self._stopped_cache, lock=lambda self: self._cache_lock)
    def _is_stopped(self) -> bool:
        """Return whether the task has a stop flag.

        A broken Redis connection cannot establish that a stop was requested,
        so this check fails open to avoid interrupting the workflow generator.
        Other Redis errors retain their existing propagation behavior.
        """
        stopped_cache_key = AppQueueManager._generate_stopped_cache_key(self._task_id)
        try:
            result = redis_client.get(stopped_cache_key)
        except (BrokenPipeError, RedisError) as exc:
            if not _is_broken_pipe_error(exc):
                raise
            logger.warning(
                "Ignoring broken pipe while checking task stop flag; task=%s key=%s",
                self._task_id,
                stopped_cache_key,
                exc_info=True,
            )
            return False

        return result is not None

    @classmethod
    def _generate_task_belong_cache_key(cls, task_id: str) -> str:
        """
        Generate task belong cache key
        :param task_id: task id
        :return:
        """
        return f"generate_task_belong:{task_id}"

    @classmethod
    def _generate_stopped_cache_key(cls, task_id: str) -> str:
        """
        Generate stopped cache key
        :param task_id: task id
        :return:
        """
        return f"generate_task_stopped:{task_id}"

    def _check_for_sqlalchemy_models(self, data: Any):
        match data:
            case None | str() | int() | float() | bool() | bytes() | datetime():
                return
            case _ if isinstance(data, DeclarativeMeta) or hasattr(data, "_sa_instance_state"):
                raise TypeError(
                    "Critical Error: Passing SQLAlchemy Model instances that cause thread safety issues is not allowed."
                )
            case Mapping():
                for value in data.values():
                    self._check_for_sqlalchemy_models(value)
            case list() | tuple():
                for item in data:
                    self._check_for_sqlalchemy_models(item)
            case BaseModel():
                for value in data.__dict__.values():
                    self._check_for_sqlalchemy_models(value)
            case _ if is_dataclass(data) and not isinstance(data, type):
                for getter in _dataclass_slot_getters(type(data)):
                    self._check_for_sqlalchemy_models(getter(data))
                if hasattr(data, "__dict__"):
                    for value in data.__dict__.values():
                        self._check_for_sqlalchemy_models(value)


@cache
def _dataclass_slot_getters(cls: type) -> tuple[Callable[[Any], Any], ...]:
    getters: list[Callable[[Any], Any]] = []
    seen: set[str] = set()
    for base in cls.__mro__:
        slots = base.__dict__.get("__slots__", ())
        if isinstance(slots, str):
            slots = (slots,)
        for name in slots:
            if name in seen or name in {"__dict__", "__weakref__"}:
                continue
            seen.add(name)
            descriptor = base.__dict__.get(name)
            if descriptor is not None:
                getters.append(descriptor.__get__)
    return tuple(getters)
