import json

import pytest
from pytest_mock import MockerFixture

from core.plugin.impl import exc as exc_module
from core.plugin.impl.exc import (
    PluginDaemonError,
    PluginDaemonUnavailableError,
    PluginInvokeError,
    is_plugin_runtime_unavailable,
    plugin_daemon_unavailable_error,
)
from graphon.model_runtime.errors.invoke import InvokeError


class TestPluginImplExceptions:
    def test_plugin_daemon_error_str_contains_request_id(self, mocker: MockerFixture) -> None:
        mocker.patch("core.plugin.impl.exc.get_request_id", return_value="req-123")
        error = PluginDaemonError("bad")

        assert str(error) == "req_id: req-123 PluginDaemonError: bad"

    def test_plugin_invoke_error_with_json_payload(self) -> None:
        err = PluginInvokeError(json.dumps({"error_type": "RateLimit", "message": "too many"}))

        assert err.get_error_type() == "RateLimit"
        assert err.get_error_message() == "too many"
        friendly = err.to_user_friendly_error("test-plugin")
        assert "test-plugin" in friendly
        assert "RateLimit" in friendly
        assert "too many" in friendly

    def test_plugin_invoke_error_invalid_json_and_fallback(self, mocker: MockerFixture) -> None:
        err = PluginInvokeError("plain text")

        assert err._get_error_object() == {}
        assert err.get_error_type() == "unknown"
        assert err.get_error_message() == "unknown"

        mocker.patch.object(PluginInvokeError, "_get_error_object", side_effect=RuntimeError("boom"))
        err2 = PluginInvokeError("plain text")
        assert err2.get_error_message() == "plain text"

    def test_plugin_invoke_error_get_error_object_handles_adapter_exception(self, mocker: MockerFixture) -> None:
        adapter = mocker.patch.object(exc_module, "TypeAdapter")
        adapter.return_value.validate_json.side_effect = RuntimeError("invalid")

        err = PluginInvokeError("not-json")

        assert err._get_error_object() == {}


class TestPluginRuntimeUnavailableClassification:
    @pytest.mark.parametrize(
        "message",
        [
            "no available node, plugin runtime not found",
            "Request to Plugin Daemon Service failed",
        ],
    )
    def test_runtime_outage_messages_are_unavailable(self, message: str) -> None:
        assert is_plugin_runtime_unavailable(message) is True

    def test_missing_plugin_installation_is_not_unavailable(self) -> None:
        assert is_plugin_runtime_unavailable("plugin not found") is False

    def test_invalid_parameter_message_is_not_unavailable(self) -> None:
        assert is_plugin_runtime_unavailable("Missing required parameter") is False

    def test_unavailable_error_is_not_a_value_error(self) -> None:
        err = PluginDaemonUnavailableError("no available node, plugin runtime not found")
        assert not isinstance(err, ValueError)

    def test_unavailable_error_is_recovered_from_invoke_wrapper(self) -> None:
        unavailable = PluginDaemonUnavailableError("Request to Plugin Daemon Service failed")
        wrapped = InvokeError(f"[OpenAI] Error: {unavailable}")
        wrapped.__cause__ = unavailable

        assert plugin_daemon_unavailable_error(wrapped) is unavailable
        assert plugin_daemon_unavailable_error(unavailable) is unavailable
        assert plugin_daemon_unavailable_error(ValueError("invalid")) is None
