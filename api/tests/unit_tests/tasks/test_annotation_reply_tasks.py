from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from tasks.annotation.disable_annotation_reply_task import disable_annotation_reply_task
from tasks.annotation.enable_annotation_reply_task import enable_annotation_reply_task


@contextmanager
def _session_with(scalar_results):
    session = MagicMock()
    session.scalar.side_effect = scalar_results
    yield session


def _run_enable(scalar_results):
    redis = MagicMock()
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


def _run_disable(scalar_results):
    redis = MagicMock()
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


def test_enable_marks_job_error_when_app_missing():
    redis = _run_enable([None])
    redis.setex.assert_any_call("enable_app_annotation_job_job-1", 600, "error")
    redis.setex.assert_any_call("enable_app_annotation_error_job-1", 600, "App not found: app-1")


def test_disable_marks_job_error_when_app_missing():
    redis = _run_disable([None, False])
    redis.setex.assert_any_call("disable_app_annotation_job_job-1", 600, "error")
    redis.setex.assert_any_call("disable_app_annotation_error_job-1", 600, "App not found: app-1")


def test_disable_marks_job_error_when_setting_missing():
    redis = _run_disable([MagicMock(), False, None])
    redis.setex.assert_any_call("disable_app_annotation_job_job-1", 600, "error")
    redis.setex.assert_any_call("disable_app_annotation_error_job-1", 600, "App annotation setting not found: app-1")
