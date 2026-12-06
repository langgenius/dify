"""Resolves a chatflow or workflow app and its draft workflow inside the caller's workspace."""

from typing import override

from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.model import AppMode
from repositories.app.console_repository import find_console_app
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from services.app.console_service import ConsoleAppNotFoundError
from services.workflow.draft_variables.contracts import DraftOwner
from services.workflow.draft_variables.owner_use_cases import DraftOwnerReader

_DRAFT_APP_MODES = frozenset({AppMode.ADVANCED_CHAT, AppMode.WORKFLOW})


class SQLAlchemyAppDraftOwners(DraftOwnerReader):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def find(self, context: RequestContext, owner_id: str) -> DraftOwner:
        with self._session_factory() as session:
            app = find_console_app(session, workspace_id=context.active_workspace_id, app_id=owner_id)
            if app is None:
                raise ConsoleAppNotFoundError("App not found.")
            if app.mode not in _DRAFT_APP_MODES:
                supported = {mode.value for mode in _DRAFT_APP_MODES}
                raise ConsoleAppNotFoundError(f"App mode is not in the supported list: {supported}")
            return DraftOwner(
                owner_id=app.id,
                workflow_id=find_draft_workflow_id(session, tenant_id=context.active_workspace_id, owner_id=app.id),
            )
