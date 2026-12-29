import logging
from collections.abc import Callable
from typing import override

from opentelemetry.trace import SpanKind, Status, StatusCode, Tracer
from opentelemetry.util.types import AttributeValue

from core.logging.context import get_request_id
from extensions.otel.decorators.handler import SpanHandler
from extensions.otel.semconv import DifySpanAttributes, GenAIAttributes
from models.model import Account

logger = logging.getLogger(__name__)


class AppGenerateHandler(SpanHandler):
    """Span handler for ``AppGenerateService.generate``."""

    @override
    def wrapper[**P, R](
        self,
        tracer: Tracer,
        wrapped: Callable[P, R],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        """Trace resolved application and user identifiers, omitting absent request and workflow IDs."""
        try:
            arguments = self._extract_arguments(wrapped, *args, **kwargs)
            if not arguments:
                return wrapped(*args, **kwargs)

            app_model = arguments.get("app_model")
            user = arguments.get("user")
            args_dict = arguments.get("args", {})
            streaming = arguments.get("streaming", True)

            if not app_model or not user or not isinstance(args_dict, dict):
                return wrapped(*args, **kwargs)
            identifiers = {
                DifySpanAttributes.APP_ID: app_model.id,
                DifySpanAttributes.TENANT_ID: app_model.tenant_id,
                DifySpanAttributes.REQUEST_ID: get_request_id(),
                DifySpanAttributes.USER_ID: user.id,
                GenAIAttributes.USER_ID: user.id,
                DifySpanAttributes.WORKFLOW_ID: args_dict.get("workflow_id"),
            }
            attributes: dict[str, AttributeValue] = {
                key: value for key, value in identifiers.items() if isinstance(value, str) and value
            }
            attributes[DifySpanAttributes.USER_TYPE] = "account" if isinstance(user, Account) else "enduser"
            attributes[DifySpanAttributes.STREAMING] = streaming

            span_name = self._build_span_name(wrapped)
        except Exception as exc:
            logger.warning("Failed to prepare span attributes for AppGenerateService.generate: %s", exc, exc_info=True)
            return wrapped(*args, **kwargs)

        with tracer.start_as_current_span(span_name, kind=SpanKind.INTERNAL, attributes=attributes) as span:
            try:
                result = wrapped(*args, **kwargs)
                span.set_status(Status(StatusCode.OK))
                return result
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
