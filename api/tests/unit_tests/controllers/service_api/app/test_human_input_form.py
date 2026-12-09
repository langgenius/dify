"""Unit tests for Service API human input form endpoints."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask, request
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from controllers.common.human_input import HumanInputFormSubmitPayload
from controllers.service_api.app.human_input_form import WorkflowHumanInputFormApi
from core.workflow.human_input_adapter import DeliveryMethodType
from core.workflow.nodes.human_input.entities import FormDefinition, ParagraphInputConfig, UserActionConfig
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from models.enums import EndUserType
from models.human_input import HumanInputDelivery, HumanInputForm, HumanInputFormRecipient, RecipientType
from models.model import App, AppMode, EndUser


def _app() -> App:
    return App(
        id="app-1",
        tenant_id="tenant-1",
        name="Service API app",
        description="",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


def _end_user() -> EndUser:
    return EndUser(
        id="end-user-1",
        tenant_id="tenant-1",
        app_id="app-1",
        type=EndUserType.SERVICE_API,
        external_user_id="external-user-1",
        name="Service API user",
        session_id="session-1",
    )


def _configure_service(
    monkeypatch: pytest.MonkeyPatch,
    service_mock: Mock,
) -> None:
    workflow_module = sys.modules["controllers.service_api.app.human_input_form"]
    monkeypatch.setattr(workflow_module, "ServiceAPIHumanInputService", lambda _session_maker: service_mock)


class TestWorkflowHumanInputFormApi:
    def test_get_success(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        definition = SimpleNamespace(
            model_dump=lambda **_kwargs: {
                "rendered_content": "Rendered form content",
                "inputs": [{"output_variable_name": "name"}],
                "default_values": {"name": "Alice", "age": 30, "meta": {"k": "v"}},
                "user_actions": [{"id": "approve", "title": "Approve"}],
            }
        )
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=RecipientType.STANDALONE_WEB_APP,
            expiration_time=datetime(2099, 1, 1, tzinfo=UTC),
            get_definition=lambda: definition,
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        service_mock.resolve_form_inputs.return_value = [
            SimpleNamespace(model_dump=lambda **_kwargs: {"output_variable_name": "name"})
        ]
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.get)
        app_model = _app()

        with app.test_request_context("/form/human_input/token-1", method="GET"):
            response = handler(api, app_model=app_model, form_token="token-1")

        payload = json.loads(response.get_data(as_text=True))
        assert payload == {
            "form_content": "Rendered form content",
            "inputs": [{"output_variable_name": "name"}],
            "resolved_default_values": {"name": "Alice", "age": "30", "meta": '{"k": "v"}'},
            "user_actions": [{"id": "approve", "title": "Approve"}],
            "expiration_time": int(form.expiration_time.timestamp()),
        }
        service_mock.get_form_by_token.assert_called_once_with("token-1")
        service_mock.resolve_form_inputs.assert_called_once_with(form)
        service_mock.ensure_form_active.assert_called_once_with(form)

    def test_get_resolves_runtime_select_values(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        definition = SimpleNamespace(
            model_dump=lambda **_kwargs: {
                "rendered_content": "Rendered form content",
                "inputs": [
                    {
                        "output_variable_name": "decision",
                        "option_source": {"type": "variable", "selector": ["start", "options"], "value": []},
                    }
                ],
                "default_values": {},
                "user_actions": [{"id": "approve", "title": "Approve"}],
            }
        )
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=RecipientType.STANDALONE_WEB_APP,
            expiration_time=datetime(2099, 1, 1, tzinfo=UTC),
            get_definition=lambda: definition,
        )
        resolved_input = SimpleNamespace(
            model_dump=lambda **_kwargs: {
                "output_variable_name": "decision",
                "option_source": {"type": "variable", "selector": ["start", "options"], "value": ["approve", "reject"]},
            }
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        service_mock.resolve_form_inputs.return_value = [resolved_input]
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.get)
        app_model = _app()

        with app.test_request_context("/form/human_input/token-1", method="GET"):
            response = handler(api, app_model=app_model, form_token="token-1")

        payload = json.loads(response.get_data(as_text=True))
        assert payload["inputs"][0]["option_source"]["value"] == ["approve", "reject"]
        service_mock.resolve_form_inputs.assert_called_once_with(form)

    def test_get_form_not_in_app(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        form = SimpleNamespace(
            app_id="another-app",
            tenant_id="tenant-1",
            expiration_time=datetime(2099, 1, 1, tzinfo=UTC),
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.get)
        app_model = _app()

        with app.test_request_context("/form/human_input/token-1", method="GET"):
            with pytest.raises(NotFound):
                handler(api, app_model=app_model, form_token="token-1")

    @pytest.mark.parametrize(
        "recipient_type",
        [
            RecipientType.CONSOLE,
            RecipientType.BACKSTAGE,
            RecipientType.EMAIL_MEMBER,
            RecipientType.EMAIL_EXTERNAL,
        ],
    )
    def test_get_rejects_non_service_api_recipient_types(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        recipient_type: RecipientType,
    ) -> None:
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=recipient_type,
            expiration_time=datetime(2099, 1, 1, tzinfo=UTC),
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.get)
        app_model = _app()

        with app.test_request_context("/form/human_input/token-1", method="GET"):
            with pytest.raises(NotFound):
                handler(api, app_model=app_model, form_token="token-1")

        service_mock.ensure_form_active.assert_not_called()

    def test_post_success(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=RecipientType.STANDALONE_WEB_APP,
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.post)
        app_model = _app()
        end_user = _end_user()

        with app.test_request_context(
            "/form/human_input/token-1",
            method="POST",
            json={"inputs": {"name": "Alice"}, "action": "approve", "user": "external-1"},
        ):
            payload = HumanInputFormSubmitPayload.model_validate(request.get_json() or {})
            response, status = handler(api, payload, app_model=app_model, end_user=end_user, form_token="token-1")

        assert response == {}
        assert status == 200
        service_mock.submit_form_by_token.assert_called_once_with(
            recipient_type=RecipientType.STANDALONE_WEB_APP,
            form_token="token-1",
            selected_action_id="approve",
            form_data={"name": "Alice"},
            submission_end_user_id="end-user-1",
        )

    def test_post_accepts_select_file_and_file_list_inputs(self, app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=RecipientType.STANDALONE_WEB_APP,
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.post)
        app_model = _app()
        end_user = _end_user()
        inputs = {
            "decision": "approve",
            "attachment": {
                "transfer_method": "local_file",
                "upload_file_id": "4e0d1b87-52f2-49f6-b8c6-95cd9c954b3e",
                "type": "document",
            },
            "attachments": [
                {
                    "transfer_method": "local_file",
                    "upload_file_id": "1a77f0df-c0e6-461c-987c-e72526f341ee",
                    "type": "document",
                },
                {
                    "transfer_method": "remote_url",
                    "url": "https://example.com/report.pdf",
                    "type": "document",
                },
            ],
        }

        with app.test_request_context(
            "/form/human_input/token-1",
            method="POST",
            json={"inputs": inputs, "action": "approve", "user": "external-1"},
        ):
            payload = HumanInputFormSubmitPayload.model_validate(request.get_json() or {})
            response, status = handler(api, payload, app_model=app_model, end_user=end_user, form_token="token-1")

        assert response == {}
        assert status == 200
        service_mock.submit_form_by_token.assert_called_once_with(
            recipient_type=RecipientType.STANDALONE_WEB_APP,
            form_token="token-1",
            selected_action_id="approve",
            form_data=inputs,
            submission_end_user_id="end-user-1",
        )

    def test_submit_payload_schema_documents_select_file_and_file_list_inputs(self) -> None:
        schema = HumanInputFormSubmitPayload.model_json_schema()

        inputs_schema = schema["properties"]["inputs"]
        assert "select input" in inputs_schema["description"]
        examples = inputs_schema["examples"]
        assert examples[0]["decision"] == "approve"
        assert examples[0]["attachment"]["transfer_method"] == "local_file"
        assert examples[0]["attachment"]["upload_file_id"] == "4e0d1b87-52f2-49f6-b8c6-95cd9c954b3e"
        assert examples[0]["attachments"][1]["transfer_method"] == "remote_url"

    @pytest.mark.parametrize(
        "recipient_type",
        [
            RecipientType.CONSOLE,
            RecipientType.BACKSTAGE,
            RecipientType.EMAIL_MEMBER,
            RecipientType.EMAIL_EXTERNAL,
        ],
    )
    def test_post_rejects_non_service_api_recipient_types(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        recipient_type: RecipientType,
    ) -> None:
        form = SimpleNamespace(
            app_id="app-1",
            tenant_id="tenant-1",
            recipient_type=recipient_type,
        )
        service_mock = Mock()
        service_mock.get_form_by_token.return_value = form
        _configure_service(monkeypatch, service_mock)

        api = WorkflowHumanInputFormApi()
        handler = unwrap(api.post)
        app_model = _app()
        end_user = _end_user()

        with app.test_request_context(
            "/form/human_input/token-1",
            method="POST",
            json={"inputs": {"name": "Alice"}, "action": "approve", "user": "external-1"},
        ):
            payload = HumanInputFormSubmitPayload.model_validate(request.get_json() or {})
            with pytest.raises(NotFound):
                handler(api, payload, app_model=app_model, end_user=end_user, form_token="token-1")

        service_mock.submit_form_by_token.assert_not_called()


def _persist_service_api_form(
    sqlite_session_factory: sessionmaker[Session],
    *,
    form_id: str,
    tenant_id: str,
    app_id: str,
    access_token: str,
    definition: FormDefinition,
) -> None:
    form = HumanInputForm(
        id=form_id,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_run_id=None,
        conversation_id=None,
        node_id="node-1",
        form_kind=HumanInputFormKind.DELIVERY_TEST,
        form_definition=definition.model_dump_json(),
        rendered_content=definition.rendered_content,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        expiration_time=definition.expiration_time,
        status=HumanInputFormStatus.WAITING,
    )
    delivery = HumanInputDelivery(
        id=f"delivery-{form_id}",
        form_id=form_id,
        delivery_method_type=DeliveryMethodType.WEBAPP,
        channel_payload="{}",
    )
    recipient = HumanInputFormRecipient(
        id=f"recipient-{form_id}",
        form_id=form_id,
        delivery_id=delivery.id,
        recipient_type=RecipientType.STANDALONE_WEB_APP,
        recipient_payload=json.dumps({"TYPE": RecipientType.STANDALONE_WEB_APP}),
        access_token=access_token,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([form, delivery, recipient])


def test_get_reads_real_form_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    expiration = datetime(2099, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="Please review {{#$output.note#}}",
        rendered_content="Please review {{#$output.note#}}",
        inputs=[ParagraphInputConfig(output_variable_name="note")],
        default_values={"note": "ready"},
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        expiration_time=expiration,
    )
    _persist_service_api_form(
        sqlite_session_factory,
        form_id="service-api-form-get-1",
        tenant_id="tenant-1",
        app_id="app-1",
        access_token="service-api-get-token",
        definition=definition,
    )

    api = WorkflowHumanInputFormApi()
    handler = unwrap(api.get)
    app_model = _app()

    with app.test_request_context("/form/human_input/service-api-get-token", method="GET"):
        response = handler(api, app_model=app_model, form_token="service-api-get-token")

    payload = json.loads(response.get_data(as_text=True))
    assert payload["form_content"] == "Please review {{#$output.note#}}"
    assert payload["resolved_default_values"] == {"note": "ready"}
    assert [action["id"] for action in payload["user_actions"]] == ["approve"]
    assert payload["expiration_time"] == int(expiration.replace(tzinfo=None).timestamp())


def test_post_submits_real_form_via_session_factory(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    expiration = datetime(2099, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="Confirm {{#$output.note#}}",
        rendered_content="Confirm {{#$output.note#}}",
        inputs=[ParagraphInputConfig(output_variable_name="note")],
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        expiration_time=expiration,
    )
    _persist_service_api_form(
        sqlite_session_factory,
        form_id="service-api-form-post-1",
        tenant_id="tenant-1",
        app_id="app-1",
        access_token="service-api-post-token",
        definition=definition,
    )

    api = WorkflowHumanInputFormApi()
    handler = unwrap(api.post)
    app_model = _app()
    end_user = _end_user()

    with app.test_request_context(
        "/form/human_input/service-api-post-token",
        method="POST",
        json={"inputs": {"note": "looks good"}, "action": "approve", "user": "external-1"},
    ):
        payload = HumanInputFormSubmitPayload.model_validate(request.get_json() or {})
        response, status = handler(
            api, payload, app_model=app_model, end_user=end_user, form_token="service-api-post-token"
        )

    assert response == {}
    assert status == 200
    with sqlite_session_factory() as session:
        persisted = session.get(HumanInputForm, "service-api-form-post-1")
        assert persisted is not None
        assert persisted.status == HumanInputFormStatus.SUBMITTED
        assert persisted.selected_action_id == "approve"
        assert persisted.submission_end_user_id == end_user.id
        assert json.loads(persisted.submitted_data or "{}") == {"note": "looks good"}
