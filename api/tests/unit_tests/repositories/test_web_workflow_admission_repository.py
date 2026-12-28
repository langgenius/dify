"""Admission must reject a Web Run as soon as one of its persisted owners no longer matches.

Each scene keeps valid sibling rows next to the admitted ones, so a lookup that loses a
predicate finds a sibling and admits the Run instead of failing by accident.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import TypedDict, Unpack
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from constants.end_user_connections import ConnectionCredentialStatus, ConnectionCredentialType
from context.connection_execution import ConnectionExecutionContext, ExecutionConnectionSelection
from graphon.enums import WorkflowExecutionStatus
from models.account import Account, AccountStatus
from models.base import TypeBase
from models.end_user_connection import EndUserConnection
from models.enums import ConversationFromSource, CreatorUserRole, EndUserType, MessageStatus, WorkflowRunTriggeredFrom
from models.model import App, AppMode, Conversation, EndUser, Message, UploadFile
from models.workflow import Workflow, WorkflowRun, WorkflowType
from repositories.entities.web_execution import EndUserBusyError, WebExecutionResourcesChangedError
from repositories.web_workflow_admission_repository import WebWorkflowAdmissionRepository
from tests.helpers.unit.model_factories import (
    make_account,
    make_app,
    make_conversation,
    make_message,
    make_upload_file,
    make_workflow,
)

OTHER_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff"


type OwnedRow = App | Workflow | EndUser | Account | Conversation | UploadFile | EndUserConnection


class ContextChanges(TypedDict, total=False):
    tenant_id: str
    app_id: str
    workflow_id: str
    end_user_id: str
    account_id: str
    connection_revision: str


class RunChanges(TypedDict, total=False):
    id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    status: WorkflowExecutionStatus
    created_by_role: CreatorUserRole
    created_by: str
    stop_requested_at: datetime | None
    connection_context: str


class MessageChanges(TypedDict, total=False):
    app_id: str
    workflow_run_id: str
    from_source: ConversationFromSource
    from_end_user_id: str
    from_account_id: str


class ResourceChanges(TypedDict, total=False):
    tenant_id: str
    app_id: str
    account_id: str
    enable_site: bool
    version: str
    type: EndUserType
    status: AccountStatus | ConnectionCredentialStatus
    from_end_user_id: str
    created_by: str
    provider: str


def _id() -> str:
    return str(uuid4())


@dataclass
class Scene:
    sessions: sessionmaker[Session]
    tenant_id: str = field(default_factory=_id)
    app_id: str = field(default_factory=_id)
    workflow_id: str = field(default_factory=_id)
    account_id: str = field(default_factory=_id)
    end_user_id: str = field(default_factory=_id)
    conversation_id: str = field(default_factory=_id)
    upload_id: str = field(default_factory=_id)
    connection_id: str = field(default_factory=_id)
    run_id: str = field(default_factory=_id)

    @property
    def repository(self) -> WebWorkflowAdmissionRepository:
        return WebWorkflowAdmissionRepository(self.sessions)

    def context(self, **changes: Unpack[ContextChanges]) -> str:
        context = ConnectionExecutionContext(
            tenant_id=self.tenant_id,
            app_id=self.app_id,
            end_user_id=self.end_user_id,
            account_id=self.account_id,
            workflow_id=self.workflow_id,
            connection_revision="1",
            selections=(
                ExecutionConnectionSelection(node_id="tool", provider="provider", connection_id=self.connection_id),
            ),
        )
        return context.model_copy(update=changes).model_dump_json()

    def run(self, **changes: Unpack[RunChanges]) -> WorkflowRun:
        return WorkflowRun(
            id=changes.get("id", self.run_id),
            tenant_id=changes.get("tenant_id", self.tenant_id),
            app_id=changes.get("app_id", self.app_id),
            workflow_id=changes.get("workflow_id", self.workflow_id),
            type=WorkflowType.CHAT,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="published",
            task_id=_id(),
            status=changes.get("status", WorkflowExecutionStatus.RUNNING),
            created_by_role=changes.get("created_by_role", CreatorUserRole.END_USER),
            created_by=changes.get("created_by", self.end_user_id),
            stop_requested_at=changes.get("stop_requested_at"),
            connection_context=changes.get("connection_context", self.context()),
        )

    def message(self, **changes: Unpack[MessageChanges]) -> str:
        """Persist a pending Web message of the Run and return its id."""
        message = make_message(
            message_id=_id(),
            app_id=changes.get("app_id", self.app_id),
            conversation_id=self.conversation_id,
            inputs={},
            query="hello",
            message={},
            answer="",
            status=MessageStatus.NORMAL,
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=changes.get("from_source", ConversationFromSource.API),
            from_end_user_id=changes.get("from_end_user_id", self.end_user_id),
            from_account_id=changes.get("from_account_id"),
            workflow_run_id=changes.get("workflow_run_id", self.run_id),
        )
        self.add(message)
        return message.id

    def add(self, *rows: TypeBase | Message) -> None:
        with self.sessions.begin() as session:
            session.add_all(rows)

    def change(self, model: type[OwnedRow], row_id: str, **values: Unpack[ResourceChanges]) -> None:
        with self.sessions.begin() as session:
            session.execute(sa.update(model).where(model.id == row_id).values(**values))

    def delete(self, model: type[OwnedRow], row_id: str) -> None:
        with self.sessions.begin() as session:
            session.execute(sa.delete(model).where(model.id == row_id))

    def stored_run(self, run_id: str | None = None) -> WorkflowRun | None:
        with self.sessions() as session:
            return session.get(WorkflowRun, run_id or self.run_id)

    def message_statuses(self, *message_ids: str) -> list[str]:
        with self.sessions() as session:
            return [session.get_one(Message, message_id).status for message_id in message_ids]

    def admit(self, run: WorkflowRun | None = None, *, resume: bool = False, as_guest: bool = False) -> None:
        self.repository.admit(
            run or self.run(),
            account_id=None if as_guest else self.account_id,
            conversation_id=self.conversation_id,
            upload_ids=frozenset({self.upload_id}),
            granted_upload_ids=frozenset(),
            tool_ids=frozenset(),
            resume=resume,
        )


@pytest.fixture
def scene(sqlite_session_factory: sessionmaker[Session]) -> Scene:
    scene = Scene(sqlite_session_factory)
    sibling_app_id = _id()

    def workflow(workflow_id: str, app_id: str) -> Workflow:
        return make_workflow(
            workflow_id=workflow_id,
            tenant_id=scene.tenant_id,
            app_id=app_id,
            workflow_type=WorkflowType.CHAT,
            version="published",
        )

    scene.add(
        make_app(app_id=scene.app_id, tenant_id=scene.tenant_id, mode=AppMode.ADVANCED_CHAT),
        make_app(app_id=sibling_app_id, tenant_id=scene.tenant_id, mode=AppMode.ADVANCED_CHAT),
        workflow(scene.workflow_id, scene.app_id),
        workflow(_id(), scene.app_id),
        make_account(account_id=scene.account_id, email="owner@example.com"),
        make_account(account_id=_id(), email="sibling@example.com"),
        EndUser(
            id=scene.end_user_id,
            tenant_id=scene.tenant_id,
            app_id=scene.app_id,
            type=EndUserType.BROWSER,
            session_id=_id(),
            account_id=scene.account_id,
        ),
        make_conversation(
            conversation_id=scene.conversation_id,
            app_id=scene.app_id,
            mode=AppMode.ADVANCED_CHAT,
            inputs={},
            status="normal",
            from_source=ConversationFromSource.API,
            from_end_user_id=scene.end_user_id,
        ),
        make_upload_file(
            file_id=scene.upload_id,
            tenant_id=scene.tenant_id,
            created_by_role=CreatorUserRole.END_USER,
            created_by=scene.end_user_id,
        ),
    )
    connection = EndUserConnection(
        tenant_id=scene.tenant_id,
        end_user_id=None,
        account_id=scene.account_id,
        provider="provider",
        name="Key",
        credential_type=ConnectionCredentialType.API_KEY,
        encrypted_credentials="ciphertext",
        status=ConnectionCredentialStatus.CONNECTED,
        oauth_client_source=None,
        oauth_client_configuration_id=None,
        oauth_client_id=None,
        expires_at=None,
    )
    connection.id = scene.connection_id
    scene.add(connection)
    return scene


def test_matching_resources_register_the_run(scene: Scene) -> None:
    scene.admit()

    run = scene.stored_run()
    assert run is not None
    assert (run.status, run.created_by) == (WorkflowExecutionStatus.RUNNING, scene.end_user_id)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda s: s.delete(App, s.app_id), id="app-deleted"),
        pytest.param(lambda s: s.change(App, s.app_id, tenant_id=OTHER_ID), id="app-in-other-tenant"),
        pytest.param(lambda s: s.change(App, s.app_id, enable_site=False), id="site-disabled"),
        pytest.param(lambda s: s.delete(Workflow, s.workflow_id), id="workflow-deleted"),
        pytest.param(lambda s: s.change(Workflow, s.workflow_id, app_id=OTHER_ID), id="workflow-of-other-app"),
        pytest.param(lambda s: s.change(Workflow, s.workflow_id, tenant_id=OTHER_ID), id="workflow-in-other-tenant"),
        pytest.param(
            lambda s: s.change(Workflow, s.workflow_id, version=Workflow.VERSION_DRAFT), id="workflow-is-draft"
        ),
        pytest.param(lambda s: s.change(EndUser, s.end_user_id, type=EndUserType.SERVICE_API), id="not-a-browser-user"),
        pytest.param(lambda s: s.delete(Account, s.account_id), id="account-deleted"),
        pytest.param(lambda s: s.change(Account, s.account_id, status=AccountStatus.BANNED), id="account-banned"),
        pytest.param(
            lambda s: s.change(Conversation, s.conversation_id, from_end_user_id=OTHER_ID),
            id="conversation-of-other-user",
        ),
        pytest.param(lambda s: s.change(UploadFile, s.upload_id, created_by=OTHER_ID), id="file-of-other-user"),
        pytest.param(
            lambda s: s.change(EndUserConnection, s.connection_id, tenant_id=OTHER_ID), id="connection-in-other-tenant"
        ),
        pytest.param(
            lambda s: s.change(EndUserConnection, s.connection_id, account_id=OTHER_ID), id="connection-of-other-owner"
        ),
        pytest.param(
            lambda s: s.change(EndUserConnection, s.connection_id, status=ConnectionCredentialStatus.INVALID),
            id="connection-not-connected",
        ),
        pytest.param(
            lambda s: s.change(EndUserConnection, s.connection_id, provider="other"), id="connection-of-other-provider"
        ),
    ],
)
def test_changed_resource_rejects_the_run(scene: Scene, change: Callable[[Scene], None]) -> None:
    change(scene)

    with pytest.raises(WebExecutionResourcesChangedError):
        scene.admit()

    assert scene.stored_run() is None


def test_run_must_belong_to_an_end_user(scene: Scene) -> None:
    with pytest.raises(WebExecutionResourcesChangedError):
        scene.admit(scene.run(created_by_role=CreatorUserRole.ACCOUNT))

    assert scene.stored_run() is None


def test_caller_account_must_match_the_end_user(scene: Scene) -> None:
    with pytest.raises(WebExecutionResourcesChangedError):
        scene.admit(as_guest=True)

    assert scene.stored_run() is None


@pytest.mark.parametrize(
    "changes",
    [
        ContextChanges(tenant_id=OTHER_ID),
        ContextChanges(app_id=OTHER_ID),
        ContextChanges(workflow_id=OTHER_ID),
        ContextChanges(end_user_id=OTHER_ID),
        ContextChanges(account_id=OTHER_ID),
    ],
    ids=lambda changes: next(iter(changes)),
)
def test_connection_context_must_match_the_run(scene: Scene, changes: ContextChanges) -> None:
    with pytest.raises(WebExecutionResourcesChangedError):
        scene.admit(scene.run(connection_context=scene.context(**changes)))

    assert scene.stored_run() is None


def test_registered_run_cannot_be_admitted_twice(scene: Scene) -> None:
    first = scene.run()
    first_task_id = first.task_id
    scene.admit(first)

    with pytest.raises(EndUserBusyError):
        scene.admit()

    run = scene.stored_run()
    assert run is not None
    assert run.task_id == first_task_id


def test_resume_hands_the_paused_run_to_the_new_task(scene: Scene) -> None:
    scene.add(scene.run(status=WorkflowExecutionStatus.PAUSED))
    resumed = scene.run()

    scene.admit(resumed, resume=True)

    run = scene.stored_run()
    assert run is not None
    assert (run.status, run.task_id) == (WorkflowExecutionStatus.RUNNING, resumed.task_id)


@pytest.mark.parametrize(
    "stored",
    [
        RunChanges(tenant_id=OTHER_ID),
        RunChanges(app_id=OTHER_ID),
        RunChanges(workflow_id=OTHER_ID),
        RunChanges(created_by_role=CreatorUserRole.ACCOUNT),
        RunChanges(created_by=OTHER_ID),
        RunChanges(status=WorkflowExecutionStatus.SUCCEEDED),
        RunChanges(stop_requested_at=datetime(2026, 1, 1)),
        RunChanges(connection_context="other"),
    ],
    ids=lambda stored: next(iter(stored)),
)
def test_resume_rejects_a_run_that_is_not_the_callers_active_run(scene: Scene, stored: RunChanges) -> None:
    if "connection_context" in stored:
        stored = RunChanges(connection_context=scene.context(connection_revision="2"))
    paused = scene.run(**(RunChanges(status=WorkflowExecutionStatus.PAUSED) | stored))
    status, task_id = paused.status, paused.task_id
    scene.add(paused)

    with pytest.raises(WebExecutionResourcesChangedError):
        scene.admit(resume=True)

    run = scene.stored_run()
    assert run is not None
    assert (run.status, run.task_id) == (status, task_id)


def _finish(scene: Scene) -> None:
    scene.repository.finish_unstarted_or_incomplete(
        tenant_id=scene.tenant_id, app_id=scene.app_id, end_user_id=scene.end_user_id, run_id=scene.run_id
    )


def _fail_unstarted(scene: Scene) -> None:
    scene.repository.fail_unstarted_message(
        tenant_id=scene.tenant_id, app_id=scene.app_id, end_user_id=scene.end_user_id, run_id=scene.run_id
    )


@pytest.mark.parametrize(
    ("stop_requested_at", "expected"),
    [(None, WorkflowExecutionStatus.FAILED), (datetime(2026, 1, 1), WorkflowExecutionStatus.STOPPED)],
)
def test_finish_settles_only_the_given_run(
    scene: Scene, stop_requested_at: datetime | None, expected: WorkflowExecutionStatus
) -> None:
    sibling_run_id = _id()
    scene.add(scene.run(stop_requested_at=stop_requested_at), scene.run(id=sibling_run_id))
    message_id = scene.message()

    _finish(scene)

    run, sibling = scene.stored_run(), scene.stored_run(sibling_run_id)
    assert run is not None
    assert sibling is not None
    assert run.status == expected
    assert run.finished_at is not None
    assert sibling.status == WorkflowExecutionStatus.RUNNING
    assert scene.message_statuses(message_id) == [MessageStatus.ERROR]


@pytest.mark.parametrize(
    "stored",
    [
        RunChanges(tenant_id=OTHER_ID),
        RunChanges(app_id=OTHER_ID),
        RunChanges(created_by_role=CreatorUserRole.ACCOUNT),
        RunChanges(created_by=OTHER_ID),
        RunChanges(status=WorkflowExecutionStatus.PAUSED),
    ],
    ids=lambda stored: next(iter(stored)),
)
def test_finish_leaves_runs_it_does_not_own(scene: Scene, stored: RunChanges) -> None:
    run = scene.run(**stored)
    status = run.status
    scene.add(run)
    message_id = scene.message()

    _finish(scene)

    stored_run = scene.stored_run()
    assert stored_run is not None
    assert (stored_run.status, stored_run.finished_at) == (status, None)
    assert scene.message_statuses(message_id) == [MessageStatus.NORMAL]


@pytest.mark.parametrize("settle", [_finish, _fail_unstarted])
def test_settling_marks_only_the_callers_message(scene: Scene, settle: Callable[[Scene], None]) -> None:
    if settle is _finish:
        scene.add(scene.run())
    message_id = scene.message()
    unrelated = [
        scene.message(app_id=OTHER_ID),
        scene.message(workflow_run_id=OTHER_ID),
        scene.message(from_end_user_id=OTHER_ID),
        scene.message(from_source=ConversationFromSource.CONSOLE),
        scene.message(from_account_id=scene.account_id),
    ]

    settle(scene)

    assert scene.message_statuses(message_id) == [MessageStatus.ERROR]
    assert scene.message_statuses(*unrelated) == [MessageStatus.NORMAL] * len(unrelated)


def test_unstarted_failure_ignores_an_app_of_another_tenant(scene: Scene) -> None:
    message_id = scene.message()
    scene.change(App, scene.app_id, tenant_id=OTHER_ID)

    _fail_unstarted(scene)

    assert scene.message_statuses(message_id) == [MessageStatus.NORMAL]


def test_unstarted_failure_keeps_the_message_of_an_admitted_run(scene: Scene) -> None:
    message_id = scene.message()
    scene.add(scene.run())

    _fail_unstarted(scene)

    assert scene.message_statuses(message_id) == [MessageStatus.NORMAL]
