"""Record log export I/O with scripted Redis replies and intercepted storage and Celery calls."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from extensions.ext_redis import RedisClientWrapper
from extensions.ext_storage import storage
from libs.datetime_utils import utc_now
from services.retention import log_export_task_cache
from services.retention.log_export_email import _CHANGE_EMAIL_STATE
from tasks import log_export_tasks
from tasks.log_export_tasks import prepare_log_export_task


@dataclass
class LogExportRedisIo:
    client: RedisClientWrapper
    cache: dict[str, str]
    get: MagicMock
    reject_submission: bool = False
    claim_error: Exception | None = None
    renew_calls: int = 0
    renew_error: Exception | None = None
    finish_error: Exception | None = None
    queued_tenants: dict[str, int] = field(default_factory=dict)
    clock_ms: int = 1_700_000_000_000


@pytest.fixture
def log_export_redis(monkeypatch: pytest.MonkeyPatch) -> Iterator[LogExportRedisIo]:
    """Supply script replies for HTTP and worker tests independently of Redis availability."""
    client = RedisClientWrapper()
    cache: dict[str, str] = {}
    ttls: dict[str, int] = {}
    queues: dict[str, list[str]] = {}
    active: dict[str, set[str]] = {}
    scan_snapshot: list[tuple[str, int]] = []

    def record_queue_tenant(*, keys: list[str], args: list[Any]) -> int:
        assert keys == [log_export_task_cache._LOG_EXPORT_QUEUED_TENANTS_KEY]
        tenant_id = str(args[0])
        score = io.clock_ms
        current = io.queued_tenants.get(tenant_id)
        if current is not None and current >= score:
            score = current + 1
        io.queued_tenants[tenant_id] = score
        return score

    def scan_queue_tenants(*, keys: list[str], args: list[Any]) -> list[Any]:
        nonlocal scan_snapshot
        assert keys == [log_export_task_cache._LOG_EXPORT_QUEUED_TENANTS_KEY]
        cursor = int(args[0])
        count = max(1, int(args[1]))
        if cursor == 0:
            scan_snapshot = list(io.queued_tenants.items())
        chunk = scan_snapshot[cursor : cursor + count]
        next_cursor = cursor + len(chunk)
        cursor_token = b"0" if next_cursor >= len(scan_snapshot) else str(next_cursor).encode()
        entries: list[bytes] = []
        for tenant_id, score in chunk:
            entries.extend((tenant_id.encode(), str(score).encode()))
        return [io.clock_ms, cursor_token, entries]

    def prune_queue_tenant(*, keys: list[str], args: list[Any]) -> int:
        assert keys == [log_export_task_cache._LOG_EXPORT_QUEUED_TENANTS_KEY]
        tenant_id = str(args[0])
        expected_score = int(args[1])
        current = io.queued_tenants.get(tenant_id)
        if current is not None and current <= expected_score:
            del io.queued_tenants[tenant_id]
            return 1
        return 0

    def setex(key: str, ttl: int, payload: str) -> None:
        cache[key] = payload
        ttls[key] = ttl

    def delete(key: str) -> int:
        ttls.pop(key, None)
        return int(cache.pop(key, None) is not None)

    def save(*, keys: list[str], args: list[Any]) -> int:
        key, latest, requests, queue, _index, original = keys
        member, raw, task_id, entry, retry_of, _reference = args
        jobs = queues.setdefault(queue, [])
        members = active.setdefault(requests, set())
        if key in cache:
            return 1 if jobs and jobs[0] == entry else 2
        if io.reject_submission or member in members:
            return 0
        if retry_of:
            previous = json.loads(cache[original]) if original in cache else None
            if (
                previous is None
                or previous["status"] != "failed"
                or previous["requested_by"] != json.loads(raw)["requested_by"]
            ):
                return -1
        setex(key, -1, raw)
        setex(latest, -1, task_id)
        members.add(member)
        jobs.append(entry)
        return 1 if len(jobs) == 1 else 2

    def read_head(*, keys: list[str]) -> str | None:
        queue = queues.get(keys[0])
        return queue[0] if queue else None

    def reserve_dispatch(*, keys: list[str], args: list[Any]) -> int:
        queue, task, lease, dispatch, requests, _index = keys
        entry, member, lease_seconds, token, _reference = args
        if read_head(keys=[queue]) != entry:
            return 0
        if task not in cache:
            queues[queue].pop(0)
            active[requests].discard(member)
            return -1
        if lease in cache:
            return 0
        if dispatch in cache:
            return int(cache[dispatch] == token)
        setex(dispatch, lease_seconds, token)
        return 1

    def claim(*, keys: tuple[str, ...], args: list[Any]) -> int:
        if (error := io.claim_error) is not None:
            raise error
        task, lease, _, queue, _, _, _index = keys
        current = json.loads(cache[task])
        if current["status"] not in ("pending", "processing"):
            return 0
        if args[8] == "queued" and read_head(keys=[queue]) != args[7]:
            return 0
        if current["status"] == "processing":
            return -1
        cache[task] = args[2]
        setex(lease, args[4], args[6])
        return 1

    def finish(*, keys: tuple[str, ...], args: list[Any]) -> int:
        if (error := io.finish_error) is not None:
            raise error
        task, lease, requests, latest, email, queue, _index = keys
        status, attempt, raw, member, token, expires, entry, next_status, _completed, _reference = args
        current = json.loads(cache[task])
        if current["status"] == next_status == "canceled":
            return 2
        if current["status"] != status or current.get("attempt", 0) != attempt:
            return 0
        if status == "processing" and cache.get(lease) != token:
            return 0
        ttl = max(1, (expires - int(utc_now().timestamp() * 1000)) // 1000)
        setex(task, ttl, raw)
        if cache.get(latest) == current["task_id"]:
            ttls[latest] = ttl
        if next_status != "ready":
            delete(email)
        delete(lease)
        active.get(requests, set()).discard(member)
        if entry in queues.get(queue, []):
            queues[queue].remove(entry)
        return 1

    def renew(*, keys: list[str], args: list[Any]) -> int:
        io.renew_calls += 1
        if (error := io.renew_error) is not None:
            raise error
        if len(args) == 3:
            cache[keys[0]] = args[2]
        return 1

    def unconfigured_script(**_arguments: object) -> int:
        """Permit registration when composing services, then fail if an unrelated script runs."""
        raise AssertionError("Unexpected Redis script execution in a log export test")

    def read_email_preference(*, keys: list[str], args: list[str]) -> list[str]:
        """Model exports that leave the optional email preference off."""
        assert args[0] in {"get", "queue"}
        return ["off"] if keys[0] in cache else []

    scripts = {
        _CHANGE_EMAIL_STATE: read_email_preference,
        log_export_task_cache._RECORD_LOG_EXPORT_QUEUE_TENANT: record_queue_tenant,
        log_export_task_cache._SCAN_LOG_EXPORT_QUEUE_TENANTS: scan_queue_tenants,
        log_export_task_cache._PRUNE_LOG_EXPORT_QUEUE_TENANT: prune_queue_tenant,
        log_export_task_cache._SAVE_LOG_EXPORT_TASK: save,
        log_export_task_cache._READ_LOG_EXPORT_HEAD: read_head,
        log_export_task_cache._RESERVE_LOG_EXPORT_DISPATCH: reserve_dispatch,
        log_export_task_cache._CLAIM_LOG_EXPORT_TASK: claim,
        log_export_task_cache._RENEW_LOG_EXPORT_TASK: renew,
        log_export_task_cache._FINISH_LOG_EXPORT_TASK: finish,
    }
    monkeypatch.setattr(log_export_tasks, "redis_client", client)
    with (
        patch.object(client, "get", wraps=cache.get) as get,
        patch.object(client, "setex", side_effect=setex),
        patch.object(client, "ttl", side_effect=ttls.get),
        patch.object(client, "delete", side_effect=delete),
        patch.object(client, "register_script", side_effect=lambda script: scripts.get(script, unconfigured_script)),
    ):
        io = LogExportRedisIo(client, cache, get)
        yield io


@dataclass(frozen=True)
class LogExportStorageIo:
    load: MagicMock
    save_from_path: MagicMock
    generate_presigned_url: MagicMock
    exists_for_read: MagicMock


@dataclass
class LogExportArchiveStorageIo:
    files: dict[str, str] = field(default_factory=dict)
    uploads: list[str] = field(default_factory=list)
    exists_checks: list[str] = field(default_factory=list)
    missing_keys: set[str] = field(default_factory=set)
    exists_error: Exception | None = None
    signing_requests: list[tuple[str, int, str | None, str | None]] = field(default_factory=list)
    signing_error: Exception | None = None

    def upload_file(self, key: str, filename: str) -> None:
        self.uploads.append(key)
        self.files[key] = Path(filename).read_text(encoding="utf-8-sig")

    def object_exists(self, key: str) -> bool:
        self.exists_checks.append(key)
        if self.exists_error is not None:
            raise self.exists_error
        if key in self.missing_keys:
            return False
        return key in self.files if self.uploads else True

    def generate_presigned_url(
        self, key: str, *, expires_in: int, filename: str | None = None, content_type: str | None = None
    ) -> str:
        self.signing_requests.append((key, expires_in, filename, content_type))
        if self.signing_error is not None:
            raise self.signing_error
        return f"https://storage.example.test/archive-exports/{key}?signature=signed"


@pytest.fixture
def log_export_storage() -> Iterator[LogExportStorageIo]:
    """Intercept object I/O while the production adapter writes and opens the CSV."""
    with (
        patch.object(storage, "load") as load,
        patch.object(storage, "save_from_path") as save_from_path,
        patch.object(storage, "generate_presigned_url") as sign,
        patch.object(storage, "exists_for_read", return_value=True) as exists_for_read,
    ):
        yield LogExportStorageIo(load, save_from_path, sign, exists_for_read)


@pytest.fixture
def log_export_publish() -> Iterator[MagicMock]:
    """Record publishes while keeping the real Celery task available for inline execution."""
    with patch.object(prepare_log_export_task, "apply_async") as publish:
        yield publish
