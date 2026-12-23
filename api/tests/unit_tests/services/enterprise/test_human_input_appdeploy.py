"""Contract regressions for AppDeploy forms without community run records."""

from dataclasses import replace
from datetime import timedelta
from typing import NoReturn

import pytest
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.human_input import ButtonStyle
from core.human_input_v2.resolved_form import MarkdownFragment, ResolvedForm, UserAction
from core.human_input_v2.shared.values import FormInitiatorType, FormOwnerRef, RecipientId, RunGateway, TenantId
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input_v2.runtime import PreparedForm
from enums import DeploymentEdition
from graphon.file import File, FileTransferMethod, FileType
from graphon.variables.segments import ArrayFileSegment, FileSegment, SerializableSegment, StringSegment
from libs.datetime_utils import naive_utc_now
from models.human_input_v2 import HumanInputForm
from repositories.human_input_v2.form_repository import FormCreateParams, FormSubmission
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.enterprise.human_input_run_gateway import EnterpriseHumanInputRunGateway
from services.enterprise.human_input_service import PreparedFormProjection, PreparePayload, project_prepared
from services.errors.enterprise import EnterpriseAPIError
from services.human_input_v2.form_service import handle_form_timeouts
from services.human_input_v2.run_gateway import DifyHumanInputRunGateway, build_run_gateway

_PROJECTION_ADAPTER = TypeAdapter(PreparedFormProjection)
_JSON_DICT_ADAPTER = TypeAdapter(dict[str, JsonValue])
_SEGMENTS_ADAPTER = TypeAdapter(dict[str, SerializableSegment])


def _unexpected_session() -> NoReturn:
    raise AssertionError("unexpected global session")


class _RecordingRequest:
    def __init__(self, *, response: dict[str, object] | None = None, error: Exception | None = None) -> None:
        self.response = response if response is not None else {}
        self.error = error
        self.calls: list[tuple[str, str, float | None, bool]] = []

    def __call__(
        self,
        method: str,
        endpoint: str,
        *,
        timeout: float | None = None,
        raise_for_status: bool = False,
    ) -> dict[str, object]:
        self.calls.append((method, endpoint, timeout, raise_for_status))
        if self.error is not None:
            raise self.error
        return self.response


def test_trigger_prepare_without_initiator() -> None:
    payload = PreparePayload.model_validate(
        {
            "owner_ref": {"environment_id": "env", "deployment_id": "deploy", "revision_id": "rev"},
            "node_execution_id": "execution",
            "node_id": "review",
            "form_version": "2",
            "node_data": {},
            "variables": {},
            "run_created_at": "2026-11-19T00:00:00Z",
        }
    )
    assert payload.initiator is None
    assert payload.form_version == "2"

    omitted_version = PreparePayload.model_validate(
        {
            "owner_ref": {"environment_id": "env", "deployment_id": "deploy", "revision_id": "rev"},
            "node_execution_id": "execution",
            "node_id": "review",
            "node_data": {},
            "variables": {},
            "run_created_at": "2026-11-19T00:00:00Z",
        }
    )
    assert omitted_version.form_version == "2"

    with pytest.raises(ValidationError):
        PreparePayload.model_validate(
            {
                "owner_ref": {"environment_id": "env", "deployment_id": "deploy", "revision_id": "rev"},
                "node_execution_id": "execution",
                "node_id": "review",
                "form_version": "1",
                "node_data": {},
                "variables": {},
                "run_created_at": "2026-11-19T00:00:00Z",
            }
        )


def test_form_owner_ref_requires_paired_initiator() -> None:
    with pytest.raises(ValueError, match="initiator_type and initiator_id"):
        FormOwnerRef(node_id="review", initiator_type=FormInitiatorType.END_USER)
    with pytest.raises(ValueError, match="initiator_type and initiator_id"):
        FormOwnerRef(node_id="review", initiator_id="end-user-1")


