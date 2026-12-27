from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig


def workflow_execution_context() -> DifyExecutionContextLayerConfig:
    """Build a fresh service API workflow context for each server test."""
    return DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        agent_mode="workflow_run",
        invoke_from="service-api",
    )
