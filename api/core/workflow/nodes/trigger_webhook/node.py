from typing import Any

from dify_runner_core.nodes.trigger_webhook.node import TriggerWebhookNode as RunnerWebhookNode
from dify_runner_core.nodes.trigger_webhook.node import (
    WebhookFileDict,
    WebhookFilePayload,
    WebhookFileValue,
    WebhookNodeConfig,
    WebhookNodeDefaultConfig,
    _webhook_file_record_id,
    parse_webhook_file,
)


class TriggerWebhookNode(RunnerWebhookNode):
    """Preserve the legacy constructor while binding Dify's file access implementation."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Use the same trusted execution context as Graphon for upload references."""
        from core.workflow.node_runtime import DifyFileReferenceFactory

        if "file_reference_factory" not in kwargs:
            kwargs["file_reference_factory"] = DifyFileReferenceFactory(kwargs["init_params"].run_context)
        super().__init__(*args, **kwargs)


__all__ = [
    "TriggerWebhookNode",
    "WebhookFileDict",
    "WebhookFilePayload",
    "WebhookFileValue",
    "WebhookNodeConfig",
    "WebhookNodeDefaultConfig",
    "_webhook_file_record_id",
    "parse_webhook_file",
]