@pytest.mark.parametrize("state", list(HumanInputFormStatus))
def test_v2_outcome_projection(
    sqlite_session_factory: sessionmaker[Session],
    state: HumanInputFormStatus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("core.db.session_factory.session_factory.create_session", _unexpected_session)
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        form = SQLAlchemyFormRepository(session, TenantId("tenant"), "app").create_form(
            FormCreateParams(
                workflow_run_id="run",
                node_execution_id="execution",
                resolved_form=ResolvedForm(
                    title="Review",
                    parts=(MarkdownFragment(text="Hello"),),
                    actions=(UserAction(id="approve", title="Approve", button_style=ButtonStyle.PRIMARY),),
                    legacy_form_content="Hello",
                ),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(
                    node_id="review",
                    environment_id="env",
                    deployment_id="deploy",
                    revision_id="rev",
                ),
            )
        )
    submission = (
        FormSubmission(
            submitted_at=now,
            submitted_by_recipient_id=RecipientId("recipient"),
            submitted_by_delivery_id="delivery",
            selected_action_id="approve",
            raw_submission_inputs={"note": "Accepted"},
            normalized_submission_data={"note": StringSegment(value="Accepted")},
        )
        if state == HumanInputFormStatus.SUBMITTED
        else None
    )
    projection = project_prepared(PreparedForm(replace(form, status=state, submission=submission), None))
    assert projection["session_id"] == f"hitlv2:{form.id}"
    assert projection["status"] == state.value
    assert projection["form_token"] is None
    if state == HumanInputFormStatus.WAITING:
        event = projection["event"]
        assert event is not None
        assert event["form_version"] == "2"
        assert event["node_id"] == "review"
        assert event["approval_channels"] == []
    elif state == HumanInputFormStatus.TIMEOUT:
        assert projection["edge_source_handle"] == "__timeout"
        assert projection["outputs"]["__rendered_content"] == "Hello"
    elif state == HumanInputFormStatus.SUBMITTED:
        assert projection["edge_source_handle"] == "approve"
        assert projection["outputs"]["note"] == "Accepted"
        assert projection["outputs"]["__action_value"] == "Approve"
        assert projection["output_segments"]["note"]["value_type"] == "string"
    else:
        assert projection["event"] is None
        assert projection["expire_reason"]


def test_file_outputs_round_trip_as_graphon_segments(sqlite_session_factory: sessionmaker[Session]) -> None:
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        form = SQLAlchemyFormRepository(session, TenantId("tenant"), "app").create_form(
            FormCreateParams(
                workflow_run_id="run",
                node_execution_id="execution",
                resolved_form=ResolvedForm(
                    title="Review",
                    parts=(),
                    actions=(UserAction(id="approve", title="Approve", button_style=ButtonStyle.PRIMARY),),
                    legacy_form_content="",
                ),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(node_id="review"),
            )
        )
    file = File(
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url="https://example.com/report.pdf",
        filename="report.pdf",
    )
    submission = FormSubmission(
        submitted_at=now,
        submitted_by_recipient_id=RecipientId("recipient"),
        submitted_by_delivery_id="delivery",
        selected_action_id="approve",
        raw_submission_inputs={},
        normalized_submission_data={"file": FileSegment(value=file), "files": ArrayFileSegment(value=[file])},
    )
    projection = project_prepared(
        PreparedForm(replace(form, status=HumanInputFormStatus.SUBMITTED, submission=submission), None)
    )
    wire = _PROJECTION_ADAPTER.dump_json(projection)
    decoded = _JSON_DICT_ADAPTER.validate_json(wire)
    segments = _SEGMENTS_ADAPTER.validate_python(decoded["output_segments"])
    assert isinstance(segments["file"], FileSegment)
    assert isinstance(segments["files"], ArrayFileSegment)
    assert segments["file"].value.filename == "report.pdf"


@pytest.mark.parametrize("global_timeout", [False, True])
def test_enterprise_timeout_does_not_require_a_local_workflow_run(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, global_timeout: bool
) -> None:
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        form = SQLAlchemyFormRepository(session, TenantId("tenant"), "app").create_form(
            FormCreateParams(
                workflow_run_id="run",
                node_execution_id="execution",
                resolved_form=ResolvedForm(title="Review", parts=(), actions=(), legacy_form_content=""),
                expiration_time=now - timedelta(minutes=1),
                global_timeout_deadline=now + timedelta(days=-1 if global_timeout else 1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(node_id="review"),
            )
        )
    requests = _RecordingRequest()
    monkeypatch.setattr("services.enterprise.human_input_run_gateway.EnterpriseRequest.send_request", requests)
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    handle_form_timeouts(
        session_factory=sqlite_session_factory, tenant_id=TenantId("tenant"), app_id="app", workflow_run_id="run"
    )
    with sqlite_session_factory() as session:
        settled = SQLAlchemyFormRepository(session, TenantId("tenant"), "app").get_form_by_id(form.id)
    assert settled is not None
    assert settled.status == (HumanInputFormStatus.EXPIRED if global_timeout else HumanInputFormStatus.TIMEOUT)
    handle_form_timeouts(
        session_factory=sqlite_session_factory, tenant_id=TenantId("tenant"), app_id="app", workflow_run_id="run"
    )
    assert requests.calls == [
        ("POST", "/app-deploy/apps/app/workflow-runs/run:notifyFormChanged", 1.0, True),
    ]
    assert isinstance(build_run_gateway(settled, sqlite_session_factory), EnterpriseHumanInputRunGateway)
    assert isinstance(
        build_run_gateway(replace(settled, run_gateway=RunGateway.DIFY), sqlite_session_factory),
        DifyHumanInputRunGateway,
    )
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.COMMUNITY)
    with pytest.raises(ValueError, match="unavailable"):
        build_run_gateway(settled, sqlite_session_factory)


@pytest.mark.parametrize(
    "status", [HumanInputFormStatus.SUBMITTED, HumanInputFormStatus.TIMEOUT, HumanInputFormStatus.EXPIRED]
)
def test_form_status_remains_committed_if_enterprise_notification_fails(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, status: HumanInputFormStatus
) -> None:
    """Polling still sees the terminal status, regardless of the one-shot hint."""
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        repository = SQLAlchemyFormRepository(session, TenantId("tenant"), "app")
        form = repository.create_form(
            FormCreateParams(
                workflow_run_id="run",
                node_execution_id="execution",
                resolved_form=ResolvedForm(title="Review", parts=(), actions=(), legacy_form_content=""),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(node_id="review"),
            )
        )
        if status == HumanInputFormStatus.SUBMITTED:
            repository.submit_form(
                form.id,
                submitted_by_recipient_id=RecipientId("recipient"),
                submitted_by_delivery_id="delivery",
                selected_action_id="approve",
                raw_submission_inputs={},
                normalized_submission_data={},
            )
        elif status == HumanInputFormStatus.EXPIRED:
            repository.cancel_form(form.id)
        else:
            record = session.get(HumanInputForm, form.id)
            assert record is not None
            record.expiration_time = now - timedelta(seconds=1)
            session.flush()
            repository.timeout_form(form.id)
    requests = _RecordingRequest(error=EnterpriseAPIError("unavailable"))
    monkeypatch.setattr("services.enterprise.human_input_run_gateway.EnterpriseRequest.send_request", requests)
    with sqlite_session_factory() as session:
        settled = SQLAlchemyFormRepository(session, TenantId("tenant"), "app").get_form_by_id(form.id)
        assert settled is not None
    gateway = EnterpriseHumanInputRunGateway()
    if status == HumanInputFormStatus.EXPIRED:
        gateway.stop(settled, "Human input global timeout")
    else:
        gateway.request_resume(settled)
    assert requests.calls == [
        ("POST", "/app-deploy/apps/app/workflow-runs/run:notifyFormChanged", 1.0, True),
    ]
    with sqlite_session_factory() as session:
        assert session.get_one(HumanInputForm, form.id).status == status


def test_expire_only_expires_waiting_enterprise_forms(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    from models.model import AppMode
    from services.enterprise.human_input_service import AppDeployHumanInputService
    from tests.helpers.unit.model_factories import make_app, make_tenant

    tenant = make_tenant(tenant_id=str(uuid4()))
    app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, mode=AppMode.WORKFLOW)
    run_id = str(uuid4())
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        session.add_all([tenant, app])
        repo = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id)
        waiting_ent = repo.create_form(
            FormCreateParams(
                workflow_run_id=run_id,
                node_execution_id="exec-waiting",
                resolved_form=ResolvedForm(title="Waiting", parts=(), actions=(), legacy_form_content=""),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(node_id="n1"),
            )
        )
        submitted_ent = repo.create_form(
            FormCreateParams(
                workflow_run_id=run_id,
                node_execution_id="exec-submitted",
                resolved_form=ResolvedForm(title="Submitted", parts=(), actions=(), legacy_form_content=""),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.ENTERPRISE,
                owner_ref=FormOwnerRef(node_id="n2"),
            )
        )
        repo.submit_form(
            submitted_ent.id,
            submitted_by_recipient_id=RecipientId("r1"),
            submitted_by_delivery_id="d1",
            selected_action_id="approve",
            raw_submission_inputs={},
            normalized_submission_data={},
        )
        dify_form = repo.create_form(
            FormCreateParams(
                workflow_run_id=run_id,
                node_execution_id="exec-dify",
                resolved_form=ResolvedForm(title="Dify", parts=(), actions=(), legacy_form_content=""),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(days=1),
                run_gateway=RunGateway.DIFY,
                owner_ref=None,
            )
        )

    monkeypatch.setattr("core.db.session_factory.session_factory.create_session", sqlite_session_factory)
    service = AppDeployHumanInputService()
    service.expire(app.id, run_id)
    service.expire(app.id, run_id)

    with sqlite_session_factory() as session:
        repo = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id)
        waiting_form = repo.get_form_by_id(waiting_ent.id)
        submitted_form = repo.get_form_by_id(submitted_ent.id)
        dify_loaded_form = repo.get_form_by_id(dify_form.id)
        assert waiting_form is not None
        assert submitted_form is not None
        assert dify_loaded_form is not None
        assert waiting_form.status == HumanInputFormStatus.EXPIRED
        assert submitted_form.status == HumanInputFormStatus.SUBMITTED
        assert dify_loaded_form.status == HumanInputFormStatus.WAITING

    with pytest.raises(LookupError, match="App not found"):
        service.expire(str(uuid4()), run_id)


