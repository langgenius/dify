"""DSL import use cases shared by account and delegated enterprise callers."""

from typing import Final, Protocol

from machinery.context import RequestContext
from services.app.editor_notices import EditorNotices
from services.entities.account_entities import AccountSnapshot
from services.entities.dsl_entities import AppImportParams, CheckDependenciesResult, Import, ImportStatus

_SAVED: Final = frozenset({ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS})


class ImportAccounts(Protocol):
    def find_by_email(self, email: str) -> AccountSnapshot | None: ...


class AppDefinitionImports(Protocol):
    def import_dsl(
        self, context: RequestContext, params: AppImportParams, *, preserve_agent_bindings: bool = False
    ) -> Import: ...

    def confirm_definition(self, context: RequestContext, import_id: str) -> Import: ...

    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult: ...


class AppImportService:
    def __init__(
        self, *, accounts: ImportAccounts, definitions: AppDefinitionImports, open_editors: EditorNotices
    ) -> None:
        self._accounts = accounts
        self._definitions = definitions
        self._open_editors = open_editors

    def import_app(
        self, context: RequestContext, params: AppImportParams, *, preserve_agent_bindings: bool = False
    ) -> Import:
        return self._told(
            self._definitions.import_dsl(context, params, preserve_agent_bindings=preserve_agent_bindings)
        )

    def import_as_creator(
        self,
        *,
        workspace_id: str,
        creator_email: str,
        params: AppImportParams,
        request_id: str,
        trace_id: str | None,
    ) -> Import | None:
        account = self._accounts.find_by_email(creator_email)
        if account is None or account.status != "active" or account.email != creator_email:
            return None
        context = RequestContext(request_id, trace_id, account.id, workspace_id)
        return self.import_app(context, params)

    def confirm_import(self, context: RequestContext, import_id: str) -> Import:
        return self._told(self._definitions.confirm_definition(context, import_id))

    def _told(self, result: Import) -> Import:
        if result.app_id is not None and result.status in _SAVED:
            self._open_editors.draft_imported(result.app_id)
        return result

    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult:
        return self._definitions.check_dependencies(context, app_id)
