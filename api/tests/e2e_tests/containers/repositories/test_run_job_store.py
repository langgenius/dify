"""Run the run job store's single-key writes against the container's real Redis."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from threading import Barrier
from uuid import uuid4

import pytest
from flask import Flask
from redis import Redis

from configs import dify_config
from extensions.ext_redis import RedisClientWrapper
from models.enums import CreatorUserRole
from models.model import AppMode
from repositories.run_job_store import RedisRunJobStore
from services.run_job import JobEnding, JobFailure, JobKey, JobOwner, JobRecord, JobStatus

RACERS = 8
SAMPLE_OP = "run.sample"
RACER_OP_PREFIX = "run.racer"
STARTED_AT = datetime(2026, 11, 29, 12, 0, 0)
PAUSED_LIFE_SECONDS = 7 * 24 * 60 * 60


@pytest.fixture(params=[False, True], ids=["bytes", "decoded"])
def redis(request: pytest.FixtureRequest, flask_app_with_containers: Flask) -> Iterator[RedisClientWrapper]:
    assert "redis" in flask_app_with_containers.extensions
    with Redis(
        host=dify_config.REDIS_HOST,
        port=dify_config.REDIS_PORT,
        db=dify_config.REDIS_DB,
        username=dify_config.REDIS_USERNAME or None,
        password=dify_config.REDIS_PASSWORD or None,
        decode_responses=request.param,
    ) as client:
        wrapper = RedisClientWrapper()
        wrapper.initialize(client)
        yield wrapper


@pytest.fixture
def store(redis: RedisClientWrapper) -> RedisRunJobStore:
    return RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)


def _record() -> JobRecord:
    owner = JobOwner(tenant_id=str(uuid4()), app_id=str(uuid4()), caller_role=CreatorUserRole.ACCOUNT, caller_id="u1")
    return JobRecord(
        id=str(uuid4()), owner=owner, mode=AppMode.WORKFLOW, op=SAMPLE_OP, started_at=STARTED_AT, run_id=str(uuid4())
    )


def test_settle_writes_the_first_ending_only(store: RedisRunJobStore) -> None:
    job = _record()
    store.create(job)

    first = store.settle(job.key, JobEnding(status=JobStatus.FAILED, failure=JobFailure.RUN_NOT_CONFIRMED))
    second = store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED, error="late"))

    assert (first, second) == (True, False)
    assert store.get(job.key) == replace(
        job, ending=JobEnding(status=JobStatus.FAILED, failure=JobFailure.RUN_NOT_CONFIRMED)
    )


def test_settle_of_a_missing_job_writes_nothing(store: RedisRunJobStore) -> None:
    job = _record()

    assert store.settle(job.key, JobEnding(status=JobStatus.STOPPED)) is False
    assert store.get(job.key) is None


def test_concurrent_creates_of_one_job_let_exactly_one_win(store: RedisRunJobStore) -> None:
    job = _record()
    barrier = Barrier(RACERS)
    racers = [replace(job, op=f"{RACER_OP_PREFIX}{index}") for index in range(RACERS)]

    def create(record: JobRecord) -> bool:
        barrier.wait()
        return store.create(record)

    with ThreadPoolExecutor(max_workers=RACERS) as pool:
        won = list(pool.map(create, racers))

    assert won.count(True) == 1
    assert store.get(job.key) == racers[won.index(True)]


def test_concurrent_settles_let_exactly_one_win(store: RedisRunJobStore) -> None:
    job = _record()
    store.create(job)
    barrier = Barrier(RACERS)
    endings = [JobEnding(status=JobStatus.FAILED, error=f"racer {index}") for index in range(RACERS)]

    def settle(ending: JobEnding) -> bool:
        barrier.wait()
        return store.settle(job.key, ending)

    with ThreadPoolExecutor(max_workers=RACERS) as pool:
        won = list(pool.map(settle, endings))

    stored = store.get(job.key)
    assert won.count(True) == 1
    assert stored is not None
    assert stored.error == endings[won.index(True)].error


def test_keep_for_extends_a_job_on_real_redis_and_never_shortens_it(
    store: RedisRunJobStore, redis: RedisClientWrapper
) -> None:
    job = _record()
    store.create(job)

    store.keep_for(job.key, PAUSED_LIFE_SECONDS)
    store.keep_for(job.key, dify_config.RUN_JOB_TTL_SECONDS)
    store.keep_for(JobKey(tenant_id=job.owner.tenant_id, job_id=str(uuid4())), PAUSED_LIFE_SECONDS)

    assert store.get(job.key) == job
    assert PAUSED_LIFE_SECONDS - 5 <= int(redis.ttl(f"run_job:{job.owner.tenant_id}:{job.id}")) <= PAUSED_LIFE_SECONDS
