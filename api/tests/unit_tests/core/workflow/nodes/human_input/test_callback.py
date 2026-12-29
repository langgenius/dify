from __future__ import annotations

import json
from datetime import timedelta

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from core.repositories.human_input_repository import (
    FormCreateParams,
    HumanInputFormEntity,
    HumanInputFormRepositoryImpl,
    HumanInputFormSubmissionRepository,
)
from core.workflow.nodes.human_input.callback import DifyHITLCallback
from core.workflow.nodes.human_input.entities import (
    HumanInputNodeData,
    ParagraphInputConfig,
    SelectInputConfig,
    StringListSource,
    UserActionConfig,
)
from core.workflow.nodes.human_input.enums import HumanInputFormStatus, ValueSourceType
from core.workflow.nodes.human_input.session_binding import SessionBinding, paused_v1_form_ids_by_node
from graphon.nodes.human_input.entities import Completed, Expired, HITLContext, PauseRequested
from graphon.runtime import VariablePool
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool
from graphon.variables.factory import build_segment
from libs.datetime_utils import naive_utc_now
from models.human_input import HumanInputForm


def _ctx(
    workflow_execution_id: str,
    node_id: str,
    node_title: str = "Human Input",
    variable_pool: ReadOnlyVariablePool | None = None,
) -> HITLContext:
    return HITLContext(
        workflow_execution_id=workflow_execution_id,
        node_id=node_id,
        node_title=node_title,
        variable_pool=variable_pool if variable_pool is not None else VariablePool(),
    )


@pytest.fixture
def repository(
    sqlite_session_factory: sessionmaker[Session],
    mocker: MockerFixture,
) -> HumanInputFormRepositoryImpl:
    mocker.patch(
        "core.repositories.human_input_repository.session_factory.create_session", side_effect=sqlite_session_factory
    )
    return HumanInputFormRepositoryImpl(tenant_id="tenant-1", app_id="app-1", workflow_execution_id="run-1")


@pytest.mark.parametrize(
    ("node_version", "form_id", "session_id"),
    [
        ("1", "form-1", "form-1"),
        ("2", "form-2", "hitlv2:form-2"),
    ],
)
def test_session_binding_preserves_form_version(node_version: str, form_id: str, session_id: str) -> None:
    binding = SessionBinding()

    assert binding.issue_session_id_for_form(node_version, form_id) == session_id
    assert binding.resolve_form_id_from_session_id(session_id) == (node_version, form_id)


def test_session_binding_reads_existing_v1_identifiers() -> None:
    assert SessionBinding().resolve_form_id_from_session_id("00000000-0000-0000-0000-000000000001") == (
        "1",
        "00000000-0000-0000-0000-000000000001",
    )


def test_session_binding_rejects_unsupported_node_versions() -> None:
    with pytest.raises(ValueError, match="Unsupported Human Input node version"):
        SessionBinding().issue_session_id_for_form("3", "form-3")


def test_dify_hitl_callback_creates_pause_requested_for_new_form(
    repository: HumanInputFormRepositoryImpl, mocker: MockerFixture
) -> None:
    create = mocker.spy(repository, "create_form")
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            form_content="Please approve",
            inputs=[ParagraphInputConfig(output_variable_name="answer")],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        ),
        workflow_execution_id="run-1",
    )

    decision = callback(_ctx("run-1", "node-1"))

    assert isinstance(decision, PauseRequested)
    assert decision == callback.pause_requested_type(session_id=create.spy_return.id)
    form = repository.get_form("node-1")
    assert form is not None
    assert form.id == decision.session_id
    params: FormCreateParams = create.call_args.args[0]
    assert params.workflow_execution_id == "run-1"
    assert params.node_id == "node-1"


def test_dify_hitl_callback_persists_variable_select_options(
    repository: HumanInputFormRepositoryImpl, mocker: MockerFixture
) -> None:
    create = mocker.spy(repository, "create_form")
    variable_pool = VariablePool()
    variable_pool.add(("source", "options"), ["approve", "reject"])
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            inputs=[
                SelectInputConfig(
                    output_variable_name="decision",
                    option_source=StringListSource(
                        type=ValueSourceType.VARIABLE,
                        selector=("source", "options"),
                    ),
                )
            ],
        ),
    )

    callback(_ctx("run-1", "node-1", variable_pool=variable_pool))

    params: FormCreateParams = create.call_args.args[0]
    select_input = params.form_config.inputs[0]
    assert isinstance(select_input, SelectInputConfig)
    assert select_input.option_source.type == ValueSourceType.CONSTANT
    assert select_input.option_source.selector == ()
    assert select_input.option_source.value == ["approve", "reject"]


