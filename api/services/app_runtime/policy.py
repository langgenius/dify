"""Build the shared RuntimePolicy from available host adapters in one place."""

from ._host_contracts import RuntimePolicy


def runtime_policy_from_config(
    *,
    has_stream_tool: bool = True,
    has_retrieve: bool = True,
    has_sandbox: bool = True,
    has_http: bool = True,
    has_human_input: bool = True,
    has_agent_v2: bool = True,
) -> RuntimePolicy:
    """Resolve one admission policy shared across backend selection, publication loading, and RuntimeHost."""
    return RuntimePolicy(
        allow_tools=has_stream_tool,
        allow_workflow_tools=True,
        allow_uploads=True,
        read_only_tools=frozenset(),
        allow_knowledge=has_retrieve,
        allow_human_input=has_human_input,
        allow_sandbox=has_sandbox,
        allow_http=has_http,
        allow_agent_v2=has_agent_v2,
    )
