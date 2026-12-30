from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

import dify_agent.server.observability as server_observability
from dify_agent.server.logging_config import AgentJSONFormatter, configure_agent_logging
from dify_agent.server.settings import ServerSettings

PROJECT_ROOT = Path(__file__).resolve().parents[4]
FIXED_CREATED = datetime(2026, 12, 24, 7, 1, 15, 123000, tzinfo=UTC).timestamp()
EXPECTED_FIXED_TS = "2026-12-24T07:01:15.123Z"


@pytest.fixture(autouse=True)
def _isolated_agent_logger() -> Iterator[None]:
    """Isolate process-global ``dify_agent`` logger state for each test."""
    agent_logger = logging.getLogger("dify_agent")
    original_handlers = agent_logger.handlers[:]
    original_level = agent_logger.level
    original_propagate = agent_logger.propagate
    agent_logger.handlers.clear()
    agent_logger.setLevel(logging.NOTSET)
    agent_logger.propagate = True
    try:
        yield
    finally:
        agent_logger.handlers[:] = original_handlers
        agent_logger.setLevel(original_level)
        agent_logger.propagate = original_propagate


def _make_record(
    *,
    level: int = logging.INFO,
    levelname: str | None = None,
    msg: str = "scheduled run %d",
    args: tuple[Any, ...] = (7,),
    pathname: str = "/app/src/dify_agent/runtime/run_scheduler.py",
    lineno: int = 331,
    exc_info: Any = None,
    sinfo: str | None = None,
    extra: dict[str, Any] | None = None,
) -> logging.LogRecord:
    logger = logging.getLogger("dify_agent.runtime.run_scheduler")
    record = logger.makeRecord(
        name=logger.name,
        level=level,
        fn=pathname,
        lno=lineno,
        msg=msg,
        args=args,
        exc_info=exc_info,
        func="test_func",
        extra=extra,
        sinfo=sinfo,
    )
    record.created = FIXED_CREATED
    if levelname is not None:
        record.levelname = levelname
    return record


@pytest.mark.parametrize(
    ("levelno", "levelname", "expected_severity"),
    [
        (logging.DEBUG, "DEBUG", "DEBUG"),
        (logging.INFO, "INFO", "INFO"),
        (logging.WARNING, "WARNING", "WARN"),
        (logging.ERROR, "ERROR", "ERROR"),
        (logging.CRITICAL, "CRITICAL", "ERROR"),
        (25, "NOTICE", "NOTICE"),
    ],
)
def test_formatter_maps_severity_and_emits_core_schema(
    levelno: int,
    levelname: str,
    expected_severity: str,
) -> None:
    formatter = AgentJSONFormatter()
    record = _make_record(level=levelno, levelname=levelname)

    formatted = formatter.format(record)

    assert json.loads(formatted) == {
        "ts": EXPECTED_FIXED_TS,
        "severity": expected_severity,
        "service": "dify-agent",
        "caller": "run_scheduler.py:331",
        "message": "scheduled run 7",
    }


def test_formatter_uses_configured_service_name() -> None:
    formatter = AgentJSONFormatter(service_name="custom-agent")
    record = _make_record(level=logging.INFO, msg="ready", args=())

    payload = json.loads(formatter.format(record))

    assert payload["service"] == "custom-agent"


def test_formatter_extracts_extra_attributes_without_standard_field_leaks() -> None:
    class _CustomValue:
        def __str__(self) -> str:
            return "custom-object-repr"

    formatter = AgentJSONFormatter()
    record = _make_record(
        msg="job metadata",
        args=(),
        extra={
            "run_id": "run-123",
            "trace_id": "trace-abc",
            "span_id": "span-def",
            "attributes": "non-mapping-extra",
            "artifact_path": Path("/tmp/report.json"),
            "tags": {"only"},
            "custom": _CustomValue(),
        },
    )
    # Simulate Formatter-populated attributes that may already exist when another
    # handler formatted the same record first.
    record.asctime = "2026-12-24 07:01:15,123"
    record.message = "job metadata"
    assert "taskName" in record.__dict__

    payload = json.loads(formatter.format(record))

    assert "trace_id" not in payload
    assert "span_id" not in payload
    assert "stack_trace" not in payload
    assert payload["attributes"] == {
        "run_id": "run-123",
        "trace_id": "trace-abc",
        "span_id": "span-def",
        "attributes": "non-mapping-extra",
        "artifact_path": "/tmp/report.json",
        "tags": "{'only'}",
        "custom": "custom-object-repr",
    }


