"""Trigger credential verification payload contracts."""

from controllers.console.workspace.trigger_providers import TriggerSubscriptionBuilderVerifyPayload


def test_builder_verify_payload_allows_credentials_to_be_omitted() -> None:
    payload = TriggerSubscriptionBuilderVerifyPayload.model_validate({})

    assert payload.credentials is None
