from collections.abc import Iterator
from unittest import mock

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from core.logging.context import clear_request_context
from models import Account
from tests.helpers.unit.config_override import config_overrides_context


def _user() -> Account:
    user = Account(name="Test User", email="otel@example.com")
    user.id = "user-id"
    return user


@pytest.fixture(autouse=True)
def _reset_logging_context() -> Iterator[None]:
    clear_request_context()
    yield
    clear_request_context()


def test_on_user_loaded_ignores_ended_sdk_span(caplog: pytest.LogCaptureFixture) -> None:
    from extensions.otel import runtime

    tracer_provider = TracerProvider()
    span = tracer_provider.get_tracer(__name__).start_span("ended")
    span.end()
    user = _user()

    with (
        trace.use_span(span, end_on_exit=False),
        config_overrides_context(ENABLE_OTEL=True),
        mock.patch.object(runtime, "extract_tenant_id", return_value="tenant-id"),
        caplog.at_level("WARNING", logger="opentelemetry.sdk.trace"),
    ):
        runtime.on_user_loaded(None, user)

    assert "Setting attribute on ended span" not in caplog.text
