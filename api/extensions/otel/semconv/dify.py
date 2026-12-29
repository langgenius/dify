"""Dify-specific semantic convention definitions."""


class DifySpanAttributes:
    """Attribute names for Dify-specific spans."""

    REQUEST_ID = "dify.request_id"
    """Platform request identifier, independent of the trace sampling decision."""

    USER_ID = "dify.user_id"
    """Resolved internal user identifier."""

    WORKFLOW_RUN_ID = "dify.workflow_run_id"
    """Execution identifier, distinct from the workflow definition."""

    APP_ID = "dify.app_id"
    """Application identifier."""

    TENANT_ID = "dify.tenant_id"
    """Tenant identifier."""

    USER_TYPE = "dify.user_type"
    """Admitted principal type: account, enduser or service."""

    STREAMING = "dify.streaming"
    """Whether streaming response is enabled."""

    WORKFLOW_ID = "dify.workflow_id"
    """Workflow identifier."""

    NODE_ID = "dify.node_id"
    NODE_EXECUTION_ID = "dify.node_execution_id"
    NODE_ATTEMPT_ID = "dify.node_attempt_id"
    CALLER_WORKFLOW_ID = "dify.caller_workflow_id"
    CALLER_NODE_EXECUTION_ID = "dify.caller_node_execution_id"
    INVOCATION_ID = "dify.invocation_id"
    PARENT_INVOCATION_ID = "dify.parent_invocation_id"
    CALLBACK_ATTEMPT_ID = "dify.callback_attempt_id"
    ERROR_CLASS = "dify.error_class"

    WORKFLOW_ABORT_REASON = "dify.workflow.abort.reason"
    """Reason recorded when a workflow run is aborted."""

    INVOKE_FROM = "dify.invoke_from"
    """Invocation source, e.g. SERVICE_API, WEB_APP, DEBUGGER."""

    INVOKED_BY = "dify.invoked_by"
    """Invoked by, e.g. end_user, account, user."""

    USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
    """Number of input tokens (prompt tokens) used."""

    USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
    """Number of output tokens (completion tokens) generated."""

    USAGE_TOTAL_TOKENS = "gen_ai.usage.total_tokens"
    """Total number of tokens used."""
