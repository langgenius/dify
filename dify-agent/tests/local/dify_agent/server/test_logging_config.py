import io
import json
import logging

from dify_agent.server.logging_config import configure_agent_logging


def test_scheduled_run_failure_emits_one_json_record() -> None:
    stream = io.StringIO()
    agent_logger = logging.getLogger("dify_agent")
    original_handlers = agent_logger.handlers[:]
    original_level = agent_logger.level
    original_propagate = agent_logger.propagate
    try:
        configure_agent_logging(stream=stream)
        logger = logging.getLogger("dify_agent.runtime.run_scheduler")
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logger.exception("scheduled run failed", extra={"run_id": "run-123"})
    finally:
        agent_logger.handlers[:] = original_handlers
        agent_logger.setLevel(original_level)
        agent_logger.propagate = original_propagate

    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["severity"] == "ERROR"
    assert payload["message"] == "scheduled run failed"
    assert payload["attributes"]["run_id"] == "run-123"
    assert "RuntimeError: boom" in payload["stack_trace"]
