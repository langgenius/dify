from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import patch

from tasks.annotation.disable_annotation_reply_task import disable_annotation_reply_task
from tasks.annotation.enable_annotation_reply_task import enable_annotation_reply_task


class _FakeSession:
    def __init__(self, scalar_results: list[object]) -> None:
        self._scalar_results = iter(scalar_results)

    def scalar(self, _statement: object) -> object:
        return next(self._scalar_results)


class _FakeRedis:
    def __init__(self) -> None:
        self.setex_calls: list[tuple[str, int, str]] = []

    def setex(self, key: str, ttl: int, value: str) -> None:
        self.setex_calls.append((key, ttl, value))

    def expire(self, _key: str, _ttl: int) -> None:
        pass


@contextmanager
def _session_with(scalar_results: list[object]) -> Generator[_FakeSession]:
    yield _FakeSession(scalar_results)


def _run_enable(scalar_results: list[object]) -> _FakeRedis:
    redis = _FakeRedis()
    with (
        patch(
            "tasks.annotation.enable_annotation_reply_task.session_factory.create_session",
            side_effect=lambda: _session_with(scalar_results),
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
    return redis


def _run_disable(scalar_results: list[object]) -> _FakeRedis:
    redis = _FakeRedis()
    with (
        patch(
            "tasks.annotation.disable_annotation_reply_task.session_factory.create_session",
            side_effect=lambda: _session_with(scalar_results),
        ),
        patch("tasks.annotation.disable_annotation_reply_task.redis_client", redis),
        patch("tasks.annotation.disable_annotation_reply_task.RedisAnnotationReplyJobRepository"),
    ):
        disable_annotation_reply_task.run(job_id="job-1", app_id="app-1", tenant_id="tenant-1")
    return redis


def test_enable_marks_job_error_when_app_missing() -> None:
    redis = _run_enable([None])
    assert ("enable_app_annotation_job_job-1", 600, "error") in redis.setex_calls
    assert ("enable_app_annotation_error_job-1", 600, "App not found: app-1") in redis.setex_calls


def test_disable_marks_job_error_when_app_missing() -> None:
    redis = _run_disable([None, False])
    assert ("disable_app_annotation_job_job-1", 600, "error") in redis.setex_calls
    assert ("disable_app_annotation_error_job-1", 600, "App not found: app-1") in redis.setex_calls


def test_disable_marks_job_error_when_setting_missing() -> None:
    redis = _run_disable([object(), False, None])
    assert ("disable_app_annotation_job_job-1", 600, "error") in redis.setex_calls
    assert ("disable_app_annotation_error_job-1", 600, "App annotation setting not found: app-1") in redis.setex_calls