def test_create_form_if_absent_and_concurrent_prepare_do_not_duplicate_recipients(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
    from graphon.runtime import VariablePool
    from models.human_input_v2 import HumanInputRecipient
    from services.human_input_v2.form_service import CreatedForm, FormExecutionContext, HumanInputFormService

    tenant_id = TenantId(str(uuid4()))
    app_id = str(uuid4())
    run_id = str(uuid4())
    now = naive_utc_now()
    params = FormCreateParams(
        workflow_run_id=run_id,
        node_execution_id="exec-race-repo",
        resolved_form=ResolvedForm(title="Race", parts=(), actions=(), legacy_form_content=""),
        expiration_time=now + timedelta(hours=1),
        global_timeout_deadline=now + timedelta(days=1),
        run_gateway=RunGateway.ENTERPRISE,
        owner_ref=FormOwnerRef(node_id="review"),
    )
    with sqlite_session_factory.begin() as session:
        repo = SQLAlchemyFormRepository(session, tenant_id, app_id)
        first, created_first = repo.create_form_if_absent(params)
        second, created_second = repo.create_form_if_absent(params)
    assert created_first is True
    assert created_second is False
    assert second.id == first.id

    service = HumanInputFormService(
        session_factory=sqlite_session_factory,
        context=FormExecutionContext(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_run_id=run_id,
            global_timeout_deadline=now + timedelta(days=1),
            initiator=None,
            debugging_account_id=None,
            run_gateway=RunGateway.ENTERPRISE,
            owner_ref=FormOwnerRef(node_id="review"),
        ),
    )
    node_data = HumanInputNodeData.model_validate(
        {
            "title": "Approve",
            "form_content": "Review",
            "inputs": [],
            "user_actions": [{"id": "approve", "title": "Approve"}],
            "timeout": 1,
            "timeout_unit": "hour",
            "recipients_spec": [{"type": "onetime_email", "email": "reviewer@example.com"}],
            "message_template": {"subject": "Approve", "body": "Review {{#url#}}"},
            "debug_mode": {"enabled": False, "channels": []},
        }
    )
    winner = service.prepare_form(
        node_execution_id="exec-race-service",
        node_data=node_data,
        variable_pool=VariablePool(),
    )
    assert isinstance(winner, CreatedForm)

    # Simulate a concurrent prepare that read `get_form() -> None` before the winner committed.
    monkeypatch.setattr(SQLAlchemyFormRepository, "get_form", lambda *_args, **_kwargs: None)
    loser = service.prepare_form(
        node_execution_id="exec-race-service",
        node_data=node_data,
        variable_pool=VariablePool(),
    )
    assert isinstance(loser, PreparedForm)
    assert loser.form.id == winner.form.id

    from sqlalchemy import select

    with sqlite_session_factory() as session:
        recipients = session.scalars(
            select(HumanInputRecipient).where(HumanInputRecipient.form_id == winner.form.id)
        ).all()
    assert len(recipients) == 1
