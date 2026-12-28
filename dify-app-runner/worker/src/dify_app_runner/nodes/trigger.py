from typing import Any

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import NodeExecutionType, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from pydantic import BaseModel


class ScheduleNode(Node[BaseNodeData]):
    node_type = "trigger-schedule"
    execution_type = NodeExecutionType.ROOT

    @classmethod
    def version(cls) -> str:
        return "1"

    def _run(self) -> NodeRunResult:
        pool = self.runtime_state.variable_pool
        values = dict(pool.get_by_prefix(self.id))
        values.update({f"sys.{name}": value for name, value in pool.get_by_prefix("sys").items()})
        return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs=values, outputs=values)


class PluginNode(ScheduleNode):
    node_type = "trigger-plugin"

    def _run(self) -> NodeRunResult:
        result = super()._run()
        result.metadata = {
            WorkflowNodeExecutionMetadataKey.TRIGGER_INFO: {
                key: self.node_data.get(key) for key in ("provider_id", "event_name", "plugin_unique_identifier")
            }
        }
        return result


class WebhookField(BaseModel):
    name: str
    type: str = "string"


class WebhookData(BaseNodeData):
    headers: tuple[WebhookField, ...] = ()
    params: tuple[WebhookField, ...] = ()
    body: tuple[WebhookField, ...] = ()
    content_type: str = "application/json"


class WebhookPayload(BaseModel):
    headers: dict[str, str] = {}
    query_params: dict[str, Any] = {}
    body: dict[str, Any] = {}


class WebhookNode(Node[WebhookData]):
    node_type = "trigger-webhook"
    execution_type = NodeExecutionType.ROOT

    @classmethod
    def version(cls) -> str:
        return "1"

    def _run(self) -> NodeRunResult:
        pool = self.runtime_state.variable_pool
        inputs = dict(pool.get_by_prefix(self.id))
        raw = inputs.get("webhook_data", {})
        data = self.node_data
        if (
            not isinstance(raw, dict)
            or data.content_type == "application/octet-stream"
            or any(field.type == "file" for field in data.body)
        ):
            return NodeRunResult(status=WorkflowNodeExecutionStatus.FAILED, error="Unsupported webhook payload")
        payload = WebhookPayload.model_validate(raw)
        headers = {name.lower().replace("-", "_"): value for name, value in payload.headers.items()}
        outputs: dict[str, Any] = {"_webhook_raw": raw}
        for field in data.headers:
            name = field.name.replace("-", "_")
            outputs[name] = headers.get(name.lower())
        for field in data.params:
            outputs[field.name] = payload.query_params.get(field.name)
        for field in data.body:
            outputs[field.name] = (
                payload.body.get("raw", "") if data.content_type == "text/plain" else payload.body.get(field.name)
            )
        outputs.update({f"sys.{name}": value for name, value in pool.get_by_prefix("sys").items()})
        return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs=inputs, outputs=outputs)


TRIGGERS = (ScheduleNode, PluginNode, WebhookNode)
