"""Read the app name shown in completed log export emails."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.model import App
from repositories.agent.agent_runtime_app import find_runtime_resolvable_agent
from services.retention.log_export_task import LogExportKind


class LogExportEmailRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def read_app_name(self, *, tenant_id: str, app_id: str, export_kind: LogExportKind) -> str:
        """Return the name in the saved task's workspace, or an empty string if unavailable."""
        with self._session_factory() as session:
            if export_kind is LogExportKind.AGENT:
                agent = find_runtime_resolvable_agent(
                    session, tenant_id=tenant_id, agent_id=app_id, include_disabled=True
                )
                return agent.name if agent is not None else ""
            return session.scalar(select(App.name).where(App.id == app_id, App.tenant_id == tenant_id)) or ""
