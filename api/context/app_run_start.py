"""Process-local run-start observer copied into admitted execution trees.

Invariants:
- Start collection is opt-in per admitted production execution tree via
  ``ContextVar``; untrusted request parameters never enable or inject a recorder.
- All emitted ``RunStart`` timestamps are normalized to naive UTC.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

from domain.app.run_recency import ResourceKey, ResourceKind, RunStart
from libs.datetime_utils import ensure_naive_utc, naive_utc_now

type RunStartRecorder = Callable[[RunStart], None]
_run_start_recorder: ContextVar[RunStartRecorder | None] = ContextVar("run_start_recorder", default=None)


@contextmanager
def bind_run_start_recorder(recorder: RunStartRecorder | None) -> Generator[None]:
    """Bind ``recorder`` for the current execution tree and restore prior state on exit.

    Precondition: ``recorder`` is a trusted server-side sink or ``None``.
    Postcondition: The previous ``ContextVar`` binding is restored on normal exit
    and on exception.
    """
    token = _run_start_recorder.set(recorder)
    try:
        yield
    finally:
        _run_start_recorder.reset(token)


def collecting_run_starts() -> bool:
    """Return True when the current execution tree is collecting production starts."""
    return _run_start_recorder.get() is not None


def app_run_started(tenant_id: str, app_id: str, started_at: datetime | None = None) -> None:
    """Emit one App run start if the current execution tree is collecting starts.

    Precondition: Called at an actual execution start boundary, never on admission,
    queueing, stream subscription, or event replay.
    Postcondition: Invokes the bound recorder with a naive UTC ``RunStart`` when
    active; otherwise performs no action.
    """
    if recorder := _run_start_recorder.get():
        recorder(
            RunStart(
                tenant_id,
                ResourceKey(ResourceKind.APP, app_id),
                ensure_naive_utc(started_at) if started_at else naive_utc_now(),
            )
        )


def app_start_observer(tenant_id: str, app_id: str) -> Callable[[datetime | None], None] | None:
    """Capture the active recorder for an App before crossing into an engine thread.

    Precondition: Called inside an execution context where ``_run_start_recorder``
    has been propagated (for example, inside ``ExecutionContextLayer``).
    Postcondition: Returns a thread-independent callback bound to the captured
    recorder, or ``None`` when collection is inactive.
    """
    recorder = _run_start_recorder.get()
    if recorder is None:
        return None
    key = ResourceKey(ResourceKind.APP, app_id)
    return lambda started_at=None: recorder(
        RunStart(tenant_id, key, ensure_naive_utc(started_at) if started_at else naive_utc_now())
    )


def roster_start_observer(tenant_id: str, agent_id: str) -> Callable[[datetime], None] | None:
    """Capture the active recorder for one validated native Roster Agent.

    Precondition: Caller has already verified that ``agent_id`` belongs to
    ``tenant_id`` and is a non-archived native ``ROSTER`` Agent.
    Postcondition: Returns a callback that records the backend ``run_started``
    event's original timestamp as naive UTC, or ``None`` when collection is inactive.
    """
    recorder = _run_start_recorder.get()
    if recorder is None:
        return None
    key = ResourceKey(ResourceKind.ROSTER_AGENT, agent_id)
    return lambda started_at: recorder(RunStart(tenant_id, key, ensure_naive_utc(started_at)))
