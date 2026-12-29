"""Scheduler protocol for runner readiness, epoch verification and warmup."""

from typing import Protocol

from dify_app_proto.routing.v1 import routing_pb2 as routing


class StaleRunnerEpochError(RuntimeError):
    """The target runner restarted or its identity/epoch no longer matches the persisted attempt."""


class Scheduler(Protocol):
    """Select or probe a serving runner instance without deciding rollout policy."""

    def ensure_ready(self, request: routing.EnsureReadyRequest) -> routing.RunnerEndpoint: ...
    def check_runner(self, request: routing.CheckRunnerRequest) -> routing.RunnerEndpoint: ...
    def warmup_revision(self, request: routing.WarmupRevisionRequest) -> routing.WarmupRevisionResponse: ...
