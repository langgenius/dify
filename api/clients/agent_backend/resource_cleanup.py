"""Delete retired working resources through the Agent backend SDK."""

from collections.abc import Callable, Generator
from contextlib import contextmanager

from dify_agent.client import Client
from dify_agent.protocol import DestroyExecutionBindingRequest

from services.agent.resource_collection_store import DestroyAgentBinding


class AgentResourceCleanupGateway:
    """Use the configured Workspace and Home Snapshot clients for physical cleanup."""

    def __init__(
        self, *, binding_client_factory: Callable[[], Client], snapshot_client_factory: Callable[[], Client]
    ) -> None:
        """Reuse one binding client per workspace and open a snapshot client on demand."""
        self._binding_client_factory = binding_client_factory
        self._snapshot_client_factory = snapshot_client_factory

    @contextmanager
    def binding_destroyer(self) -> Generator[DestroyAgentBinding]:
        """Yield a destroy operation valid while the binding client is open."""
        with self._binding_client_factory() as client:

            def destroy(*, binding_ref: str, workspace_ref: str | None, destroy_workspace: bool) -> None:
                """Call the backend for the selected binding and optionally its workspace."""
                client.destroy_execution_binding_sync(
                    DestroyExecutionBindingRequest(
                        binding_ref=binding_ref, workspace_ref=workspace_ref, destroy_workspace=destroy_workspace
                    )
                )

            yield destroy

    def delete_home_snapshot(self, snapshot_ref: str) -> None:
        """Delete the backend snapshot and propagate SDK errors to the collector."""
        with self._snapshot_client_factory() as client:
            client.delete_home_snapshot_sync(snapshot_ref)
