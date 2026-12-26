"""Unit tests for controllers.web.workflow_events endpoints."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import NotFoundError
from controllers.web.workflow_events import WorkflowEventsApi
from core.app.entities.task_entities import StreamEvent
from core.workflow.human_input_policy import HumanInputSurface
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, AppMode, EndUser
from models.workflow import WorkflowRun, WorkflowType
from tests.helpers.unit.model_factories import make_end_user


@dataclass(frozen=True)
class _SnapshotCall:
    app_mode: AppMode
    workflow_run: WorkflowRun
    tenant_id: str
    app_id: str
    session_maker: sessionmaker[Session]
    human_input_surface: HumanInputSurface
    close_on_pause: bool


def _workflow_app() -> App:
    return App(id="app-1", tenant_id="tenant-1", mode=AppMode.WORKFLOW)


def _end_user() -> EndUser:
    return make_end_user(end_user_id="eu-1", app_id="app-1")


def _workflow_run(
    *,
    app_id: str = "app-1",
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    created_by: str = "eu-1",
    finished_at: datetime | None = None,
    outputs: str = "{}",
    total_tokens: int = 0,
) -> WorkflowRun:
    workflow_run = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id=app_id,
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph='{"nodes": [], "edges": []}',
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED if finished_at else WorkflowExecutionStatus.RUNNING,
        outputs=outputs,
        error=None,
        elapsed_time=0,
        total_tokens=total_tokens,
        total_steps=0,
        created_by_role=created_by_role,
        created_by=created_by,
        finished_at=finished_at,
    )
    workflow_run.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    return workflow_run


@pytest.fixture
def workflow_database(sqlite_session: Session) -> None:
    """Persist an owned run in SQLite backed by the configured session factory."""
    sqlite_session.add(_workflow_run())
    sqlite_session.commit()


# ---------------------------------------------------------------------------
# WorkflowEventsApi
# ---------------------------------------------------------------------------
class TestWorkflowEventsApi:
    def test_workflow_run_not_found(self, app: Flask) -> None:
        with app.test_request_context("/workflow/run-1/events"):
            with pytest.raises(NotFoundError):
                WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

    def test_workflow_run_wrong_app(self, app: Flask, sqlite_session: Session) -> None:
        sqlite_session.add(_workflow_run(app_id="other-app"))
        sqlite_session.commit()

        with app.test_request_context("/workflow/run-1/events"):
            with pytest.raises(NotFoundError):
                WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

    def test_workflow_run_not_created_by_end_user(self, app: Flask, sqlite_session: Session) -> None:
        sqlite_session.add(_workflow_run(created_by_role=CreatorUserRole.ACCOUNT))
        sqlite_session.commit()

        with app.test_request_context("/workflow/run-1/events"):
            with pytest.raises(NotFoundError):
                WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

    def test_workflow_run_wrong_end_user(self, app: Flask, sqlite_session: Session) -> None:
        sqlite_session.add(_workflow_run(created_by="other-user"))
        sqlite_session.commit()

        with app.test_request_context("/workflow/run-1/events"):
            with pytest.raises(NotFoundError):
                WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

    def test_finished_run_returns_sse_response(self, app: Flask, sqlite_session: Session) -> None:
        end_user = _end_user()
        sqlite_session.add_all(
            [
                end_user,
                _workflow_run(
                    finished_at=datetime(2024, 1, 2, tzinfo=UTC),
                    outputs=json.dumps({"answer": "done"}),
                    total_tokens=7,
                ),
            ]
        )
        sqlite_session.commit()

        with app.test_request_context("/workflow/run-1/events"):
            response = WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

        assert response.mimetype == "text/event-stream"
        body = response.get_data(as_text=True).strip()
        assert body.startswith("data: ")
        assert "total_tokens" not in body
        parsed = json.loads(body.removeprefix("data: "))
        assert parsed["event"] == StreamEvent.WORKFLOW_FINISHED.value
        assert parsed["task_id"] == "run-1"
        assert parsed["workflow_run_id"] == "run-1"
        assert parsed["data"]["status"] == WorkflowExecutionStatus.SUCCEEDED.value
        assert parsed["data"]["outputs"] == {"answer": "done"}
        assert parsed["data"]["created_by"] == {"id": "eu-1", "user": "session-1"}
        assert "total_tokens" not in parsed["data"]

    def test_snapshot_stream_can_continue_across_pauses(
        self,
        app: Flask,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        sqlite_session.add(_workflow_run())
        sqlite_session.commit()

        snapshot_calls: list[_SnapshotCall] = []

        def snapshot_builder(
            *,
            app_mode: AppMode,
            workflow_run: WorkflowRun,
            tenant_id: str,
            app_id: str,
            session_maker: sessionmaker[Session],
            human_input_surface: HumanInputSurface,
            close_on_pause: bool,
        ) -> list[dict[str, str]]:
            snapshot_calls.append(
                _SnapshotCall(
                    app_mode=app_mode,
                    workflow_run=workflow_run,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    session_maker=session_maker,
                    human_input_surface=human_input_surface,
                    close_on_pause=close_on_pause,
                )
            )
            return [{"event": "snapshot"}]

        monkeypatch.setattr("controllers.web.workflow_events.build_workflow_event_stream", snapshot_builder)

        with app.test_request_context("/workflow/run-1/events?include_state_snapshot=true&continue_on_pause=true"):
            response = WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"snapshot"}\n\n'
        assert len(snapshot_calls) == 1
        call = snapshot_calls[0]
        assert call.app_mode == AppMode.WORKFLOW
        assert call.workflow_run.id == "run-1"
        assert call.tenant_id == "tenant-1"
        assert call.app_id == "app-1"
        assert call.session_maker is sqlite_session_factory
        assert call.human_input_surface == HumanInputSurface.WEB_APP
        assert call.close_on_pause is False

    @pytest.mark.usefixtures("workflow_database")
    def test_snapshot_stream_restricts_pending_forms_to_web_app_surface(
        self, app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A reconnecting Web App run must not fall back to BACKSTAGE resume tokens."""
        snapshot_calls: list[dict[str, object]] = []

        def snapshot_builder(**kwargs: object) -> list[dict[str, str]]:
            snapshot_calls.append(kwargs)
            return [{"event": "snapshot"}]

        monkeypatch.setattr("controllers.web.workflow_events.build_workflow_event_stream", snapshot_builder)

        with app.test_request_context("/workflow/run-1/events?include_state_snapshot=true"):
            response = WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

        assert response.get_data(as_text=True) == 'data: {"event":"snapshot"}\n\n'
        assert len(snapshot_calls) == 1
        assert snapshot_calls[0]["human_input_surface"] == HumanInputSurface.WEB_APP
        assert snapshot_calls[0]["close_on_pause"] is True

    @pytest.mark.usefixtures("workflow_database")
    def test_non_snapshot_stream_skips_snapshot_builder(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without include_state_snapshot the legacy event path is used unchanged."""
        snapshot_calls: list[dict[str, object]] = []

        def snapshot_builder(**kwargs: object) -> list[dict[str, str]]:
            snapshot_calls.append(kwargs)
            return [{"event": "snapshot"}]

        monkeypatch.setattr("controllers.web.workflow_events.build_workflow_event_stream", snapshot_builder)
        monkeypatch.setattr(
            "controllers.web.workflow_events.MessageGenerator.retrieve_events",
            lambda *_args, **_kwargs: iter([{"event": "message"}]),
        )

        with app.test_request_context("/workflow/run-1/events"):
            response = WorkflowEventsApi().get(_workflow_app(), _end_user(), "run-1")

        assert response.mimetype == "text/event-stream"
        assert response.get_data(as_text=True) == 'data: {"event":"message"}\n\n'
        assert snapshot_calls == []
