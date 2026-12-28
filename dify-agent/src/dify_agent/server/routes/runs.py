"""FastAPI routes for asynchronous agent runs.

Controllers translate shutdown and admission-conflict errors into HTTP status
codes. Runtime request failures are intentionally not pre-mapped here: once a request passes DTO
validation it is accepted for background execution, and bad compositions or
snapshots fail later through normal run events/status. Unexpected scheduler or
storage failures are intentionally left for FastAPI's server-error handling so
infrastructure problems are not reported as client input errors. Blank keys fail
DTO validation with HTTP 422. Keyed replays return HTTP 202 with the original id
and current status; mismatched normalized payloads return HTTP 409. Created runs
are scheduled in the current process and observed through status polling or SSE
replay backed by Redis event streams.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from fastapi.responses import StreamingResponse

from dify_agent.protocol.schemas import (
    CancelRunRequest,
    CancelRunResponse,
    CreateRunRequest,
    CreateRunResponse,
    RunEventsResponse,
    RunStatusResponse,
)
from dify_agent.runtime.run_scheduler import (
    RunCancellationConflictError,
    RunScheduler,
    SchedulerOverloadedError,
    SchedulerStoppingError,
)
from dify_agent.server.sse import sse_event_stream
from dify_agent.storage.redis_run_store import IdempotencyConflictError, RedisRunStore, RunNotFoundError


def create_runs_router(
    get_store: Callable[[], RedisRunStore],
    get_scheduler: Callable[[], RunScheduler],
) -> APIRouter:
    router = APIRouter(prefix="/runs", tags=["runs"])

    async def store_dep() -> RedisRunStore:
        return get_store()

    async def scheduler_dep() -> RunScheduler:
        return get_scheduler()

    @router.post("", response_model=CreateRunResponse, status_code=202)
    async def create_run(
        request: CreateRunRequest,
        scheduler: Annotated[RunScheduler, Depends(scheduler_dep)],
    ) -> CreateRunResponse:
        """Return HTTP 202 for a new run or exact replay; conflicting keyed requests get 409."""
        try:
            record = await scheduler.create_run(request)
        except SchedulerStoppingError as exc:
            raise HTTPException(status_code=503, detail="run scheduler is shutting down") from exc
        except SchedulerOverloadedError as exc:
            raise HTTPException(
                status_code=429,
                detail="active run limit reached",
                headers={"Retry-After": "1"},
            ) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return CreateRunResponse(run_id=record.run_id, status=record.status)

    @router.get("/admissions/{key_digest}", response_model=CreateRunResponse)
    async def get_run_admission(
        key_digest: Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")],
        store: Annotated[RedisRunStore, Depends(store_dep)],
    ) -> CreateRunResponse:
        """Resolve an existing admission after a lost response without starting another run."""
        try:
            record = await store.get_admitted_run(key_digest)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail="run admission not found") from exc
        return CreateRunResponse(run_id=record.run_id, status=record.status)

    @router.get("/{run_id}", response_model=RunStatusResponse)
    async def get_run_status(run_id: str, store: Annotated[RedisRunStore, Depends(store_dep)]) -> RunStatusResponse:
        try:
            record = await store.get_run(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc
        return RunStatusResponse(
            run_id=record.run_id,
            status=record.status,
            created_at=record.created_at,
            updated_at=record.updated_at,
            error=record.error,
            error_type=record.error_type,
        )

    @router.post("/{run_id}/cancel", response_model=CancelRunResponse)
    async def cancel_run(
        run_id: str,
        request: CancelRunRequest,
        scheduler: Annotated[RunScheduler, Depends(scheduler_dep)],
    ) -> CancelRunResponse:
        """Persist cancellation; the owner process observes it and stops its runner."""
        try:
            return await scheduler.cancel_run(run_id, request)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc
        except RunCancellationConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/{run_id}/events", response_model=RunEventsResponse)
    async def get_run_events(
        run_id: str,
        store: Annotated[RedisRunStore, Depends(store_dep)],
        after: str = Query(default="0-0"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> RunEventsResponse:
        try:
            return await store.get_events(run_id, after=after, limit=limit)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc

    @router.get("/{run_id}/events/sse")
    async def stream_run_events(
        run_id: str,
        store: Annotated[RedisRunStore, Depends(store_dep)],
        last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
        after: str | None = Query(default=None),
    ) -> StreamingResponse:
        cursor = after or last_event_id or "0-0"
        try:
            _ = await store.get_run(run_id)
            events = store.iter_events(run_id, after=cursor)
            return StreamingResponse(sse_event_stream(events), media_type="text/event-stream")
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail="run not found") from exc

    return router


__all__ = ["create_runs_router"]
