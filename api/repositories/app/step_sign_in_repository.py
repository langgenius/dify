"""Read what the steps of a draft sign in with: connected accounts, and API keys typed into HTTP steps."""

from typing import override

from sqlalchemy.orm import Session, sessionmaker

from domain.workflow.http_keys import typed_key
from machinery.context import RequestContext
from repositories.app.console_repository import require_console_app
from services.app.package_folder_rules import SavedSignIns, StepSignIns
from services.workflow.kept_values import step_identity
from services.workflow.step_accounts import account_of
from services.workflow_service import WorkflowService


class StepSignInRepository(StepSignIns):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def saved(self, context: RequestContext, app_id: str) -> SavedSignIns:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            draft = WorkflowService.get_draft_workflow(app, session=session)
            nodes = draft.graph_dict.get("nodes", []) if draft else []
        steps = {str(node["id"]): node["data"] for node in nodes}
        return SavedSignIns(
            accounts={step_id: step_identity(data) for step_id, data in steps.items() if account_of(data)},
            typed_keys={step_id: key for step_id, data in steps.items() if (key := typed_key(data))},
        )
