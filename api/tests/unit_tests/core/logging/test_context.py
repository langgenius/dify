"""Tests for logging context module."""

import uuid
from collections.abc import Iterator
from contextvars import Context, copy_context

import pytest

from core.logging.context import (
    clear_request_context,
    get_identity_context,
    get_request_id,
    get_trace_id,
    init_request_context,
    set_identity_context,
)


@pytest.fixture(autouse=True)
def _reset_logging_context() -> Iterator[None]:
    clear_request_context()
    yield
    clear_request_context()


class TestLoggingContext:
    """Tests for the logging context functions."""

    def test_init_creates_request_and_trace_ids(self) -> None:
        """init_request_context should create a 10-char request ID and derive a 32-char trace ID from it."""
        init_request_context()

        request_id = get_request_id()
        trace_id = get_trace_id()
        assert len(request_id) == 10
        assert all(c in "0123456789abcdef" for c in request_id)
        assert len(trace_id) == 32
        assert all(c in "0123456789abcdef" for c in trace_id)
        assert trace_id == uuid.uuid5(uuid.NAMESPACE_DNS, request_id).hex

    def test_clear_resets_context(self) -> None:
        """clear_request_context should reset both IDs to empty strings."""
        init_request_context()
        assert get_request_id() != ""
        assert get_trace_id() != ""

        clear_request_context()
        assert get_request_id() == ""
        assert get_trace_id() == ""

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
        first_trace_id = get_trace_id()

        init_request_context()
        second_request_id = get_request_id()
        second_trace_id = get_trace_id()

        assert first_request_id != second_request_id
        assert first_trace_id != second_trace_id

    def test_context_isolation(self) -> None:
        """A request initialized in another context should not change the current one."""
        init_request_context()
        current_ids = (get_request_id(), get_trace_id())

        other_context = copy_context()
        other_context.run(init_request_context)

        assert other_context.run(get_request_id) != current_ids[0]
        assert other_context.run(get_trace_id) != current_ids[1]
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
