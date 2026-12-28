"""Stored native child message ownership shared by terminal writes and log reads."""

from pydantic import BaseModel, ConfigDict


class NativeCallAssociation(BaseModel):
    """Identify the exact admitted child and execution. Old records may have no pinned snapshot."""

    model_config = ConfigDict(frozen=True, strict=True)

    call_id: str
    context_id: str
    root_run_id: str
    parent_run_id: str
    snapshot_id: str | None
    native_run_id: str


class NativeTerminalMetadata(BaseModel):
    """Legacy associations without a fingerprint are readable but never authorize terminal replay."""

    model_config = ConfigDict(frozen=True, strict=True)

    agent_call: NativeCallAssociation
    native_terminal_fingerprint: str | None = None
