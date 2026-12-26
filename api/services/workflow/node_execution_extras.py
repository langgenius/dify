"""Provider-specific presentation data for persisted workflow executions."""

from typing import TypedDict

from pydantic import BaseModel
from sqlalchemy.orm import Session

from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from core.tools.entities.tool_entities import EmojiIconDict, ToolProviderType
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey
from models.workflow import WorkflowNodeExecutionModel


class NodeExecutionExtras(TypedDict, total=False):
    icon: str | EmojiIconDict | None
    workflow_tool: bool


class _ToolInfo(BaseModel):
    provider_type: ToolProviderType
    provider_id: str


class _DatasourceInfo(BaseModel):
    icon: str | EmojiIconDict | None = None


class _TriggerInfo(BaseModel):
    provider_id: str | None = None


def node_execution_extras(
    execution: WorkflowNodeExecutionModel, *, session: Session | None = None
) -> NodeExecutionExtras:
    """Resolve icons from persisted metadata, returning no extras for unrelated nodes.

    Provider failures propagate to the caller assembling the execution response.
    """
    from core.plugin.impl.trigger import PluginTriggerClient
    from core.tools.tool_manager import ToolManager
    from models.provider_ids import TriggerProviderID
    from models.utils.trigger_endpoint import generate_trigger_plugin_icon_url

    extras: NodeExecutionExtras = {}
    execution_metadata = execution.execution_metadata_dict
    if execution_metadata:
        if execution.node_type == BuiltinNodeTypes.TOOL and "tool_info" in execution_metadata:
            tool_info = _ToolInfo.model_validate(execution_metadata["tool_info"])
            provider_type = tool_info.provider_type
            if provider_type == ToolProviderType.WORKFLOW:
                extras["workflow_tool"] = True
            extras["icon"] = ToolManager.get_tool_icon(
                tenant_id=execution.tenant_id,
                provider_type=provider_type,
                provider_id=tool_info.provider_id,
                session=session,
            )
        elif execution.node_type == BuiltinNodeTypes.DATASOURCE and "datasource_info" in execution_metadata:
            datasource_info = _DatasourceInfo.model_validate(execution_metadata["datasource_info"])
            extras["icon"] = datasource_info.icon
        elif (
            execution.node_type == TRIGGER_PLUGIN_NODE_TYPE
            and WorkflowNodeExecutionMetadataKey.TRIGGER_INFO in execution_metadata
        ):
            trigger_info = _TriggerInfo.model_validate(
                execution_metadata[WorkflowNodeExecutionMetadataKey.TRIGGER_INFO] or {}
            )
            provider_id = trigger_info.provider_id
            if provider_id:
                provider = PluginTriggerClient().fetch_trigger_provider(
                    execution.tenant_id, TriggerProviderID(provider_id)
                )
                extras["icon"] = generate_trigger_plugin_icon_url(
                    execution.tenant_id, provider.declaration.identity.icon
                )
    return extras