def test_dify_hitl_callback_scopes_form_to_node_execution(
    repository: HumanInputFormRepositoryImpl, mocker: MockerFixture
) -> None:
    create = mocker.spy(repository, "create_form")
    lookup = mocker.spy(repository, "get_form")
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            form_content="Please approve",
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        ),
        execution_id_getter=lambda: "execution-1",
    )

    callback(_ctx("run-1", "node-1"))

    lookup.assert_called_once_with("node-1", form_id="execution-1")
    params: FormCreateParams = create.call_args.args[0]
    assert params.form_id == "execution-1"
    form = repository.get_form("node-1", form_id="execution-1")
    assert form is not None
    assert form.id == "execution-1"


def test_dify_hitl_callback_returns_completed_for_submitted_form(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session
) -> None:
    form = HumanInputForm(
        id="form-1",
        rendered_content="<p>Please approve</p>",
        selected_action_id="approve",
        submitted_data=json.dumps({"answer": "yes"}),
        status=HumanInputFormStatus.SUBMITTED,
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=naive_utc_now(),
        created_at=naive_utc_now(),
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            form_content="Please approve",
            inputs=[ParagraphInputConfig(output_variable_name="answer")],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        ),
    )

    decision = callback(_ctx("run-1", "node-1"))

    assert isinstance(decision, Completed)
    assert decision.selected_handle == "approve"
    assert decision.inputs == {"answer": build_segment("yes")}
    assert decision.outputs == {
        "answer": build_segment("yes"),
        "__action_id": build_segment("approve"),
        "__action_value": build_segment("Approve"),
        "__rendered_content": build_segment("<p>Please approve</p>"),
    }


def test_dify_hitl_callback_returns_timeout_for_explicit_timeout_form(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session
) -> None:
    form = HumanInputForm(
        id="form-1",
        rendered_content="<p>Please approve</p>",
        selected_action_id=None,
        submitted_data=None,
        status=HumanInputFormStatus.TIMEOUT,
        created_at=naive_utc_now(),
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=None,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(title="Approval", form_content="Please approve"),
    )

    decision = callback(_ctx("run-1", "node-1"))

    assert isinstance(decision, Expired)
    assert decision.selected_handle == "__timeout"
    assert decision.outputs == {
        "__action_id": build_segment(""),
        "__action_value": build_segment(""),
        "__rendered_content": build_segment("<p>Please approve</p>"),
    }


def _past_deadline_callback(
    session: Session,
) -> tuple[DifyHITLCallback, HumanInputFormRepositoryImpl]:
    repository = HumanInputFormRepositoryImpl(tenant_id="tenant-1", app_id="app-1", workflow_execution_id="run-1")
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            form_content="<p>Please approve</p>",
            inputs=[ParagraphInputConfig(output_variable_name="answer")],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        ),
        execution_id_getter=lambda: "form-1",
    )
    callback(_ctx("run-1", "node-1"))
    form = session.get(HumanInputForm, "form-1")
    assert form is not None
    form.expiration_time = naive_utc_now() - timedelta(minutes=1)
    session.commit()
    return callback, repository


def test_dify_hitl_callback_persists_timeout_for_waiting_form_past_node_deadline(sqlite_session: Session) -> None:
    callback, _ = _past_deadline_callback(sqlite_session)

    decision = callback(_ctx("run-1", "node-1"))

    sqlite_session.expire_all()
    form = sqlite_session.get(HumanInputForm, "form-1")
    assert form is not None
    assert form.status == HumanInputFormStatus.TIMEOUT
    assert isinstance(decision, Expired)
    assert decision.selected_handle == "__timeout"
    assert decision.outputs == {
        "__action_id": build_segment(""),
        "__action_value": build_segment(""),
        "__rendered_content": build_segment("<p>Please approve</p>"),
    }


@pytest.mark.parametrize("terminal_status", [HumanInputFormStatus.SUBMITTED, HumanInputFormStatus.EXPIRED])
def test_dify_hitl_callback_timeout_uses_concurrent_terminal_state(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, terminal_status: HumanInputFormStatus
) -> None:
    callback, repository = _past_deadline_callback(sqlite_session)
    get_form = repository.get_form

    def finish_after_read(node_id: str, *, form_id: str | None = None) -> HumanInputFormEntity | None:
        waiting_form = get_form(node_id, form_id=form_id)
        monkeypatch.setattr(repository, "get_form", get_form)
        if terminal_status == HumanInputFormStatus.SUBMITTED:
            HumanInputFormSubmissionRepository().mark_submitted(
                form_id="form-1",
                recipient_id=None,
                selected_action_id="approve",
                form_data={"answer": "accepted before timeout"},
                submission_user_id="user-1",
                submission_end_user_id=None,
            )
        else:
            form = sqlite_session.get(HumanInputForm, "form-1")
            assert form is not None
            form.status = HumanInputFormStatus.EXPIRED
            sqlite_session.commit()
        return waiting_form

    monkeypatch.setattr(repository, "get_form", finish_after_read)
    if terminal_status == HumanInputFormStatus.SUBMITTED:
        decision = callback(_ctx("run-1", "node-1"))
        assert isinstance(decision, Completed)
        assert decision.selected_handle == "approve"
        assert decision.inputs == {"answer": build_segment("accepted before timeout")}
    else:
        with pytest.raises(AssertionError, match="globally expired human input form"):
            callback(_ctx("run-1", "node-1"))

    sqlite_session.expire_all()
    form = sqlite_session.get(HumanInputForm, "form-1")
    assert form is not None
    assert form.status == terminal_status


