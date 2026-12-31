import re
from unittest import mock

import pytest
from opentelemetry.trace import NonRecordingSpan, SpanContext, use_span
from werkzeug.exceptions import BadRequest

from core.helper.trace_id_helper import (
    ParentTraceContext,
    extract_external_trace_id_from_args,
    extract_parent_trace_context_from_args,
    extract_trace_session_id_from_args,
    generate_traceparent_header,
    get_external_trace_id,
    get_span_id_from_otel_context,
    get_trace_session_id,
    is_valid_trace_id,
    parse_traceparent_header,
)


@pytest.mark.parametrize(
    ("trace_id", "expected"),
    [
        ("abc", True),
        ("abc123", True),
        ("A-B_C-123", True),
        ("a" * 128, True),
        ("", False),
        ("a" * 129, False),
        ("abc!@#", False),
        ("空格", False),
        ("with space", False),
        # `$` also matches before a trailing newline, so "abc\n" used to slip
        # through the character filter and the 128-character ceiling.
        ("abc\n", False),
        ("\nabc", False),
        ("a" * 128 + "\n", False),
        ("abc\r", False),
    ],
)
def test_is_valid_trace_id(trace_id: str, expected: bool) -> None:
    assert is_valid_trace_id(trace_id) is expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({"trace_session_id": "session-1"}, {"trace_session_id": "session-1"}),
        ({"trace_session_id": "  session-1  "}, {"trace_session_id": "session-1"}),
        ({"trace_session_id": "   "}, {}),
        ({"inputs": {}}, {}),
        ({}, {}),
    ],
)
def test_extract_trace_session_id_from_args(args: dict[str, object], expected: dict[str, str]) -> None:
    assert extract_trace_session_id_from_args(args) == expected


class _Request:
    def __init__(
        self,
        *,
        headers: dict[str, object] | None = None,
        args: dict[str, object] | None = None,
        json: object = None,
        is_json: bool = True,
    ) -> None:
        self.headers = headers or {}
        self.args = args or {}
        self.json = json
        self.is_json = is_json


def test_get_trace_session_id_prefers_header_over_query_and_body() -> None:
    request = _Request(
        headers={"X-Trace-Session-Id": "  header-session  "},
        args={"trace_session_id": "query-session"},
        json={"trace_session_id": "body-session"},
    )

    assert get_trace_session_id(request) == "header-session"


def test_get_trace_session_id_prefers_query_over_body() -> None:
    request = _Request(
        args={"trace_session_id": "  query-session  "},
        json={"trace_session_id": "body-session"},
    )

    assert get_trace_session_id(request) == "query-session"


def test_get_trace_session_id_reads_body_when_no_higher_priority_input() -> None:
    request = _Request(json={"trace_session_id": "  body/session:123  "})

    assert get_trace_session_id(request) == "body/session:123"


def test_get_trace_session_id_ignores_invalid_lower_priority_value() -> None:
    request = _Request(
        headers={"X-Trace-Session-Id": "header-session"},
        json={"trace_session_id": "   "},
    )

    assert get_trace_session_id(request) == "header-session"


@pytest.mark.parametrize(
    "trace_session_request",
    [
        _Request(headers={"X-Trace-Session-Id": "   "}, json={"trace_session_id": "body-session"}),
        _Request(headers={"X-Trace-Session-Id": 123}),
        _Request(headers={"X-Trace-Session-Id": "x" * 201}),
    ],
)
def test_get_trace_session_id_rejects_invalid_highest_priority_input(trace_session_request: _Request) -> None:
    with pytest.raises(BadRequest) as exc_info:
        get_trace_session_id(trace_session_request)

    assert "trace_session_id" in str(exc_info.value)


def test_get_trace_session_id_does_not_read_trace_id_or_traceparent() -> None:
    request = _Request(
        headers={
            "X-Trace-Id": "trace-id",
            "traceparent": "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01",
        },
        args={"trace_id": "query-trace-id"},
        json={"trace_id": "body-trace-id"},
    )

    assert get_trace_session_id(request) is None


