import sys
from collections.abc import Callable
from types import ModuleType

import pytest

from services.retention.workflow_run.archive_download_adapters import (
    ArchiveDownloadSigningOptions,
    dispatch_workflow_run_archive_download_task,
    sign_workflow_run_archive_download_url,
)
from services.retention.workflow_run.archive_download_task import (
    WorkflowRunArchiveDownloadTask,
    build_pending_archive_download_task,
)


def _task(*, celery_task_id: str | None = "celery-task-1") -> WorkflowRunArchiveDownloadTask:
    return build_pending_archive_download_task(
        tenant_id="tenant-1",
        requested_by="account-1",
        year=2025,
        month=3,
        bundle_ids=["bundle-1"],
        bundle_refs=[("00-of-01", "bundle-1")],
        archive_bytes=1024,
        download_id="download-1",
    ).model_copy(update={"celery_task_id": celery_task_id})


def _patch_archive_download_task(
    monkeypatch: pytest.MonkeyPatch,
    *,
    apply_async: Callable[..., None],
) -> None:
    task_module = ModuleType("tasks.workflow_run_archive_download_tasks")
    celery_task = ModuleType("prepare_workflow_run_archive_download_task")
    celery_task.__dict__["apply_async"] = apply_async
    task_module.__dict__["prepare_workflow_run_archive_download_task"] = celery_task
    monkeypatch.setitem(sys.modules, task_module.__name__, task_module)


def test_dispatch_workflow_run_archive_download_task_enqueues_claimed_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, str], str]] = []

    def apply_async(*, args: tuple[str, str], task_id: str) -> None:
        calls.append((args, task_id))

    _patch_archive_download_task(monkeypatch, apply_async=apply_async)

    result = dispatch_workflow_run_archive_download_task(_task())

    assert result is None
    assert calls == [(("tenant-1", "download-1"), "celery-task-1")]


def test_dispatch_workflow_run_archive_download_task_requires_claim_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, str], str]] = []

    def apply_async(*, args: tuple[str, str], task_id: str) -> None:
        calls.append((args, task_id))

    _patch_archive_download_task(monkeypatch, apply_async=apply_async)

    with pytest.raises(ValueError, match="celery_task_id is required before dispatch"):
        dispatch_workflow_run_archive_download_task(_task(celery_task_id=None))

    assert calls == []


def test_dispatch_workflow_run_archive_download_task_propagates_enqueue_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = RuntimeError("broker unavailable")

    def apply_async(*, args: tuple[str, str], task_id: str) -> None:
        del args, task_id
        raise failure

    _patch_archive_download_task(monkeypatch, apply_async=apply_async)

    with pytest.raises(RuntimeError) as raised:
        dispatch_workflow_run_archive_download_task(_task())

    assert raised.value is failure


def test_sign_workflow_run_archive_download_url_resolves_export_storage_lazily() -> None:
    """Resolve injected export storage once on demand and forward the ZIP signing options."""
    signed_url = "https://download.example/archive.zip"
    signing_calls: list[tuple[str, ArchiveDownloadSigningOptions]] = []
    resolution_calls: list[None] = []

    class SigningStorage:
        def generate_presigned_url(self, key: str, *, expires_in: int, filename: str, content_type: str) -> str:
            signing_calls.append(
                (
                    key,
                    ArchiveDownloadSigningOptions(expires_in=expires_in, filename=filename, content_type=content_type),
                )
            )
            return signed_url

    def resolve_storage() -> SigningStorage:
        resolution_calls.append(None)
        return SigningStorage()

    assert resolution_calls == []

    result = sign_workflow_run_archive_download_url(
        "downloads/archive.zip",
        expires_in=900,
        filename="workflow-run-logs-2025-03.zip",
        resolve_storage=resolve_storage,
    )

    assert result == signed_url
    assert resolution_calls == [None]
    assert signing_calls == [
        (
            "downloads/archive.zip",
            ArchiveDownloadSigningOptions(
                expires_in=900,
                filename="workflow-run-logs-2025-03.zip",
                content_type="application/zip",
            ),
        )
    ]
