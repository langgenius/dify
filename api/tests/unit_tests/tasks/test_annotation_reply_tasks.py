from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import patch

from tasks.annotation.disable_annotation_reply_task import disable_annotation_reply_task
from tasks.annotation.enable_annotation_reply_task import enable_annotation_reply_task

_PENDING_TTL = 86400


class _FakeSession:
    def __init__(self, scalar_results: list[object], events: list[str]) -> None:
        self._scalar_results = iter(scalar_results)
        self._events = events

    def scalar(self, _statement: object) -> object:
        return next(self._scalar_results)

    def close(self) -> None:
        self._events.append("session-close")


class _FakeRedis:
    """Stateful stand-in tracking stored values and TTLs per key."""

    def __init__(self, events: list[str]) -> None:
        self._events = events
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    def seed_pending_job(self, action: str) -> None:
        self.values[f"{action}_app_annotation_job_job-1"] = "waiting"
        self.ttls[f"{action}_app_annotation_job_job-1"] = _PENDING_TTL
        self.values[f"{action}_app_annotation_job_owner_job-1"] = "tenant-1:app-1"
        self.ttls[f"{action}_app_annotation_job_owner_job-1"] = _PENDING_TTL

    def setex(self, key: str, ttl: int, value: str) -> None:
        self._events.append(f"redis-write:{key}")
        self.values[key] = value
        self.ttls[key] = ttl

    def expire(self, key: str, ttl: int) -> None:
        self._events.append(f"redis-write:{key}")
        if key in self.values:
            self.ttls[key] = ttl


@contextmanager
def _session_with(scalar_results: list[object], events: list[str]) -> Generator[_FakeSession]:
    yield _FakeSession(scalar_results, events)


def _run_enable(scalar_results: list[object]) -> tuple[_FakeRedis, list[str]]:
    events: list[str] = []
    redis = _FakeRedis(events)
    redis.seed_pending_job("enable")
    with (
        patch(
            "tasks.annotation.enable_annotation_reply_task.session_factory.create_session",
            side_effect=lambda: _session_with(scalar_results, events),
        ),
        patch("tasks.annotation.enable_annotation_reply_task.redis_client", redis),
        patch("tasks.annotation.enable_annotation_reply_task.RedisAnnotationReplyJobRepository"),
    ):
        enable_annotation_reply_task.run(
            job_id="job-1",
            app_id="app-1",
            user_id="user-1",
            tenant_id="tenant-1",
            score_threshold=0.5,
            embedding_provider_name="provider",
            embedding_model_name="model",
        )
    return redis, events


def _run_disable(scalar_results: list[object]) -> tuple[_FakeRedis, list[str]]:
    events: list[str] = []
    redis = _FakeRedis(events)
    redis.seed_pending_job("disable")
    with (
        patch(
            "tasks.annotation.disable_annotation_reply_task.session_factory.create_session",
            side_effect=lambda: _session_with(scalar_results, events),
        ),
        patch("tasks.annotation.disable_annotation_reply_task.redis_client", redis),
        patch("tasks.annotation.disable_annotation_reply_task.RedisAnnotationReplyJobRepository"),
    ):
        disable_annotation_reply_task.run(job_id="job-1", app_id="app-1", tenant_id="tenant-1")
    return redis, events


def _assert_terminal_error(redis: _FakeRedis, events: list[str], action: str, error: str) -> None:
    assert redis.values[f"{action}_app_annotation_job_job-1"] == "error"
    assert redis.values[f"{action}_app_annotation_error_job-1"] == error
    assert redis.ttls[f"{action}_app_annotation_job_job-1"] == 600
    assert redis.ttls[f"{action}_app_annotation_error_job-1"] == 600
    assert redis.ttls[f"{action}_app_annotation_job_owner_job-1"] == 600
    # The SQL session closes before any Redis result write.
    assert events[0] == "session-close"
    assert all(event.startswith("redis-write:") for event in events[1:])


def test_enable_marks_job_error_when_app_missing() -> None:
    redis, events = _run_enable([None])
    _assert_terminal_error(redis, events, "enable", "App not found: app-1")


def test_disable_marks_job_error_when_app_missing() -> None:
    redis, events = _run_disable([None, False])
    _assert_terminal_error(redis, events, "disable", "App not found: app-1")


def test_disable_marks_job_error_when_setting_missing() -> None:
    redis, events = _run_disable([object(), False, None])
    _assert_terminal_error(redis, events, "disable", "App annotation setting not found: app-1")
