"""Tests for logging context module."""

import uuid
from collections.abc import Iterator
from contextvars import Context, copy_context

import pytest

from core.logging.context import (
    IdentityContext,
    LoggingContext,
    clear_request_context,
    get_identity_context,
    get_logging_context,
    get_request_id,
    get_trace_id,
    init_request_context,
    set_identity_context,
    start_http_request,
    use_logging_context,
    validate_request_id,
    workflow_logging_context,
)


@pytest.fixture(autouse=True)
def _reset_logging_context() -> Iterator[None]:
    clear_request_context()
    yield
    clear_request_context()


class TestLoggingContext:
    """Tests for the logging context functions."""

    def test_init_creates_request_id_without_fabricating_trace(self) -> None:
        context = Context()
        context.run(init_request_context)
        assert uuid.UUID(context.run(get_request_id)).version == 4
        assert context.run(get_trace_id) == ""

    @pytest.mark.parametrize("value", ["trailing\n", "tab\t", "a,b", "nul\x00", "  spaced  ", b"wire-id", 123])
    def test_unsafe_ingress_never_survives_reinitialization(self, value: object) -> None:
        start_http_request(validate_request_id(value))
        request_id = get_request_id()
        assert uuid.UUID(request_id).version == 4
        init_request_context()
        assert get_request_id() == request_id

    def test_clear_resets_context(self) -> None:
        start_http_request("ingress")
        set_identity_context(tenant_id="tenant", app_id="app")
        clear_request_context()
        assert get_request_id() == ""
        assert not get_logging_context().attributes()
        init_request_context()
        assert get_request_id() != "ingress"

    def test_default_values_are_empty(self) -> None:
        """A context that was never initialized should expose empty values."""
        untouched_context = Context()

        assert untouched_context.run(get_request_id) == ""
        assert untouched_context.run(get_trace_id) == ""
        assert untouched_context.run(get_identity_context) == ("", "", "")

    def test_multiple_inits_create_different_ids(self) -> None:
        """Each init should create new unique IDs."""
        init_request_context()
        first_request_id = get_request_id()

        init_request_context()
        second_request_id = get_request_id()

        assert first_request_id != second_request_id

    def test_context_isolation(self) -> None:
        """A request initialized in another context should not change the current one."""
        init_request_context()
        current_ids = (get_request_id(), get_trace_id())

        other_context = copy_context()
        other_context.run(init_request_context)

        assert other_context.run(get_request_id) != current_ids[0]
        assert other_context.run(get_trace_id) == current_ids[1]
        assert (get_request_id(), get_trace_id()) == current_ids

    def test_set_identity_context(self) -> None:
        set_identity_context(tenant_id="tenant-1", user_id="user-1", user_type="end_user")

        identity = get_identity_context()
        assert identity.tenant_id == "tenant-1"
        assert identity.user_id == "user-1"
        assert identity.user_type == "end_user"

    def test_set_identity_context_replaces_all_fields(self) -> None:
        set_identity_context(tenant_id="tenant-1", user_id="user-1", user_type="account")

        set_identity_context(user_id="user-2", user_type="end_user")

        assert get_identity_context() == ("", "user-2", "end_user")

    def test_identity_context_is_copied_as_primitive_values(self) -> None:
        set_identity_context(tenant_id="tenant-1", user_id="user-1", user_type="end_user")
        copied_context = copy_context()

        clear_request_context()

        assert get_identity_context() == ("", "", "")
        assert copied_context.run(get_identity_context) == ("tenant-1", "user-1", "end_user")

    def test_init_clears_existing_identity_context(self) -> None:
        set_identity_context(tenant_id="tenant-1", user_id="user-1", user_type="end_user")

        init_request_context()

        assert get_identity_context() == ("", "", "")

    def test_clear_resets_identity_context(self) -> None:
        set_identity_context(tenant_id="tenant-1", user_id="user-1", user_type="end_user")

        clear_request_context()

        assert get_identity_context() == ("", "", "")


def test_nested_run_keeps_only_its_caller_and_unwinds_after_failure() -> None:
    caller = LoggingContext(
        request_id="request",
        identity=IdentityContext("tenant"),
        workflow_id="outer",
        workflow_run_id="outer-run",
        node_id="tool",
        node_execution_id="call",
        node_attempt_id="try",
        invocation_id="agent",
        parent_invocation_id="parent",
    )

    def fail_nested_run() -> None:
        with workflow_logging_context(
            tenant_id="tenant", app_id="inner-app", workflow_id="inner", workflow_run_id="inner-run"
        ):
            assert get_logging_context().execution_attributes() == {
                "request_id": "request",
                "app_id": "inner-app",
                "workflow_id": "inner",
                "workflow_run_id": "inner-run",
                "caller_workflow_id": "outer",
                "caller_node_execution_id": "call",
                "invocation_id": "agent",
                "parent_invocation_id": "parent",
            }
            raise RuntimeError("failure")

    with use_logging_context(caller):
        with pytest.raises(RuntimeError, match="failure"):
            fail_nested_run()
        assert get_logging_context() is caller
        set_identity_context(tenant_id="another", user_id="bound")
        assert get_logging_context().execution_attributes() == {"request_id": "request"}
    assert get_logging_context() == LoggingContext()
    with use_logging_context(caller):
        clear_request_context()
        assert get_logging_context() == LoggingContext()
