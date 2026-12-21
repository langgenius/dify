"""Read what the steps of a draft sign in with: connected accounts, and API keys typed into HTTP steps."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any, Final, override

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from graphon.enums import BuiltinNodeTypes
from machinery.context import RequestContext
from models.provider_ids import GenericProviderID, ToolProviderID, TriggerProviderID
from models.tools import BuiltinToolProvider
from models.trigger import TriggerSubscription
from repositories.app.console_repository import require_console_app
from services.app.package_folder_rules import SavedSignIns, StepAccount, StepSignIns
from services.workflow.http_keys import typed_key
from services.workflow.kept_values import step_identity
from services.workflow.step_accounts import STEP_ACCOUNT_KEYS
from services.workflow_service import WorkflowService

_SHORT_ID_LENGTH: Final = 8


type _AccountRows = Select[tuple[str, str, str]]


def _tool_accounts(workspace_id: str, account_ids: Collection[str]) -> _AccountRows:
    return select(BuiltinToolProvider.id, BuiltinToolProvider.name, BuiltinToolProvider.provider).where(
        BuiltinToolProvider.tenant_id == workspace_id, BuiltinToolProvider.id.in_(account_ids)
    )


def _trigger_accounts(workspace_id: str, account_ids: Collection[str]) -> _AccountRows:
    return select(TriggerSubscription.id, TriggerSubscription.name, TriggerSubscription.provider_id).where(
        TriggerSubscription.tenant_id == workspace_id, TriggerSubscription.id.in_(account_ids)
    )


@dataclass(frozen=True)
class _Accounts:
    """How to find the id, name and provider of the accounts one step type uses."""

    rows: Callable[[str, Collection[str]], _AccountRows]
    provider_id: type[GenericProviderID]

    def same_provider(self, first: object, second: object) -> bool:
        """Whether both name one provider, in any spelling; an id that names none matches nothing."""
        try:
            return str(self.provider_id(str(first or ""))) == str(self.provider_id(str(second or "")))
        except (ValueError, NotFound):
            return False


_ACCOUNTS: Final[Mapping[str, _Accounts]] = {
    BuiltinNodeTypes.TOOL: _Accounts(_tool_accounts, ToolProviderID),
    TRIGGER_PLUGIN_NODE_TYPE: _Accounts(_trigger_accounts, TriggerProviderID),
}


class StepSignInRepository(StepSignIns):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def saved(self, context: RequestContext, app_id: str) -> SavedSignIns:
        """Postcondition: a step's account is one of its own provider. A step whose account was deleted, or that
        names some other record, has none to show or to lose.
        """
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            draft = WorkflowService.get_draft_workflow(app, session=session)
            nodes: list[dict[str, Any]] = draft.graph_dict.get("nodes", []) if draft else []
            steps = {str(node["id"]): node["data"] for node in nodes}
            accounts = {
                step_id: account
                for step_type in STEP_ACCOUNT_KEYS
                for step_id, account in self._accounts(session, context.active_workspace_id, step_type, steps).items()
            }
        return SavedSignIns(
            accounts=accounts,
            typed_keys={step_id: key for step_id, data in steps.items() if (key := typed_key(data))},
        )

    @staticmethod
    def _accounts(
        session: Session, workspace_id: str, step_type: str, steps: Mapping[str, Mapping[str, Any]]
    ) -> dict[str, StepAccount]:
        kind, id_key = _ACCOUNTS[step_type], STEP_ACCOUNT_KEYS[step_type]
        used = {step_id: data for step_id, data in steps.items() if data.get("type") == step_type and data.get(id_key)}
        if not used:
            return {}
        rows = session.execute(kind.rows(workspace_id, {data[id_key] for data in used.values()}))
        found = {account_id: (name, provider) for account_id, name, provider in rows}
        return {
            step_id: StepAccount(
                name=found[data[id_key]][0], short_id=data[id_key][-_SHORT_ID_LENGTH:], identity=step_identity(data)
            )
            for step_id, data in used.items()
            if data[id_key] in found and kind.same_provider(found[data[id_key]][1], data.get("provider_id"))
        }
