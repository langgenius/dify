import pytest

from core.workflow.nodes.trigger_webhook.exc import (
    WebhookConfigError,
    WebhookNodeError,
    WebhookNotFoundError,
    WebhookTimeoutError,
)
from graphon.entities.exc import BaseNodeError


@pytest.mark.parametrize(
    ("error_type", "message"),
    [
        (WebhookNodeError, "Test error message"),
        (WebhookTimeoutError, "Webhook request timed out"),
        (WebhookNotFoundError, "Webhook trigger not found"),
        (WebhookConfigError, "Invalid webhook configuration"),
    ],
)
def test_webhook_errors_are_node_errors(error_type: type[WebhookNodeError], message: str) -> None:
    assert issubclass(error_type, WebhookNodeError)

    with pytest.raises(BaseNodeError) as exc_info:
        raise error_type(message)

    assert type(exc_info.value) is error_type
    assert str(exc_info.value) == message
    assert str(error_type()) == ""