def test_dify_hitl_callback_rejects_expired_form_as_invalid_resume_state(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session
) -> None:
    form = HumanInputForm(
        id="form-1",
        rendered_content="<p>Please approve</p>",
        selected_action_id=None,
        submitted_data=None,
        status=HumanInputFormStatus.EXPIRED,
        created_at=naive_utc_now() - timedelta(days=8),
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=None,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(title="Approval", form_content="Please approve"),
    )

    with pytest.raises(AssertionError, match="globally expired human input form"):
        callback(_ctx("run-1", "node-1"))


def test_dify_hitl_callback_rejects_waiting_form_past_global_deadline_as_invalid_resume_state(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session
) -> None:
    form = HumanInputForm(
        id="form-1",
        rendered_content="<p>Please approve</p>",
        selected_action_id=None,
        submitted_data=None,
        status=HumanInputFormStatus.WAITING,
        created_at=naive_utc_now() - timedelta(days=8),
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=None,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(title="Approval", form_content="Please approve"),
    )

    with pytest.raises(AssertionError, match="global timeout"):
        callback(_ctx("run-1", "node-1"))


def test_dify_hitl_callback_resumes_the_form_a_legacy_pause_recorded(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session
) -> None:
    form = HumanInputForm(
        id="root-form",
        rendered_content="<p>Please approve</p>",
        selected_action_id="source",
        submitted_data=json.dumps({"answer": "yes"}),
        status=HumanInputFormStatus.SUBMITTED,
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=naive_utc_now(),
        created_at=naive_utc_now(),
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(form)
    sqlite_session.commit()
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(
            title="Approval",
            form_content="Please approve",
            inputs=[ParagraphInputConfig(output_variable_name="answer")],
            user_actions=[UserActionConfig(id="source", title="Source")],
        ),
        execution_id_getter=lambda: "execution-1",
        paused_form_id_getter=lambda node_id: "root-form" if node_id == "node-1" else None,
    )

    decision = callback(_ctx("run-1", "node-1"))

    assert isinstance(decision, Completed)
    assert decision.selected_handle == "source"
    assert sqlite_session.query(HumanInputForm).count() == 1


def test_dify_hitl_callback_keeps_execution_scoped_lookup_without_a_paused_form(
    repository: HumanInputFormRepositoryImpl, sqlite_session: Session, mocker: MockerFixture
) -> None:
    legacy_form = HumanInputForm(
        id="root-form",
        rendered_content="<p>Please approve</p>",
        selected_action_id="source",
        submitted_data=json.dumps({"answer": "yes"}),
        status=HumanInputFormStatus.SUBMITTED,
        expiration_time=naive_utc_now() + timedelta(hours=1),
        submitted_at=naive_utc_now(),
        created_at=naive_utc_now(),
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition="{}",
    )
    sqlite_session.add(legacy_form)
    sqlite_session.commit()
    create = mocker.spy(repository, "create_form")
    lookup = mocker.spy(repository, "get_form")
    callback = DifyHITLCallback(
        form_repository=repository,
        node_data=HumanInputNodeData(title="Approval", form_content="Please approve"),
        execution_id_getter=lambda: "execution-1",
        paused_form_id_getter=lambda _node_id: None,
    )

    decision = callback(_ctx("run-1", "node-1"))

    # Without a recorded legacy form id the callback must not adopt an unrelated
    # form on the same node; it stays on the execution-scoped lookup and pauses again.
    assert isinstance(decision, PauseRequested)
    lookup.assert_called_once_with("node-1", form_id="execution-1")
    params: FormCreateParams = create.call_args.args[0]
    assert params.form_id == "execution-1"
    sqlite_session.expire_all()
    assert decision.session_id == "execution-1"
    persisted = sqlite_session.get(HumanInputForm, decision.session_id)
    assert persisted is not None
    assert persisted.node_id == "node-1"
    legacy_persisted = sqlite_session.get(HumanInputForm, "root-form")
    assert legacy_persisted is not None
    assert legacy_persisted.status == HumanInputFormStatus.SUBMITTED.value
    assert sqlite_session.query(HumanInputForm).count() == 2


def test_paused_v1_form_ids_by_node_reads_the_session_form_id() -> None:
    assert paused_v1_form_ids_by_node([("node-1", "root-form"), ("node-2", "hitlv2:form-2")]) == {"node-1": "root-form"}


def test_paused_v1_form_ids_by_node_skips_nodes_with_several_pending_forms() -> None:
    assert paused_v1_form_ids_by_node([("node-1", "form-a"), ("node-1", "form-b"), ("node-2", "form-c")]) == {
        "node-2": "form-c"
    }
