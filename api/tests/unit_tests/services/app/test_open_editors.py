from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.workflow import Workflow, WorkflowType
from repositories.app.open_editor_repository import SQLAlchemyDraftStamps
from services.app.editor_notice_gateway import EditorNoticeGateway
from services.app.import_service import AppImportService
from services.app.open_editors import DraftStamp
from services.entities.dsl_entities import AppImportParams, CheckDependenciesResult, Import, ImportStatus
from services.errors.app import DraftChangedError
from tests.helpers.unit.open_editors import EditorWorld

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_APP = "app-1"
_OLD = DraftStamp(graph_hash="old", updated_at=datetime(2026, 1, 1))
_NEW_GRAPH = DraftStamp(graph_hash="new", updated_at=datetime(2026, 1, 2))
_NEW_SETTINGS = DraftStamp(graph_hash="old", updated_at=datetime(2026, 1, 2))


@pytest.fixture(params=[{}, {_APP: "first"}], ids=["never imported", "imported before"])
def world(request: pytest.FixtureRequest) -> EditorWorld:
    return EditorWorld(draft=_OLD, ids=dict(request.param))


def test_a_new_graph_gets_a_new_id_and_the_pages_are_told_once(world: EditorWorld) -> None:
    before = world.get(_APP)
    with world.service().importing(_CONTEXT, _APP):
        seen_while_saving = world.get(_APP)
        world.draft = _NEW_GRAPH

    assert len({before, seen_while_saving, world.get(_APP)}) == 3
    assert world.notices == [(_APP, "draft_replaced")]


@pytest.mark.parametrize(
    ("saved", "notices"),
    [(_NEW_SETTINGS, [(_APP, "settings_changed")]), (_OLD, [])],
    ids=["settings only", "nothing saved"],
)
def test_an_import_with_the_same_graph_keeps_the_id(
    world: EditorWorld, saved: DraftStamp, notices: list[tuple[str, str]]
) -> None:
    before = world.get(_APP)
    with world.service().importing(_CONTEXT, _APP):
        world.draft = saved

    assert world.get(_APP) == before
    assert world.notices == notices


def test_a_save_from_the_canvas_that_stops_the_import_is_no_replacement(world: EditorWorld) -> None:
    before = world.get(_APP)
    with pytest.raises(DraftChangedError), world.service().importing(_CONTEXT, _APP):
        world.draft = _NEW_GRAPH
        raise DraftChangedError()

    assert world.get(_APP) == before
    assert world.notices == []


def test_an_import_that_broke_off_leaves_an_id_no_page_holds(world: EditorWorld) -> None:
    before = world.get(_APP)
    with pytest.raises(OSError), world.service().importing(_CONTEXT, _APP):
        raise OSError

    assert world.get(_APP) not in (None, before)


def test_an_import_stands_when_the_pages_cannot_be_told(world: EditorWorld) -> None:
    class Unreadable(EditorWorld):
        @override
        def find(self, *, workspace_id: str, app_id: str) -> DraftStamp | None:
            if self.draft is _NEW_GRAPH:
                raise OSError
            return super().find(workspace_id=workspace_id, app_id=app_id)

    unreadable = Unreadable(draft=_OLD)
    with unreadable.service().importing(_CONTEXT, _APP):
        unreadable.draft = _NEW_GRAPH

    assert unreadable.get(_APP) is not None


class _Definitions:
    def __init__(self, world: EditorWorld, result: Import) -> None:
        self._world = world
        self._result = result

    def import_dsl(
        self, context: RequestContext, params: AppImportParams, *, preserve_agent_bindings: bool = False
    ) -> Import:
        del context, params, preserve_agent_bindings
        return self._save()

    def confirm_definition(self, context: RequestContext, import_id: str) -> Import:
        del context, import_id
        return self._save()

    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult:
        raise AssertionError("not asked for")

    def _save(self) -> Import:
        if self._result.status is ImportStatus.COMPLETED:
            self._world.draft = _NEW_GRAPH
        return self._result


class _NoAccounts:
    def find_by_email(self, email: str) -> None:
        raise AssertionError(email)


def _imports(world: EditorWorld, status: ImportStatus) -> AppImportService:
    result = Import(id="import-1", status=status, app_id=_APP)
    return AppImportService(
        accounts=_NoAccounts(), definitions=_Definitions(world, result), open_editors=world.service()
    )


@pytest.mark.parametrize(
    ("status", "notices"),
    [(ImportStatus.COMPLETED, [(_APP, "draft_replaced")]), (ImportStatus.FAILED, [])],
)
def test_a_dsl_import_over_an_app_and_its_confirmation_tell_the_pages(
    status: ImportStatus, notices: list[tuple[str, str]]
) -> None:
    over_app = AppImportParams(mode="yaml-content", yaml_content="kind: app", app_id=_APP)
    imported, confirmed = EditorWorld(draft=_OLD), EditorWorld(draft=_OLD)

    _imports(imported, status).import_app(_CONTEXT, over_app)
    _imports(confirmed, status).confirm_import(_CONTEXT, "import-1")

    assert imported.notices == confirmed.notices == notices


def test_a_new_app_has_no_open_pages() -> None:
    world = EditorWorld()
    _imports(world, ImportStatus.COMPLETED).import_app(
        _CONTEXT, AppImportParams(mode="yaml-content", yaml_content="kind: app")
    )

    assert (world.ids, world.notices) == ({}, [])


def test_the_notices_go_to_the_room_of_the_app() -> None:
    sent: list[tuple[str, object, object, str]] = []

    def emit(event: str, data: Mapping[str, object], *, room: str) -> None:
        sent.append((event, data["type"], data["data"], room))

    notices = EditorNoticeGateway(emit=emit)
    notices.draft_replaced(_APP, "second")
    notices.settings_changed(_APP)

    assert sent == [
        ("collaboration_update", "draft_replaced", {"replacementId": "second"}, _APP),
        ("collaboration_update", "vars_and_features_update", {}, _APP),
    ]


def test_the_stamp_follows_the_graph_and_the_time_of_the_draft(sqlite_session_factory: sessionmaker[Session]) -> None:
    draft = Workflow(
        tenant_id="workspace-1",
        app_id=_APP,
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph='{"nodes": []}',
        _features="{}",
        created_by="account-1",
    )
    draft.environment_variables = []
    draft.conversation_variables = []
    draft.updated_at = datetime(2026, 1, 1)
    with sqlite_session_factory() as session:
        session.add(draft)
        session.commit()
        expected = DraftStamp(graph_hash=draft.unique_hash, updated_at=datetime(2026, 1, 1))
    stamps = SQLAlchemyDraftStamps(session_factory=sqlite_session_factory)

    assert stamps.find(workspace_id="workspace-1", app_id=_APP) == expected
    assert stamps.find(workspace_id="workspace-2", app_id=_APP) is None
