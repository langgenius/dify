import logging
from collections.abc import Callable
from typing import override

from opentelemetry.trace import NoOpTracer, SpanKind, Status, StatusCode, Tracer
from opentelemetry.util.types import AttributeValue

from core.logging.context import get_logging_context, workflow_logging_context
from extensions.otel.decorators.handler import SpanHandler
from extensions.otel.instrumentation import set_correlation_span_attributes, should_start_span
from extensions.otel.semconv import DifySpanAttributes

logger = logging.getLogger(__name__)


class WorkflowAppRunnerHandler(SpanHandler):
    """Trace the workflow driver's full execution, including graph preparation."""

    wrap_when_disabled = True

    @override
    def wrapper[**P, R](
        self,
        tracer: Tracer,
        wrapped: Callable[P, R],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        """Scope the runner's actual execution ID to this call, including failure and nested execution."""
        arguments = self._extract_arguments(wrapped, *args, **kwargs)
        runner = arguments.get("runner") if arguments else None
        if runner is None or not hasattr(runner, "application_generate_entity"):
            return wrapped(*args, **kwargs)

        try:
            entity = runner.application_generate_entity
            app_config = entity.app_config
            context = get_logging_context().for_tenant(app_config.tenant_id or "")
            run_id = (
                entity.workflow_execution_id if hasattr(entity, "workflow_execution_id") else entity.workflow_run_id
            )
            if (
                not run_id
                and context.app_id == app_config.app_id
                and context.identity.tenant_id == app_config.tenant_id
            ):
                run_id = context.workflow_run_id
            user_type = context.identity.user_type if context.identity.user_id == entity.user_id else ""
            workflow_context = workflow_logging_context(
                tenant_id=app_config.tenant_id or "",
                app_id=app_config.app_id or "",
                workflow_run_id=run_id or "",
                workflow_id=app_config.workflow_id or "",
                user_id=entity.user_id or "",
                user_type=user_type,
            )
            attributes: dict[str, AttributeValue] = {DifySpanAttributes.STREAMING: entity.stream}
            if app_config.workflow_id:
                attributes[DifySpanAttributes.WORKFLOW_ID] = app_config.workflow_id
            span_name = self._build_span_name(wrapped)
        except Exception as exc:
            logger.warning("Failed to prepare workflow execution span attributes: %s", type(exc).__name__)
            return wrapped(*args, **kwargs)

        if isinstance(tracer, NoOpTracer) or not should_start_span():
            # Even a no-op span would replace an unrelated ambient recording span.
            with workflow_context:
                return wrapped(*args, **kwargs)

        with (
            workflow_context,
            tracer.start_as_current_span(
                span_name,
                kind=SpanKind.INTERNAL,
                attributes=attributes,
                record_exception=False,
                set_status_on_exception=False,
            ) as span,
        ):
            set_correlation_span_attributes()
            try:
                result = wrapped(*args, **kwargs)
                span.set_status(Status(StatusCode.OK))
                return result
            except Exception as exc:
                span.set_attribute(DifySpanAttributes.ERROR_CLASS, type(exc).__name__)
                span.set_status(Status(StatusCode.ERROR))
                raise
