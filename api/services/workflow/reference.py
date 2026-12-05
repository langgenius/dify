"""Typed resource references for workflow ownership chains."""

from typing import NamedTuple


class WorkflowRef(NamedTuple):
    """Workflow identifiers used to scope downstream resource lookups."""

    tenant_id: str
    owner_id: str
    workflow_id: str
