"""Compatibility with the pre-External Agent schema on the gray log deletion image."""

from collections.abc import Sequence

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, load_only

from models import App, AppMode
from models.agent import Agent, AgentScope
from models.base import TypeBase
from models.enums import AppStatus
from repositories.external_agents.upload_file_references import get_referenced_upload_file_ids
from services.entities.upload_file import UploadFileReferenceCandidate

# Migration c3025byoa1124 introduces these tables together. Skipping individual
# missing owners could allow deletion of an upload with an outstanding lease.
_EXTERNAL_AGENT_TABLES = frozenset(
    name
    for name in TypeBase.metadata.tables
    if name.startswith("external_agent_") or name == "external_workflow_budgets"
)
_CACHE_KEY = "gray_log_deletion_external_agent_schema"


def external_agent_tables_available(session: Session) -> bool:
    """Skip only a wholly absent migration and cache the result for this transaction."""
    connection = session.connection()
    transaction = connection.get_transaction()
    cached = session.info.get(_CACHE_KEY)
    if cached is not None and cached[0] is transaction:
        return cached[1]

    missing = _EXTERNAL_AGENT_TABLES.difference(inspect(connection).get_table_names())
    if missing and missing != _EXTERNAL_AGENT_TABLES:
        raise RuntimeError(f"Incomplete External Agent schema, missing tables: {', '.join(sorted(missing))}")
    session.info[_CACHE_KEY] = (transaction, not missing)
    return not missing


def get_log_deletion_external_agent_file_reference_ids(
    session: Session, *, tenant_id: str, candidates: Sequence[UploadFileReferenceCandidate]
) -> set[str]:
    """Preserve the normal tenant-scoped lease check when the migration is installed."""
    if not external_agent_tables_available(session):
        return set()
    return get_referenced_upload_file_ids(session, tenant_id=tenant_id, candidates=candidates)


def find_gray_app(session: Session, *, workspace_id: str, app_id: str) -> App | None:
    """Match console visibility without loading newer Agent columns on the previous release."""
    hidden_agent = (
        select(Agent.id)
        .where(
            Agent.tenant_id == workspace_id,
            Agent.backing_app_id == app_id,
            Agent.scope == AgentScope.WORKFLOW_ONLY,
        )
        .exists()
    )
    return session.scalar(
        select(App)
        .options(load_only(App.id, App.tenant_id, App.mode, App.workflow_id))
        .where(
            App.id == app_id,
            App.tenant_id == workspace_id,
            App.status == AppStatus.NORMAL,
            (App.mode != AppMode.AGENT) | ~hidden_agent,
        )
    )
