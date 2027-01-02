from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import FrozenInstanceError

import pytest
from pydantic import JsonValue, ValidationError

from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import CorrelationToken, IMCardEvent, ProviderUserId, SlackCredentials


def _credentials() -> SlackCredentials:
    return SlackCredentials(
        provider=IMProvider.SLACK,
        client_id="client-id",
        client_secret="client-secret",
        signing_secret="signing-secret",
        bot_token="xoxb-test-bot-token",
        app_token="xapp-test-app-token",
    )


def test_resolved_slack_credentials_are_strict_immutable_and_secret_safe() -> None:
    credentials = _credentials()

    assert credentials.provider is IMProvider.SLACK
    assert "client-secret" not in repr(credentials)
    assert "signing-secret" not in repr(credentials)
    assert "xoxb-test-bot-token" not in repr(credentials)
    assert "xapp-test-app-token" not in repr(credentials)

    with pytest.raises(ValidationError):
        SlackCredentials.model_validate({**credentials.model_dump(), "provider": IMProvider.FEISHU})
    pytest.raises(ValidationError, setattr, credentials, "client_id", "changed")


def test_card_event_contract_is_immutable_and_requires_json_inputs() -> None:
    source_inputs: dict[str, JsonValue] = {"nested": {"values": [1, True, None, "text"]}}
    event = IMCardEvent(
        provider_user_id=ProviderUserId("user"),
        action_id="approve",
        inputs=source_inputs,
        correlation_token=CorrelationToken("token"),
    )

    source_inputs["nested"] = "changed"
    assert event.inputs == {"nested": {"values": [1, True, None, "text"]}}
    pytest.raises(TypeError, operator.setitem, event.inputs, "other", "value")
    pytest.raises(TypeError, operator.delitem, event.inputs, "nested")
    pytest.raises(FrozenInstanceError, setattr, event, "action_id", "changed")
    with pytest.raises(ValueError, match="card event action identifier must not be empty"):
        IMCardEvent(ProviderUserId("user"), "", {}, CorrelationToken("token"))
    # Model an untyped caller to retain the runtime rejection beyond static guarantees.
    event_constructor: Callable[..., IMCardEvent] = IMCardEvent
    with pytest.raises(TypeError):
        event_constructor(ProviderUserId("user"), "approve", {"invalid": object()}, CorrelationToken("token"))
