"""Single-instance CE readiness checks. No pool provisioning or background polling."""

from typing import Protocol

from dify_app_proto.application.v1 import application_pb2 as pb


class HealthProbe(Protocol):
    def health_check(self) -> pb.HealthCheckResponse: ...


def require_serving_epoch(runner: HealthProbe) -> int:
    """Probe the selected instance once and return its stop fence, failing closed on unavailable or absent epochs."""
    health = runner.health_check()
    if not health.serving or not health.runner_epoch:
        raise RuntimeError("Runner unavailable")
    return health.runner_epoch
