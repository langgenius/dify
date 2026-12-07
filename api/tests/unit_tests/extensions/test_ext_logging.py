import logging
from datetime import UTC, datetime

import pytest

from configs.feature import LoggingConfig
from core.logging import AGENT_AUDIT_LOGGER_NAME
from extensions.ext_logging import _apply_timezone, _configure_agent_audit_logger
from tests.helpers.unit.config_override import config_overrides_context


@pytest.mark.parametrize(
    ("configured", "expected_local_time"),
    [
        ("utc", "2026-01-15 12:00:00"),
        ("asia/shanghai", "2026-01-15 20:00:00"),
    ],
)
def test_apply_timezone_uses_validated_logging_config(configured: str, expected_local_time: str) -> None:
    logging_config = LoggingConfig(LOG_TZ=configured)
    assert logging_config.LOG_TZ is not None

    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s", datefmt="%Y-%m-%d %H:%M:%S"))
    try:
        with config_overrides_context(LOG_TZ=logging_config.LOG_TZ):
            _apply_timezone([handler])

        record = logging.LogRecord(__name__, logging.INFO, __file__, 1, "timezone check", (), None)
        record.created = datetime(2026, 1, 15, 12, tzinfo=UTC).timestamp()

        assert handler.format(record) == expected_local_time
    finally:
        handler.close()


def test_agent_audit_logger_survives_a_stricter_root_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit records must not be filtered when production sets LOG_LEVEL=ERROR."""
    root_logger = logging.getLogger()
    audit_logger = logging.getLogger(AGENT_AUDIT_LOGGER_NAME)
    monkeypatch.setattr(root_logger, "level", logging.ERROR)
    monkeypatch.setattr(audit_logger, "level", logging.NOTSET)
    monkeypatch.setattr(audit_logger, "propagate", True)

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture()
    root_logger.addHandler(handler)
    try:
        _configure_agent_audit_logger()
        audit_logger.info("audit probe")
    finally:
        root_logger.removeHandler(handler)

    assert audit_logger.level == logging.INFO
    assert [record.getMessage() for record in records] == ["audit probe"]
