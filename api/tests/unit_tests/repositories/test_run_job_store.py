from dataclasses import replace
from datetime import datetime

import pytest

from configs import dify_config
from models.enums import CreatorUserRole
from models.model import AppMode
from repositories.run_job_store import RedisRunJobStore
from services.run_job import (
    JobEnding,
    JobIds,
    JobKey,
    JobOwner,
    JobRecord,
    JobStatus,
)
from tests.unit_tests.services.run_job.fakes import InMemoryRedis

SAMPLE_OP = "run.sample"
OTHER_OP = "run.other"
STARTED_AT = datetime(2026, 11, 29, 12, 0, 0, 123456)
PAUSED_LIFE_SECONDS = 7 * 24 * 60 * 60
TENANT_ID = "t1"
OTHER_TENANT_ID = "t2"
GONE = JobKey(tenant_id=TENANT_ID, job_id="gone")


@pytest.fixture
def redis() -> InMemoryRedis:
    return InMemoryRedis()


@pytest.fixture
def store(redis: InMemoryRedis) -> RedisRunJobStore:
    return RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)


def _record(job_id: str = "job-1", *, caller_id: str = "acct-1", tenant_id: str = TENANT_ID) -> JobRecord:
    return JobRecord(
        id=job_id,
        owner=JobOwner(tenant_id=tenant_id, app_id="app-1", caller_role=CreatorUserRole.ACCOUNT, caller_id=caller_id),
        mode=AppMode.WORKFLOW,
        op=SAMPLE_OP,
        started_at=STARTED_AT,
        run_id="r1",
    )


def test_settle_writes_the_first_final_status_only(store: RedisRunJobStore, redis: InMemoryRedis) -> None:
    job = _record()
    store.create(job)
    redis.ttls.clear()

    first = store.settle(job.key, JobEnding(status=JobStatus.FAILED, error="boom"))
    second = store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED))

    assert (first, second) == (True, False)
    assert store.get(job.key) == replace(job, ending=JobEnding(status=JobStatus.FAILED, error="boom"))
    name = f"run_job:{TENANT_ID}:{job.id}"
    assert redis.hashes[name]["ending"] == '{"status": "failed", "failure": null, "error": "boom"}'
    assert redis.ttls[name] == dify_config.RUN_JOB_TTL_SECONDS


def test_writes_to_an_expired_job_do_not_recreate_it(store: RedisRunJobStore) -> None:
    store.record_ids(GONE, JobIds(run_id="r1"))
    store.request_stop(GONE)

    assert store.settle(GONE, JobEnding(status=JobStatus.FAILED)) is False
    assert store.get(GONE) is None


def test_create_of_an_existing_job_writes_nothing(store: RedisRunJobStore) -> None:
    job = _record()
    store.create(job)
    store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED))

    again = store.create(replace(job, op=OTHER_OP))

    assert again is False
    assert store.get(job.key) == replace(job, ending=JobEnding(status=JobStatus.SUCCEEDED))


def test_partial_hash_reads_as_missing(store: RedisRunJobStore, redis: InMemoryRedis) -> None:
    redis.hset(f"run_job:{TENANT_ID}:late", mapping={"run_id": '"r1"'})

    assert store.get(JobKey(tenant_id=TENANT_ID, job_id="late")) is None


def test_a_hash_with_fields_from_a_newer_version_still_decodes(store: RedisRunJobStore, redis: InMemoryRedis) -> None:
    job = _record()
    store.create(job)
    redis.hset(f"run_job:{TENANT_ID}:{job.id}", mapping={"added_later": '{"x": 1}'})

    assert store.get(job.key) == job


def test_every_write_renews_the_job_for_the_lifetime_the_store_was_given(redis: InMemoryRedis) -> None:
    lifetime = dify_config.RUN_JOB_TTL_SECONDS + 1
    store = RedisRunJobStore(redis_client=redis, job_ttl_seconds=lifetime)
    job = _record()
    key = f"run_job:{TENANT_ID}:{job.id}"

    store.create(job)
    created_ttl = redis.ttls[key]
    store.record_ids(job.key, JobIds(task_id="t1"))
    ids_ttl = redis.ttls[key]
    store.request_stop(job.key)
    stop_ttl = redis.ttls[key]
    store.settle(job.key, JobEnding(status=JobStatus.STOPPED))

    assert (created_ttl, ids_ttl, stop_ttl, redis.ttls[key]) == (lifetime, lifetime, lifetime, lifetime)


def test_keep_for_extends_a_job_that_would_expire_sooner_with_one_expire(
    store: RedisRunJobStore, redis: InMemoryRedis
) -> None:
    job = _record()
    store.create(job)
    redis.expires.clear()

    store.keep_for(job.key, PAUSED_LIFE_SECONDS)
    store.keep_for(job.key, PAUSED_LIFE_SECONDS)

    assert redis.expires == [(f"run_job:{TENANT_ID}:{job.id}", PAUSED_LIFE_SECONDS)]


def test_keep_for_never_shortens_a_job_or_writes_a_missing_one(store: RedisRunJobStore, redis: InMemoryRedis) -> None:
    job = _record()
    store.create(job)
    redis.expires.clear()

    store.keep_for(job.key, dify_config.RUN_JOB_TTL_SECONDS - 1)
    store.keep_for(GONE, PAUSED_LIFE_SECONDS)

    assert redis.expires == []
    assert store.get(GONE) is None


def test_a_job_of_one_tenant_is_not_found_with_another_tenant_and_the_same_id(store: RedisRunJobStore) -> None:
    job = _record()
    store.create(job)

    assert store.get(JobKey(tenant_id=OTHER_TENANT_ID, job_id=job.id)) is None
    assert store.get(job.key) == job
