"""Exercise the served AppDeploy contract over the existing v2 services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NoReturn
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from flask import Flask
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import bp
from core.helper import encrypter
from core.human_input_v2.shared.values import TenantId
from enums import DeploymentEdition
from extensions.ext_application_services import _build_file_grant_service
from libs.datetime_utils import naive_utc_now, to_utc_timestamp
from models.enums import EndUserType
from models.human_input_v2 import AuditEventType, HumanInputAuditEvent, HumanInputForm
from models.model import AppMode, EndUser
from repositories.file.file_grant_repository import FileGrantRepository
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.entities.file_grant_entities import FileGrantOwnerRequest
from services.file_adapters import build_file_service
from services.file_grant_service import FileGrantService
from services.human_input_file_upload_service import InvalidUploadTokenError
from services.human_input_v2.file_upload_service import V2_UPLOAD_TOKEN_PREFIX, HumanInputV2FileUploadService
from services.human_input_v2.submission_service import (
    HumanInputFormError,
    HumanInputFormErrorCode,
    HumanInputSubmissionService,
    ServiceAPIFormActor,
    WebAppFormActor,
)
from services.remote_file_service import RemoteFileService
from tests.helpers.unit.model_factories import make_app, make_tenant


@dataclass(frozen=True, slots=True)
class _FileGrantApplicationServices:
    file_grants: FileGrantService | _UnusedFileGrants


class _UnusedFileGrants:
    def ensure_owner(self, request: FileGrantOwnerRequest) -> NoReturn:
        del request
        raise AssertionError("unexpected file owner request")


class _StatementCounter:
    def __init__(self) -> None:
        self.call_count = 0

    def __call__(self, *args: object) -> None:
        del args
        self.call_count += 1


@pytest.mark.parametrize("caller", ["web_app", "service_api"])
def test_prepare_replay_submit_and_expire(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    tenant = make_tenant(tenant_id=str(uuid4()))
    app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, mode=AppMode.WORKFLOW)
    end_user = EndUser(
        id=str(uuid4()), tenant_id=tenant.id, app_id=app.id, type=EndUserType.BROWSER, session_id="appdeploy"
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([tenant, app, end_user])
    monkeypatch.setattr("core.db.session_factory.session_factory.create_session", sqlite_session_factory)
    monkeypatch.setattr("core.db.session_factory.session_factory.get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "hitl-contract-key")
    monkeypatch.setattr(dify_config, "SECRET_KEY", "upload-contract-signing-key-long-enough")
    repository = FileGrantRepository(session_factory=sqlite_session_factory)
    file_grants = _build_file_grant_service(
        repository=repository, files=build_file_service(session_factory=sqlite_session_factory)
    )
    monkeypatch.setattr(
        "controllers.inner_api.app.human_input.application_services",
        lambda: _FileGrantApplicationServices(file_grants=file_grants),
    )
    monkeypatch.setattr(
        "services.enterprise.human_input_run_gateway.EnterpriseRequest.send_request",
        lambda *_args, **_kwargs: {"state": "paused", "has_checkpoint": True},
    )
    monkeypatch.setattr(
        "services.human_input_v2.im_card_service.HumanInputIMCardService.enqueue_updates", lambda *_args: None
    )
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _, token: cipher.encrypt(token.encode()).decode())
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _, token: cipher.decrypt(token.encode()).decode())
    flask_app = Flask(__name__)
    flask_app.register_blueprint(bp)
    client = flask_app.test_client()
    headers = {"X-Inner-Api-Key": "hitl-contract-key"}
    run_id = str(uuid4())
    base = f"/inner/api/enterprise/apps/{app.id}/workflow-runs/{run_id}/human-input-forms"
    node: dict[str, object] = {
        "title": "Approve",
        "form_content": "Review {{#start.reviewer#}} {{#$output.note#}}",
        "inputs": [{"type": "paragraph", "output_variable_name": "note"}],
        "user_actions": [{"id": "approve", "title": "Approve"}],
        "recipients_spec": [{"type": "initiator"}],
        "message_template": {"subject": "Review", "body": "Open {{#url#}}"},
        "debug_mode": {"enabled": False, "channels": []},
    }
    payload: dict[str, object] = {
        "owner_ref": {"environment_id": "env", "deployment_id": "deploy", "revision_id": "rev"},
        "node_execution_id": str(uuid4()),
        "node_id": "approval",
        "form_version": "2",
        "node_data": node,
        "variables": {"start.sys.user_id": "system-user-17", "start.reviewer": "reviewer-42"},
        "initiator": {"type": "end_user", "id": end_user.id},
        "run_created_at": (naive_utc_now() - timedelta(hours=1)).isoformat(),
    }
    raw_user = "customer/email@example.com:原始用户"
    if caller == "service_api":
        payload["initiator"] = {"type": "end_user", "id": raw_user, "source": "service_api"}
    payload["file_owner_subject"] = "   "
    assert client.post(base + ":prepare", json=payload, headers=headers).status_code == 400
    subject = "minted-run-subject"
    payload["file_owner_subject"] = subject
    payload["file_owner_is_anonymous"] = False
    response = client.post(base + ":prepare", json=payload, headers=headers)
    assert response.status_code == 200, response.get_json()
    assert (
        repository.get_subject(
            tenant_id=tenant.id, app_id=app.id, session_id=FileGrantService.session_id_for_subject(subject)
        )
        is not None
    )
    conflicting_subject = "different-run-subject"
    conflict = client.post(
        base + ":prepare", json={**payload, "file_owner_subject": conflicting_subject}, headers=headers
    )
    assert conflict.status_code == 400
    assert (
        repository.get_subject(
            tenant_id=tenant.id, app_id=app.id, session_id=FileGrantService.session_id_for_subject(conflicting_subject)
        )
        is None
    )
    prepared = response.get_json()
    prepared_form_id = prepared["form_id"]
    with sqlite_session_factory() as session:
        persisted = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id).get_form_by_id(prepared_form_id)
    assert persisted is not None
    assert persisted.owner_ref is not None
    assert persisted.owner_ref.file_owner_subject == subject
    origin = datetime.fromisoformat(str(payload["run_created_at"]))
    assert persisted.global_timeout_deadline == origin + timedelta(
        seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS
    )
    assert prepared["global_timeout_deadline"] == to_utc_timestamp(persisted.global_timeout_deadline)
    batch_path = "/inner/api/enterprise/human-input-forms:batchStatus"
    ref = {"form_id": persisted.id, "tenant_id": tenant.id, "app_id": app.id, "workflow_run_id": run_id}
    assert client.post(batch_path, json={"forms": [ref]}).status_code == 401
    for field in ("tenant_id", "app_id", "workflow_run_id", "form_id"):
        unknown = {**ref, field: str(uuid4())}
        assert client.post(batch_path, json={"forms": [unknown]}, headers=headers).get_json() == {"statuses": {}}
    batch = {"forms": [ref, {**ref, "form_id": str(uuid4())}]}
    assert client.post(batch_path, json=batch, headers=headers).get_json() == {"statuses": {persisted.id: "waiting"}}
    prepared_event = prepared["event"]
    assert prepared_event["node_id"] == "approval"
    assert prepared_event["node_title"] == "Approve"
    assert prepared_event["form_version"] == "2"
    assert prepared_event["approval_channels"] == []
    assert "reviewer-42" in prepared_event["form_content"]
    assert client.post(base + ":prepare", json=payload, headers=headers).get_json() == prepared
    replay = client.get(base, headers=headers)
    assert replay.status_code == 200
    extra = replay.get_json()["data"][0]["extra_content"]
    assert extra["workflow_run_id"] == run_id
    assert extra["submitted"] is False
    assert extra["form_definition"]["form_version"] == "2"
    token = prepared["form_token"]
    form_base = f"/inner/api/enterprise/apps/{app.id}/human-input-forms/{token}"
    query = f"?caller={caller}&end_user_id={end_user.id if caller == 'web_app' else raw_user}"
    definition = client.get(form_base + query, headers=headers)
    assert definition.status_code == 200
    definition_json = definition.get_json()
    if caller == "service_api":
        assert "form_version" not in definition_json
        assert definition_json["inputs"][0]["default"] is None
    else:
        assert definition_json["form_version"] == "2"
        paragraph_parts = [
            part for part in definition_json["resolved_form"]["parts"] if part["type"] == "paragraph_input"
        ]
        assert len(paragraph_parts) == 1
        assert "default_value" in paragraph_parts[0]
        assert "resolved_default_value" not in paragraph_parts[0]
        assert "default_config" not in paragraph_parts[0]
    # Native Dify Service API and Web App endpoints must not accept Enterprise forms.
    native_service = HumanInputSubmissionService(session_factory=sqlite_session_factory)
    with pytest.raises(HumanInputFormError) as native_api_err:
        native_service.get_service_api_form(actor=ServiceAPIFormActor(TenantId(tenant.id), app.id), form_token=token)
    assert native_api_err.value.code == HumanInputFormErrorCode.NOT_FOUND
    with pytest.raises(HumanInputFormError) as native_web_err:
        native_service.get_web_app_form(
            actor=WebAppFormActor(TenantId(tenant.id), app.id, end_user.id), form_token=token
        )
    assert native_web_err.value.code == HumanInputFormErrorCode.NOT_FOUND
    with sqlite_session_factory() as session:
        views_after_get = [
            ev
            for ev in session.scalars(
                select(HumanInputAuditEvent).where(HumanInputAuditEvent.form_id == persisted.id)
            ).all()
            if ev.payload.type == AuditEventType.FORM_VIEW
        ]
    assert len(views_after_get) == 1
    files = build_file_service(session_factory=sqlite_session_factory)
    uploads = HumanInputV2FileUploadService(
        session_factory=sqlite_session_factory, files=files, remote_files=RemoteFileService(files=files)
    )
    monkeypatch.setattr("controllers.inner_api.app.human_input.build_file_upload_service", lambda: uploads)
    upload_body = {"caller": caller, "end_user_id": end_user.id if caller == "web_app" else raw_user}
    upload_path = form_base + ":uploadToken"
    assert client.post(upload_path, json=upload_body).status_code == 401
    assert client.post(upload_path, json={"caller": "unknown"}, headers=headers).status_code == 400
    if caller == "web_app":
        assert (
            client.post(upload_path, json={"caller": caller, "end_user_id": str(uuid4())}, headers=headers).status_code
            == 404
        )
    upload_response = client.post(upload_path, json=upload_body, headers=headers)
    assert upload_response.status_code == 200, upload_response.get_json()
    with sqlite_session_factory() as session:
        views_after_upload_token = [
            ev
            for ev in session.scalars(
                select(HumanInputAuditEvent).where(HumanInputAuditEvent.form_id == persisted.id)
            ).all()
            if ev.payload.type == AuditEventType.FORM_VIEW
        ]
    assert len(views_after_upload_token) == 1
    upload_json = upload_response.get_json()
    grant = upload_json["upload_token"]
    assert grant.startswith(V2_UPLOAD_TOKEN_PREFIX)
    assert upload_json["expires_at"] == int(
        min(persisted.expiration_time, persisted.global_timeout_deadline).timestamp()
    )
    context = uploads.validate_upload_token(grant)
    assert context.owner.id != end_user.id
    assert context.form.id == persisted.id
    with sqlite_session_factory.begin() as session:
        session.get_one(EndUser, context.owner.id).type = EndUserType.TRIGGER
    with pytest.raises(InvalidUploadTokenError):
        uploads.validate_upload_token(grant)
    assert client.post(upload_path, json=upload_body, headers=headers).status_code == 403
    with sqlite_session_factory.begin() as session:
        session.get_one(EndUser, context.owner.id).type = EndUserType.APP_DEPLOY
    submit = {
        "caller": caller,
        "end_user_id": end_user.id if caller == "web_app" else raw_user,
        "action": "approve",
        "inputs": {"note": "OK"},
    }
    monkeypatch.setattr(
        "services.enterprise.human_input_run_gateway.EnterpriseRequest.send_request",
        lambda *_args, **_kwargs: {"state": "stopped", "has_checkpoint": True},
    )
    rejected = client.post(form_base + ":submit", json=submit, headers=headers)
    if caller == "service_api":
        assert rejected.status_code == 412
        rejected_json = rejected.get_json()
        assert rejected_json["code"] == "human_input_form_expired"
        assert persisted.id in rejected_json["message"]
    else:
        assert rejected.status_code == 409
    with sqlite_session_factory() as session:
        waiting = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id).get_form_by_id(prepared_form_id)
    assert waiting is not None
    assert waiting.status.value == "waiting"
    monkeypatch.setattr(
        "services.enterprise.human_input_run_gateway.EnterpriseRequest.send_request",
        lambda *_args, **_kwargs: {"state": "paused", "has_checkpoint": True},
    )
    response = client.post(form_base + ":submit", json=submit, headers=headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"workflow_run_id": run_id}
    assert client.post(batch_path, json=batch, headers=headers).get_json() == {"statuses": {persisted.id: "submitted"}}
    assert client.post(upload_path, json=upload_body, headers=headers).status_code == (
        412 if caller == "service_api" else 409
    )
    with pytest.raises(HumanInputFormError):
        uploads.validate_upload_token(grant)
    result = client.post(base + ":prepare", json=payload, headers=headers)
    result_json = result.get_json()
    assert result_json["outputs"]["note"] == "OK"
    assert result_json["edge_source_handle"] == "approve"
    waiting_events: dict[str, dict[str, object]] = {}
    for index in range(2):
        another = {**payload, "node_id": f"approval-{index}", "node_execution_id": str(uuid4())}
        waiting_form = client.post(base + ":prepare", json=another, headers=headers).get_json()
        waiting_events[waiting_form["form_id"]] = waiting_form["event"]
    with sqlite_session_factory() as session:
        engine = session.get_bind()
    statements = _StatementCounter()
    event.listen(engine, "before_cursor_execute", statements)
    try:
        replayed = client.get(base, headers=headers).get_json()["data"]
    finally:
        event.remove(engine, "before_cursor_execute", statements)
    assert statements.call_count == 3  # app, run forms, deliveries for the entire run
    by_id = {item["form_id"]: item for item in replayed}
    assert by_id.keys() == {persisted.id, *waiting_events}
    for form_id, expected in waiting_events.items():
        assert by_id[form_id]["event"] == expected
        assert by_id[form_id]["extra_content"]["form_definition"]["form_token"] == expected["form_token"]
    extra = by_id[persisted.id]["extra_content"]
    assert extra["submitted"] is True
    assert extra["form_definition"]["display_in_ui"] is False
    assert extra["form_definition"]["form_token"] is None
    assert extra["form_submission_data"]["submitted_data"] == {"note": "OK"}
    assert client.post(form_base + ":submit", json=submit, headers=headers).status_code == (
        412 if caller == "service_api" else 409
    )
    assert client.post(base + ":expire", headers=headers).status_code == 200
    assert client.post(base + ":expire", headers=headers).status_code == 200
    with sqlite_session_factory() as session:
        submitted_form = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id).get_form_by_id(prepared_form_id)
    assert submitted_form is not None
    assert submitted_form.submission is not None

    # Stop a second waiting run and retry the same delivery after response loss.
    stopped_base = base.replace(run_id, str(uuid4()))
    stopped_payload = {**payload, "node_execution_id": str(uuid4())}
    # Cleanup before a form exists leaves no run state that blocks a later prepare.
    assert client.post(stopped_base + ":expire", headers=headers).status_code == 200
    stopped = client.post(stopped_base + ":prepare", json=stopped_payload, headers=headers)
    assert stopped.status_code == 200, stopped.get_json()
    stopped_json = stopped.get_json()
    assert stopped_json["status"] == "waiting"
    assert client.post(stopped_base + ":expire", headers=headers).status_code == 200
    assert client.post(stopped_base + ":expire", headers=headers).status_code == 200
    with sqlite_session_factory() as session:
        expired = SQLAlchemyFormRepository(session, TenantId(tenant.id), app.id).get_form_by_id(stopped_json["form_id"])
    assert expired is not None
    assert expired.status.value == "expired"
    replayed_expired = client.post(stopped_base + ":prepare", json=stopped_payload, headers=headers)
    assert replayed_expired.status_code == 200, replayed_expired.get_json()
    replayed_expired_json = replayed_expired.get_json()
    assert replayed_expired_json["form_id"] == expired.id
    assert replayed_expired_json["status"] == "expired"
    assert replayed_expired_json["form_token"] is None

    missing_base = base.replace(app.id, str(uuid4()))
    assert client.post(missing_base + ":expire", headers=headers).status_code == 404
    assert client.post(missing_base + ":prepare", json=payload, headers=headers).status_code == 404


def test_prepare_rejects_v1_form_version_without_writes(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AppDeploy Inner API rejects legacy v1 form payloads at the boundary with no side effects."""
    tenant = make_tenant(tenant_id=str(uuid4()))
    app = make_app(app_id=str(uuid4()), tenant_id=tenant.id, mode=AppMode.WORKFLOW)
    with sqlite_session_factory.begin() as session:
        session.add_all([tenant, app])
    monkeypatch.setattr("core.db.session_factory.session_factory.create_session", sqlite_session_factory)
    monkeypatch.setattr("core.db.session_factory.session_factory.get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "hitl-contract-key")
    monkeypatch.setattr(
        "controllers.inner_api.app.human_input.application_services",
        lambda: _FileGrantApplicationServices(file_grants=_UnusedFileGrants()),
    )
    flask_app = Flask(__name__)
    flask_app.register_blueprint(bp)
    client = flask_app.test_client()
    headers = {"X-Inner-Api-Key": "hitl-contract-key"}
    run_id = str(uuid4())
    base = f"/inner/api/enterprise/apps/{app.id}/workflow-runs/{run_id}/human-input-forms"
    payload: dict[str, object] = {
        "owner_ref": {"environment_id": "env", "deployment_id": "deploy", "revision_id": "rev"},
        "node_execution_id": str(uuid4()),
        "node_id": "approval",
        "form_version": "1",
        "node_data": {
            "title": "Approve",
            "form_content": "{{#$output.note#}}",
            "inputs": [{"type": "paragraph", "output_variable_name": "note"}],
            "user_actions": [{"id": "approve", "title": "Approve"}],
            "delivery_methods": [{"type": "webapp", "enabled": True, "id": str(uuid4())}],
        },
        "variables": {},
        "file_owner_subject": "v1-should-not-provision",
        "run_created_at": naive_utc_now().isoformat(),
    }
    response = client.post(base + ":prepare", json=payload, headers=headers)
    assert response.status_code == 400
    with sqlite_session_factory() as session:
        assert session.scalars(select(HumanInputForm)).all() == []
        assert session.scalars(select(EndUser)).all() == []