def test_formatter_includes_stack_trace_for_warning_with_exc_info() -> None:
    formatter = AgentJSONFormatter()
    try:
        raise RuntimeError("transient failure")
    except RuntimeError:
        record = _make_record(level=logging.WARNING, msg="retrying", args=(), exc_info=sys.exc_info())

    payload = json.loads(formatter.format(record))

    assert payload["severity"] == "WARN"
    assert "Traceback (most recent call last):" in payload["stack_trace"]
    assert "\n" in payload["stack_trace"]
    assert "RuntimeError: transient failure" in payload["stack_trace"]


def test_formatter_uses_exc_text_when_exc_info_is_absent() -> None:
    formatter = AgentJSONFormatter()
    record = _make_record(level=logging.ERROR, msg="cached failure", args=(), exc_info=None)
    record.exc_text = "Traceback (most recent call last):\nValueError: preformatted"

    payload = json.loads(formatter.format(record))

    assert payload["stack_trace"] == "Traceback (most recent call last):\nValueError: preformatted"


def test_formatter_includes_stack_info_alone() -> None:
    formatter = AgentJSONFormatter()
    stack_info = 'Stack (most recent call last):\n  File "app.py", line 10, in handle'
    record = _make_record(level=logging.INFO, msg="checkpoint", args=(), exc_info=None, sinfo=stack_info)

    payload = json.loads(formatter.format(record))

    assert payload["stack_trace"] == stack_info


def test_formatter_preserves_both_exc_info_and_stack_info() -> None:
    formatter = AgentJSONFormatter()
    stack_info = 'Stack (most recent call last):\n  File "app.py", line 10, in handle'
    try:
        raise RuntimeError("combined failure")
    except RuntimeError:
        record = _make_record(
            level=logging.ERROR,
            msg="failed with stack",
            args=(),
            exc_info=sys.exc_info(),
            sinfo=stack_info,
        )

    payload = json.loads(formatter.format(record))

    stack_trace = payload["stack_trace"]
    assert "Traceback (most recent call last):" in stack_trace
    assert "RuntimeError: combined failure" in stack_trace
    assert stack_trace.endswith(f"\n{stack_info}")


def test_formatter_omits_stack_trace_for_empty_exc_info_tuple() -> None:
    formatter = AgentJSONFormatter()
    record = _make_record(level=logging.ERROR, msg="no active exception", args=(), exc_info=(None, None, None))

    payload = json.loads(formatter.format(record))

    assert "stack_trace" not in payload


def test_formatter_escapes_multiline_and_unicode_line_separators_into_one_line() -> None:
    formatter = AgentJSONFormatter()
    message = "line1\nline2\r\nline3\u2028line4\u2029line5\x85line6"
    detail = "attr1\nattr2\rattr3\u2028attr4\u2029attr5\x85attr6"
    try:
        raise RuntimeError("boom\nsecond line\u2028third")
    except RuntimeError:
        record = _make_record(
            level=logging.ERROR,
            msg=message,
            args=(),
            exc_info=sys.exc_info(),
            extra={"detail": detail},
        )

    formatted = formatter.format(record)

    assert len(formatted.splitlines()) == 1
    assert "\n" not in formatted
    assert "\r" not in formatted
    assert "\u2028" not in formatted
    assert "\u2029" not in formatted
    assert "\x85" not in formatted
    payload = json.loads(formatted)
    assert payload["message"] == message
    assert payload["attributes"] == {"detail": detail}
    assert "RuntimeError: boom\nsecond line\u2028third" in payload["stack_trace"]


