import logging
from unittest.mock import MagicMock

import pytest

from events.event_handlers import queue_default_plugin_install_when_tenant_created as handler_module
from models.account import Tenant
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_tenant


def _tenant() -> Tenant:
    return make_tenant(name="Test tenant")


def test_handle_does_not_fail_tenant_creation_when_queue_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    apply_config_overrides(monkeypatch, NEW_USER_DEFAULT_PLUGIN_IDS="langgenius/openai")
    monkeypatch.setattr(
        handler_module.install_default_plugins_task,
        "delay",
        MagicMock(side_effect=ConnectionError("broker unavailable")),
    )

    with caplog.at_level(logging.ERROR, logger=handler_module.logger.name):
        handler_module.handle(_tenant())

    assert "Failed to queue default plugin installation for tenant tenant-1" in caplog.text
