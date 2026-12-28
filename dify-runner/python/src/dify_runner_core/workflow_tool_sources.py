"""Discover Workflow Tool dependencies without importing host repositories."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, Protocol


class WorkflowToolSource(Protocol):
    """Only the admitted graph and its identities cross into frame scheduling."""

    @property
    def app_id(self) -> str: ...

    @property
    def workflow_id(self) -> str: ...

    @property
    def graph_config(self) -> Mapping[str, Any]: ...


def discover_sources[S: WorkflowToolSource](
    root: Mapping[str, Any],
    *,
    pinned: Sequence[S],
    resolve: Callable[[tuple[str, ...]], Sequence[S]] | None,
    allow_human_input: bool,
) -> Iterator[S]:
    """Visit each provider once, even for cycles or aliases pointing to one graph.

    Supply already-authorized sources and a scoped batch resolver for fresh runs.
    With no resolver, validate only the supplied snapshot, including an empty one.
    Yield all provider bindings; inspect each distinct child graph once. A forbidden
    form aborts materialization before the caller can start the engine.
    """
    visited: set[str] = set()
    known = {source.workflow_id for source in pinned}
    pending = [root, *(source.graph_config for source in pinned)]
    while pending:
        providers: set[str] = set()
        for graph in pending:
            for node in graph.get("nodes", []):
                data = node.get("data", {})
                if not allow_human_input and data.get("type") == "human-input":
                    raise ValueError(
                        "Human Input nodes are not supported in this execution context."
                    )
                if (
                    data.get("type") == "tool"
                    and data.get("provider_type") == "workflow"
                ):
                    provider = data.get("provider_id")
                    if isinstance(provider, str) and provider not in visited:
                        providers.add(provider)
        if resolve is None or not providers:
            return
        visited.update(providers)
        pending = []
        for source in resolve(tuple(sorted(providers))):
            if source.workflow_id not in known:
                known.add(source.workflow_id)
                pending.append(source.graph_config)
            yield source
