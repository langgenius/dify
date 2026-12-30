"""Persisted standalone attempt boundary, shared by pause writers and event readers."""

from core.app.layers.pause_state_persist_layer import WorkflowResumptionContext


class StandaloneCheckpoint(WorkflowResumptionContext):
    """The pause event is the last event covered by this snapshot. Grants stay on the host."""

    last_seq: int
    generation: int
    node_id: str = ""
    form_id: str = ""
    paused_node_index: int | None = None