def test_configure_agent_logging_is_idempotent_and_writes_json_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    agent_logger = logging.getLogger("dify_agent")

    configure_agent_logging()
    first_handler = agent_logger.handlers[0]
    configure_agent_logging()

    assert len(agent_logger.handlers) == 1
    assert agent_logger.handlers[0] is first_handler
    assert isinstance(first_handler, logging.StreamHandler)
    assert isinstance(first_handler.formatter, AgentJSONFormatter)

    logging.getLogger("dify_agent.runtime.run_scheduler").info("worker started", extra={"run_id": "run-1"})

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["severity"] == "INFO"
    assert payload["service"] == "dify-agent"
    assert payload["message"] == "worker started"
    assert payload["attributes"] == {"run_id": "run-1"}


def test_create_app_configures_agent_logging_idempotently(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in tuple(os.environ):
        if name.startswith(("DIFY_AGENT_", "OTEL_", "LOGFIRE_")):
            monkeypatch.delenv(name)
    monkeypatch.setitem(ServerSettings.model_config, "env_file", None)
    monkeypatch.setattr(server_observability, "_global_instrumentation_ready", False)
    monkeypatch.setattr(server_observability, "_global_trace_context_mode", None)

    from dify_agent.server.app import create_app

    # Importing dify_agent.server.app executes module-level ``app = create_app()``;
    # reset the logger so this test deterministically observes two fresh calls.
    agent_logger = logging.getLogger("dify_agent")
    agent_logger.handlers.clear()
    agent_logger.setLevel(logging.NOTSET)
    settings = ServerSettings(_env_file=None, redis_url="redis://example.invalid/0")

    create_app(settings)
    assert len(agent_logger.handlers) == 1
    installed_handler = agent_logger.handlers[0]
    create_app(settings)

    assert len(agent_logger.handlers) == 1
    assert agent_logger.handlers[0] is installed_handler
    assert isinstance(installed_handler.formatter, AgentJSONFormatter)

    logging.getLogger("dify_agent.server.test").info("app ready")

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["severity"] == "INFO"
    assert payload["message"] == "app ready"


@pytest.mark.parametrize("initial_level", [logging.NOTSET, logging.WARNING])
def test_configure_agent_logging_preserves_existing_external_handler_and_level(
    capsys: pytest.CaptureFixture[str],
    initial_level: int,
) -> None:
    captured: list[logging.LogRecord] = []

    class _ExternalHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    agent_logger = logging.getLogger("dify_agent")
    external_handler = _ExternalHandler()
    agent_logger.addHandler(external_handler)
    agent_logger.setLevel(initial_level)

    configure_agent_logging()

    assert agent_logger.handlers == [external_handler]
    assert agent_logger.level == initial_level

    logging.getLogger("dify_agent.runtime.test").warning("external only")
    assert len(captured) == 1
    assert captured[0].getMessage() == "external only"
    assert capsys.readouterr().err == ""


def test_configure_agent_logging_sets_info_level_when_notset(capsys: pytest.CaptureFixture[str]) -> None:
    agent_logger = logging.getLogger("dify_agent")
    root_logger = logging.getLogger()
    original_root_level = root_logger.level
    root_logger.setLevel(logging.WARNING)
    try:
        configure_agent_logging()

        assert agent_logger.level == logging.INFO
        assert agent_logger.getEffectiveLevel() == logging.INFO

        child = logging.getLogger("dify_agent.runtime.level_check")
        child.debug("ignored debug")
        child.info("emitted info")
    finally:
        root_logger.setLevel(original_root_level)

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["severity"] == "INFO"
    assert payload["message"] == "emitted info"


def test_configure_agent_logging_preserves_explicit_level_without_handlers(capsys: pytest.CaptureFixture[str]) -> None:
    agent_logger = logging.getLogger("dify_agent")
    agent_logger.setLevel(logging.WARNING)

    configure_agent_logging()

    assert agent_logger.level == logging.WARNING
    assert len(agent_logger.handlers) == 1

    child = logging.getLogger("dify_agent.runtime.level_preserved")
    child.info("suppressed info")
    child.warning("emitted warning")

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["severity"] == "WARN"
    assert payload["message"] == "emitted warning"


def test_configure_agent_logging_preserves_propagation_for_caplog(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_agent_logging()

    agent_logger = logging.getLogger("dify_agent")
    assert agent_logger.propagate is True

    child_logger_name = "dify_agent.runtime.caplog_interop"
    with caplog.at_level(logging.INFO, logger=child_logger_name):
        logging.getLogger(child_logger_name).info("captured info", extra={"run_id": "run-42"})

    assert [(record.name, record.levelname, record.getMessage()) for record in caplog.records] == [
        (child_logger_name, "INFO", "captured info")
    ]
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["message"] == "captured info"
    assert payload["attributes"] == {"run_id": "run-42"}


def test_uvicorn_startup_and_run_scheduler_failure_emit_one_json_line(tmp_path: Path) -> None:
    script = dedent(
        """
        import asyncio
        import logging
        import logging.config

        import httpx
        import uvicorn.config

        logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
        assert logging.getLogger().handlers == []
        assert logging.getLogger().level == logging.WARNING

        import dify_agent.server.app as app_module
        from dify_agent.protocol.schemas import CreateRunRequest, RunComposition
        from dify_agent.runtime.context import Services
        from dify_agent.runtime.run_scheduler import RunScheduler
        from dify_agent.server.schemas import RunRecord
        from dify_agent.server.settings import ServerSettings

        # Calling create_app() again after module import verifies idempotency under Uvicorn.
        app_module.create_app(ServerSettings(_env_file=None, redis_url="redis://example.invalid/0"))
        assert logging.getLogger().handlers == []

        class _InMemoryRunStore:
            async def create_run(self) -> RunRecord:
                return RunRecord(run_id="run-fail-1", status="running")

            async def get_cancellation_intent(self, run_id: str) -> None:
                del run_id
                return None

            async def wait_for_cancellation(self, run_id: str) -> None:
                del run_id
                await asyncio.Event().wait()

        class _RaisingRunner:
            terminal_session_snapshot = None
            terminal_usage = None
            terminal_tool_call_limits: dict[str, object] = {}

            def close_tool_admission(self) -> None:
                pass

            async def run(self) -> None:
                raise RuntimeError("boom from scheduled run")

        async def scenario() -> None:
            async with httpx.AsyncClient(trust_env=False) as client:
                scheduler = RunScheduler(
                    store=_InMemoryRunStore(),  # type: ignore[arg-type]
                    services=Services(plugin_daemon_http_client=client, dify_api_http_client=client),
                    runner_factory=lambda _record, _request: _RaisingRunner(),
                )
                record = await scheduler.create_run(CreateRunRequest(composition=RunComposition(layers=[])))
                task = scheduler.active_tasks[record.run_id]
                await task
                await scheduler.shutdown()

        asyncio.run(scenario())
        """
    )

    env = {key: value for key, value in os.environ.items() if not key.startswith(("DIFY_AGENT_", "OTEL_", "LOGFIRE_"))}
    env["PYTHONPATH"] = os.pathsep.join(part for part in (str(PROJECT_ROOT / "src"), env.get("PYTHONPATH", "")) if part)

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    lines = result.stderr.splitlines()
    assert len(lines) == 1, result.stderr

    payload = json.loads(lines[0])
    assert set(payload) == {"ts", "severity", "service", "caller", "message", "attributes", "stack_trace"}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", payload["ts"])
    assert payload["severity"] == "ERROR"
    assert payload["service"] == "dify-agent"
    assert re.fullmatch(r"run_scheduler\.py:\d+", payload["caller"])
    assert payload["message"] == "scheduled run failed"
    assert payload["attributes"] == {"run_id": "run-fail-1"}
    assert "Traceback (most recent call last):" in payload["stack_trace"]
    assert "\n" in payload["stack_trace"]
    assert "RuntimeError: boom from scheduled run" in payload["stack_trace"]
