"""Recording app tracing service for controller unit tests."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import override

from machinery.context import RequestContext
from services.app_tracing_config_service import AppTracingConfigRecord, AppTracingConfigService


@dataclass(frozen=True, slots=True)
class TracingConfigCall:
    method: str
    context: RequestContext
    app_id: str
    tracing_provider: str
    tracing_config: Mapping[str, object] | None = None
    activate: bool | None = None


class RecordingAppTracingConfigService(AppTracingConfigService):
    """Record controller calls without a real repository or provider."""

    def __init__(self) -> None:
        """Start with no calls, configured response, or injected errors."""
        self.calls: list[TracingConfigCall] = []
        self.record: AppTracingConfigRecord | None = None
        self.errors: dict[str, Exception] = {}

    def _record(self, call: TracingConfigCall) -> None:
        """Record the call even if its method is configured to fail."""
        self.calls.append(call)
        if error := self.errors.get(call.method):
            raise error

    @override
    def get(self, context: RequestContext, app_id: str, tracing_provider: str) -> AppTracingConfigRecord | None:
        """Return the configured record or None without I/O."""
        self._record(TracingConfigCall("get", context, app_id, tracing_provider))
        return self.record

    @override
    def create(
        self,
        context: RequestContext,
        app_id: str,
        tracing_provider: str,
        tracing_config: Mapping[str, object],
        *,
        activate: bool = False,
    ) -> None:
        """Record the create request without persisting it."""
        self._record(TracingConfigCall("post", context, app_id, tracing_provider, tracing_config, activate))

    @override
    def update(
        self,
        context: RequestContext,
        app_id: str,
        tracing_provider: str,
        tracing_config: Mapping[str, object],
        *,
        activate: bool = False,
    ) -> None:
        """Record the update request without persisting it."""
        self._record(TracingConfigCall("patch", context, app_id, tracing_provider, tracing_config, activate))

    @override
    def delete(self, context: RequestContext, app_id: str, tracing_provider: str) -> None:
        """Record the delete request without persisting it."""
        self._record(TracingConfigCall("delete", context, app_id, tracing_provider))
