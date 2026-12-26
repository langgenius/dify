from dataclasses import dataclass, field

import pytest

from machinery.context import RequestContext
from services.app.import_service import AppImportService
from services.entities.account_entities import AccountSnapshot
from services.entities.dsl_entities import AppImportParams, CheckDependenciesResult, Import, ImportStatus

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_PARAMS = AppImportParams(mode="yaml-content", yaml_content="app: {}", app_id="app-1")


@dataclass
class _Imports:
    """An app that is imported at once, and a pending import that is confirmed later."""

    told: list[str] = field(default_factory=list)
    status: ImportStatus = ImportStatus.COMPLETED

    def find_by_email(self, email: str) -> AccountSnapshot | None:
        raise AssertionError(email)

    def import_dsl(
        self, context: RequestContext, params: AppImportParams, *, preserve_agent_bindings: bool = False
    ) -> Import:
        del context, preserve_agent_bindings
        assert self.told == [], "the pages are told after the save"
        return Import(id="import-1", status=self.status, app_id=params.app_id)

    def confirm_definition(self, context: RequestContext, import_id: str) -> Import:
        del context
        return Import(id=import_id, status=ImportStatus.COMPLETED, app_id="app-2")

    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult:
        raise AssertionError(context, app_id)

    def draft_imported(self, app_id: str) -> None:
        self.told.append(app_id)


def test_open_pages_are_told_about_a_direct_and_a_confirmed_import() -> None:
    imports = _Imports()
    service = AppImportService(accounts=imports, definitions=imports, open_editors=imports)

    service.import_app(_CONTEXT, _PARAMS)
    service.confirm_import(_CONTEXT, "import-2")

    assert imports.told == ["app-1", "app-2"]


@pytest.mark.parametrize("status", [ImportStatus.PENDING, ImportStatus.FAILED])
def test_open_pages_are_not_told_about_an_import_that_saved_nothing(status: ImportStatus) -> None:
    imports = _Imports(status=status)

    AppImportService(accounts=imports, definitions=imports, open_editors=imports).import_app(_CONTEXT, _PARAMS)

    assert imports.told == []
