"""Read what the steps of a draft sign in with: connected accounts, and API keys typed into HTTP steps."""

from collections.abc import Collection
from typing import Any, Final, override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.tools import BuiltinToolProvider
from models.trigger import TriggerSubscription
from repositories.app.console_repository import require_console_app
from services.app.package_folder_accounts import STEP_ACCOUNT_KEYS
from services.app.package_folder_rules import SavedSignIns, StepAccount, StepSignIns
from services.workflow.http_keys import typed_key
from services.workflow.kept_values import step_identity
from services.workflow_service import WorkflowService

_SHORT_ID_LENGTH: Final = 8


class StepSignInRepository(StepSignIns):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def saved(self, context: RequestContext, app_id: str) -> SavedSignIns:
        """Postcondition: a step whose account was deleted is left out of the accounts, since it has none to lose."""
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            draft = WorkflowService.get_draft_workflow(app, session=session)
            nodes: list[dict[str, Any]] = draft.graph_dict.get("nodes", []) if draft else []
            used = {
                str(node["id"]): (account_id, node["data"])
                for node in nodes
                if (account_id := node["data"].get(STEP_ACCOUNT_KEYS.get(node["data"].get("type", ""), "")))
            }
            names = self._names(session, context.active_workspace_id, {account_id for account_id, _ in used.values()})
        return SavedSignIns(
            accounts={
                node_id: StepAccount(
                    name=names[account_id], short_id=account_id[-_SHORT_ID_LENGTH:], identity=step_identity(data)
                )
                for node_id, (account_id, data) in used.items()
                if account_id in names
            },
            typed_keys={str(node["id"]): key for node in nodes if (key := typed_key(node["data"]))},
        )

    @staticmethod
    def _names(session: Session, workspace_id: str, account_ids: Collection[str]) -> dict[str, str]:
        if not account_ids:
            return {}
        return {
            account_id: name
            for model in (BuiltinToolProvider, TriggerSubscription)
            for account_id, name in session.execute(
                select(model.id, model.name).where(model.tenant_id == workspace_id, model.id.in_(account_ids))
            )
        }