class TestTraceIdHelper:
    """Test cases for trace_id_helper.py"""

    @pytest.mark.parametrize(
        ("req", "expected"),
        [
            (_Request(headers={"X-Trace-Id": "abc123"}, is_json=False), "abc123"),
            (_Request(args={"trace_id": "abc123"}, is_json=False), "abc123"),
            (_Request(json={"trace_id": "abc123"}), "abc123"),
            # Priority: header, then args, then JSON body
            (
                _Request(
                    headers={"X-Trace-Id": "header_id"}, args={"trace_id": "args_id"}, json={"trace_id": "json_id"}
                ),
                "header_id",
            ),
            (_Request(args={"trace_id": "args_id"}, json={"trace_id": "json_id"}), "args_id"),
            (_Request(json={"trace_id": "json_id"}), "json_id"),
            # Invalid or missing
            (_Request(headers={"X-Trace-Id": "!!!"}, is_json=False), None),
            (_Request(args={"trace_id": "!!!"}, is_json=False), None),
            (_Request(json={"trace_id": "!!!"}), None),
            (_Request(is_json=False), None),
        ],
    )
    def test_get_external_trace_id(self, req: _Request, expected: str | None) -> None:
        assert get_external_trace_id(req) == expected

    @pytest.mark.parametrize("json_body", [["a"], "trace-123", 123, True, None])
    def test_get_external_trace_id_ignores_non_mapping_json_body(self, json_body: object) -> None:
        """Should ignore non-mapping JSON bodies instead of raising AttributeError"""
        req = _Request(is_json=True, json=json_body)
        assert get_external_trace_id(req) is None

        traceparent = "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01"
        req_with_traceparent = _Request(
            headers={"traceparent": traceparent},
            is_json=True,
            json=json_body,
        )
        assert get_external_trace_id(req_with_traceparent) == "5b8aa5a2d2c872e8321cf37308d69df2"

    @pytest.mark.parametrize(
        ("args", "expected"),
        [
            ({"external_trace_id": "abc123"}, {"external_trace_id": "abc123"}),
            ({"other": "value"}, {}),
            ({}, {}),
        ],
    )
    def test_extract_external_trace_id_from_args(self, args: dict[str, object], expected: dict[str, object]) -> None:
        """Test extraction of external_trace_id from args mapping"""
        assert extract_external_trace_id_from_args(args) == expected

    @pytest.mark.parametrize(
        ("args", "expected"),
        [
            (
                {
                    "parent_trace_context": {
                        "parent_workflow_run_id": "workflow-run-1",
                        "parent_node_execution_id": "node-execution-1",
                    }
                },
                {
                    "parent_trace_context": ParentTraceContext(
                        parent_workflow_run_id="workflow-run-1",
                        parent_node_execution_id="node-execution-1",
                    )
                },
            ),
            (
                {
                    "parent_trace_context": {
                        "parent_workflow_run_id": "workflow-run-1",
                    }
                },
                {},
            ),
            (
                {
                    "parent_trace_context": {
                        "parent_node_execution_id": "node-execution-1",
                    }
                },
                {},
            ),
            (
                {
                    "parent_trace_context": {
                        "parent_workflow_run_id": 123,
                        "parent_node_execution_id": "node-execution-1",
                    }
                },
                {},
            ),
            (
                {
                    "parent_trace_context": {
                        "parent_workflow_run_id": "workflow-run-1",
                        "parent_node_execution_id": None,
                    }
                },
                {},
            ),
            # A typed context follows the same completeness rule as raw mappings.
            (
                {
                    "parent_trace_context": ParentTraceContext(
                        parent_workflow_run_id="workflow-run-1",
                        parent_node_execution_id=None,
                    )
                },
                {},
            ),
            ({}, {}),
        ],
    )
    def test_extract_parent_trace_context_from_args(self, args: dict[str, object], expected: dict[str, object]) -> None:
        """Test extraction of parent_trace_context from args mapping"""
        assert extract_parent_trace_context_from_args(args) == expected


class TestGetSpanIdFromOtelContext:
    def test_returns_none_without_span(self) -> None:
        with mock.patch("opentelemetry.trace.get_current_span", return_value=None, autospec=True):
            result = get_span_id_from_otel_context()
            assert result is None

    def test_returns_span_id_when_available(self) -> None:
        span = NonRecordingSpan(SpanContext(trace_id=1, span_id=0x051581BF3BB55C45, is_remote=False))
        with use_span(span):
            result = get_span_id_from_otel_context()
            assert result == "051581bf3bb55c45"

    def test_returns_none_on_exception(self) -> None:
        with mock.patch("opentelemetry.trace.get_current_span", side_effect=Exception("Test error"), autospec=True):
            result = get_span_id_from_otel_context()
            assert result is None


class TestGenerateTraceparentHeader:
    def test_generates_valid_format(self) -> None:
        with mock.patch("opentelemetry.trace.get_current_span", return_value=None, autospec=True):
            result = generate_traceparent_header()

        assert result is not None
        assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", result)

    def test_uses_otel_context_when_available(self) -> None:
        span = NonRecordingSpan(
            SpanContext(
                trace_id=0x5B8AA5A2D2C872E8321CF37308D69DF2,
                span_id=0x051581BF3BB55C45,
                is_remote=False,
            )
        )
        with use_span(span):
            result = generate_traceparent_header()
            assert result == "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01"


class TestParseTraceparentHeader:
    def test_parses_valid_traceparent(self) -> None:
        traceparent = "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01"
        result = parse_traceparent_header(traceparent)

        assert result == "5b8aa5a2d2c872e8321cf37308d69df2"

    @pytest.mark.parametrize(
        "traceparent",
        [
            "",
            # Wrong number of parts
            "00-abc-def",
            # Wrong trace_id length
            "00-abc-def-01",
            # trace-id must not be all zeroes
            "00-00000000000000000000000000000000-051581bf3bb55c45-01",
            # trace-id must be lowercase hex
            "00-5B8AA5A2D2C872E8321CF37308D69DF2-051581bf3bb55c45-01",
            "00-zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-051581bf3bb55c45-01",
            # version `ff` is forbidden
            "ff-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01",
            # parent-id must be 16 hex characters and must not be all zeroes
            "00-5b8aa5a2d2c872e8321cf37308d69df2-0000000000000000-01",
            "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c4-01",
            # flags must be two hex characters
            "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-1",
            # version 00 does not allow additional fields
            "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-01-extra",
        ],
    )
    def test_returns_none_for_traceparent_the_spec_rejects(self, traceparent: str) -> None:
        assert parse_traceparent_header(traceparent) is None

    def test_accepts_an_upper_bound_flags_byte(self) -> None:
        traceparent = "00-5b8aa5a2d2c872e8321cf37308d69df2-051581bf3bb55c45-ff"

        assert parse_traceparent_header(traceparent) == "5b8aa5a2d2c872e8321cf37308d69df2"
