"""Build the shared RuntimePolicy from API feature configuration in one place."""

from configs import dify_config
from services.app_runtime import RuntimePolicy


def runtime_policy_from_config(
    *,
    has_stream_tool: bool = True,
    has_retrieve: bool = True,
    has_sandbox: bool = True,
    has_http: bool = True,
    has_human_input: bool = True,
) -> RuntimePolicy:
    """Resolve one admission policy shared across backend selection, publication loading, and RuntimeHost."""
    return RuntimePolicy(
        allow_tools=dify_config.APP_RUNTIME_WORKFLOW_TOOLS_ENABLED,
        allow_uploads=dify_config.APP_RUNTIME_UPLOADS_ENABLED,
        read_only_tools=dify_config.APP_RUNTIME_READ_ONLY_TOOLS if has_stream_tool else frozenset(),
        allow_knowledge=dify_config.APP_RUNTIME_KNOWLEDGE_ENABLED and has_retrieve,
        allow_human_input=dify_config.APP_RUNTIME_HUMAN_INPUT_ENABLED and has_human_input,
        allow_sandbox=dify_config.APP_RUNTIME_SANDBOX_ENABLED and has_sandbox,
        allow_http=dify_config.APP_RUNTIME_HTTP_ENABLED and has_http,
    )
