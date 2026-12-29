"""Single-instance CE readiness checks. No pool provisioning or background polling."""

import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from threading import Lock
from typing import Protocol

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing

from configs import dify_config
from core.app.router.local import LocalRouter
from core.app.router.protocol import Router
from core.app.runner.runtime import runner_application
from core.app.scheduler.protocol import Scheduler, StaleRunnerEpochError


class HealthProbe(Protocol):
    def health_check(self) -> pb.HealthCheckResponse: ...


class WarmupProbe(HealthProbe, Protocol):
    def warmup(self, request: pb.WarmupRequest) -> pb.WarmupResponse: ...


def require_serving_epoch(runner: HealthProbe) -> int:
    """Probe the selected instance once and return its stop fence, failing closed on unavailable or absent epochs."""
    health = runner.health_check()
    if not health.serving or not health.runner_epoch:
        raise RuntimeError("Runner unavailable")
    return health.runner_epoch


_DEFAULT_HEALTH_CACHE_TTL_SECONDS = 2.0
_health_cache_lock = Lock()
_health_cache: dict[tuple[str, str], tuple[float, routing.RunnerEndpoint]] = {}


class LocalScheduler(Scheduler):
    """CE single-instance scheduler built on top of the configured router and health probe."""

    def __init__(
        self,
        *,
        router: Router | None = None,
        key: str | Callable[[], str] | None = None,
        probe_factory: Callable[[str, str], AbstractContextManager[WarmupProbe]] = runner_application,
        health_ttl_seconds: float | None = None,
    ) -> None:
        self._router = router if router is not None else LocalRouter()
        self._key = key if key is not None else (lambda: dify_config.INNER_API_KEY or "")
        self._probe_factory = probe_factory
        # Cache HealthCheck briefly only for the real pooled runner_application; injected test probes stay live.
        self._health_ttl_seconds = (
            health_ttl_seconds
            if health_ttl_seconds is not None
            else (_DEFAULT_HEALTH_CACHE_TTL_SECONDS if probe_factory is runner_application else 0.0)
        )

    def _shared_key(self) -> str:
        return self._key() if callable(self._key) else self._key

    def ensure_ready(self, request: routing.EnsureReadyRequest) -> routing.RunnerEndpoint:
        """Resolve the configured CE endpoint and confirm it is serving before dispatching a run."""
        target = self._router.resolve_endpoint(
            routing.ResolveEndpointRequest(scope=request.scope, execution_mode=request.execution_mode)
        )
        if not target.endpoint:
            raise ValueError("Missing APP_RUNNER_ENDPOINT")
        if self._health_ttl_seconds > 0 and not target.runner_id and not target.runner_epoch:
            cache_key = (target.endpoint, self._shared_key())
            now = time.monotonic()
            with _health_cache_lock:
                entry = _health_cache.get(cache_key)
            if entry is not None and now < entry[0]:
                cached = routing.RunnerEndpoint()
                cached.CopyFrom(entry[1])
                cached.pool = target.pool
                return cached
        checked = self.check_runner(
            routing.CheckRunnerRequest(
                endpoint=target.endpoint,
                runner_id=target.runner_id,
                expected_runner_epoch=target.runner_epoch,
            )
        )
        if self._health_ttl_seconds > 0 and not target.runner_id and not target.runner_epoch:
            cache_key = (target.endpoint, self._shared_key())
            snapshot = routing.RunnerEndpoint()
            snapshot.CopyFrom(checked)
            with _health_cache_lock:
                _health_cache[cache_key] = (time.monotonic() + self._health_ttl_seconds, snapshot)
        checked.pool = target.pool
        return checked

    def check_runner(self, request: routing.CheckRunnerRequest) -> routing.RunnerEndpoint:
        """Probe one runner once and reject unavailable instances or stale runner epochs."""
        if not request.endpoint:
            raise ValueError("Missing runner endpoint")
        with self._probe_factory(request.endpoint, self._shared_key()) as probe:
            health = probe.health_check()
        if not health.serving or not health.runner_epoch:
            raise RuntimeError("Runner unavailable")
        if request.runner_id and health.runner_id != request.runner_id:
            raise StaleRunnerEpochError("Runner identity mismatch")
        if request.expected_runner_epoch and health.runner_epoch != request.expected_runner_epoch:
            raise StaleRunnerEpochError("Runner epoch mismatch")
        return routing.RunnerEndpoint(
            runner_id=health.runner_id,
            endpoint=request.endpoint,
            runner_epoch=health.runner_epoch,
            serving=True,
        )

    def warmup_revision(self, request: routing.WarmupRevisionRequest) -> routing.WarmupRevisionResponse:
        """Pre-warm a published revision on the configured CE runner."""
        scope = request.scope
        target = self._router.resolve_endpoint(routing.ResolveEndpointRequest(scope=scope))
        if not target.endpoint:
            raise ValueError("Missing APP_RUNNER_ENDPOINT")
        with self._probe_factory(target.endpoint, self._shared_key()) as probe:
            health = probe.health_check()
            if not health.serving or not health.runner_epoch:
                raise RuntimeError("Runner unavailable")
            warmed = probe.warmup(
                pb.WarmupRequest(
                    tenant_id=scope.tenant_id,
                    environment_id=scope.environment_id or "default",
                    app_id=scope.app_id,
                    revision_id=scope.revision_id,
                    generation=scope.generation,
                )
            )
        return routing.WarmupRevisionResponse(
            ready=warmed.ready,
            target=routing.RunnerEndpoint(
                runner_id=health.runner_id,
                endpoint=target.endpoint,
                runner_epoch=health.runner_epoch,
                serving=True,
                pool=target.pool,
            ),
        )
