"""Persisted standalone attempt boundary, shared by pause writers and event readers."""

from pydantic import Field

from core.app.layers.pause_state_persist_layer import WorkflowResumptionContext


class StandaloneCheckpoint(WorkflowResumptionContext):
    """The pause event is the last event covered by this snapshot. Grants stay on the host."""

    last_seq: int
    generation: int
    attempt_id: str = ""
    node_id: str = ""
    form_id: str = ""
    node_ids: list[str] = Field(default_factory=list)
    form_ids: list[str] = Field(default_factory=list)
    paused_node_index: int | None = None
