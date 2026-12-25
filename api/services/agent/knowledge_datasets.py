from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from libs.uuid_utils import canonical_uuid_strings
from models.agent_config_entities import AgentSoulConfig
from repositories.knowledge.datasets.dataset_read_repository import list_datasets_by_ids


def get_tenant_knowledge_dataset_rows(*, session: Session, tenant_id: str, dataset_ids: list[str]) -> dict[str, Any]:
    """Return tenant-scoped dataset rows for normalized knowledge dataset ids.

    Knowledge ids come from user-editable config. Malformed ids can never match
    a dataset row, so they are treated as missing instead of breaking the
    UUID-typed dataset lookup.
    """
    valid_ids = canonical_uuid_strings(dataset_ids)
    if not valid_ids:
        return {}

    rows, _ = list_datasets_by_ids(session, tenant_id=tenant_id, dataset_ids=valid_ids)
    return {str(row.id): row for row in rows}


def list_missing_tenant_knowledge_dataset_ids(
    *, session: Session, tenant_id: str, agent_soul: AgentSoulConfig | None
) -> list[str]:
    """Return normalized knowledge dataset ids missing from the tenant scope."""
    if agent_soul is None:
        return []

    dataset_ids = agent_soul.knowledge.dataset_ids()
    if not dataset_ids:
        return []

    rows = get_tenant_knowledge_dataset_rows(session=session, tenant_id=tenant_id, dataset_ids=dataset_ids)
    return [dataset_id for dataset_id in dataset_ids if dataset_id not in rows]
