"""Unit tests for controllers.web.human_input_form endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

import controllers.web.human_input_form as human_input_module
from controllers.common.errors import NotFoundError
from controllers.web.error import WebFormRateLimitExceededError
from core.repositories.human_input_repository import HumanInputFormRecord
from core.workflow.nodes.human_input.entities import (
    FormDefinition,
    ParagraphInputConfig,
    SelectInputConfig,
    StringListSource,
)
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus, ValueSourceType
from models import Tenant
from models.account import TenantStatus
from models.enums import AppStatus, CustomizeTokenStrategy
from models.human_input import RecipientType
from models.model import App, AppMode, IconType, Site
from services.entities.feature_entities import FeatureModel
from services.human_input_service import Form, FormExpiredError

HumanInputFormApi = human_input_module.HumanInputFormApi
HumanInputFormUploadTokenApi = human_input_module.HumanInputFormUploadTokenApi

SQLITE_MODELS = (Tenant, App, Site)
pytestmark = [
    pytest.mark.usefixtures("sqlite_session"),
    pytest.mark.parametrize("sqlite_session", [SQLITE_MODELS], indirect=True),
]


@pytest.fixture
def app() -> Flask:
    """Configure a minimal Flask app for request contexts."""

    app = Flask(__name__)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def database_session(sqlite_session: Session) -> Session:
    """Return the shared SQLite session bound to core.db.session_factory."""

    return sqlite_session


def _persist_app_site(session: Session, *, include_site: bool = True) -> tuple[Tenant, App, Site | None]:
    tenant = Tenant(name="Tenant", plan="basic")
    tenant.custom_config_dict = {"remove_webapp_brand": True, "replace_webapp_logo": None}
    app_model = App(
        id=str(uuid4()),
        tenant_id=tenant.id,
        name="Human Input App",
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#fff",
        enable_site=True,
        enable_api=False,
    )
    site = None
    models: list[object] = [tenant, app_model]
    if include_site:
        site = Site(
            app_id=app_model.id,
            title="My Site",
            default_language="en",
            customize_token_strategy=CustomizeTokenStrategy.UUID,
            icon_type=IconType.EMOJI,
            icon="robot",
            icon_background="#fff",
            description="desc",
            input_placeholder="Ask the app",
            chat_color_theme="light",
            chat_color_theme_inverted=False,
            custom_disclaimer="",
            prompt_public=False,
            show_workflow_steps=True,
            use_icon_as_answer_icon=False,
        )
        models.append(site)
    session.add_all(models)
    session.commit()
    return tenant, app_model, site


def _public_form(
    recipient_type: RecipientType,
    *,
    tenant_id: str = "tenant-id",
    app_id: str = "app-id",
) -> Form:
    expiration = datetime(2099, 1, 1, tzinfo=UTC)
    return Form(
        HumanInputFormRecord(
            form_id="form-id",
            workflow_run_id=None,
            node_id="node-id",
            tenant_id=tenant_id,
            app_id=app_id,
            form_kind=HumanInputFormKind.DELIVERY_TEST,
            definition=FormDefinition(form_content="Approve", rendered_content="Approve", expiration_time=expiration),
            rendered_content="Approve",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            expiration_time=expiration,
            status=HumanInputFormStatus.WAITING,
            selected_action_id=None,
            submitted_data=None,
            submitted_at=None,
            submission_user_id=None,
            submission_end_user_id=None,
            completed_by_recipient_id=None,
            recipient_id="recipient-id",
            recipient_type=recipient_type,
            access_token="token-1",
        )
    )


@pytest.mark.parametrize(
    "recipient_type",
    [
        RecipientType.STANDALONE_WEB_APP,
        RecipientType.EMAIL_MEMBER,
        RecipientType.EMAIL_EXTERNAL,
        RecipientType.BACKSTAGE,
    ],
)
def test_get_form_includes_site(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, recipient_type: RecipientType
) -> None:
    """GET returns form definition merged with site payload."""

    expiration_time = datetime(2099, 1, 1, tzinfo=UTC)
    _, app_model, _ = _persist_app_site(database_session)

    class _FakeDefinition:
        def model_dump(self, mode: str | None = None) -> dict[str, object]:
            return {
                "form_content": "Raw content",
                "rendered_content": "Rendered {{#$output.name#}}",
                "inputs": [{"type": "text", "output_variable_name": "name", "default": None}],
                "default_values": {"name": "Alice", "age": 30, "meta": {"k": "v"}},
                "user_actions": [{"id": "approve", "title": "Approve", "button_style": "default"}],
            }

    class _FakeForm:
        def __init__(self, expiration: datetime):
            self.workflow_run_id: str | None = None
            self.app_id = app_model.id
            self.tenant_id = app_model.tenant_id
            self.expiration_time = expiration
            self.recipient_type = recipient_type

        def get_definition(self) -> _FakeDefinition:
            return _FakeDefinition()

    form = _FakeForm(expiration_time)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    # Patch service to return fake form.
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    resolved_input = ParagraphInputConfig(output_variable_name="name")
    service_mock.resolve_form_inputs.return_value = [resolved_input]
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    monkeypatch.setattr(
        human_input_module.FeatureService,
        "get_features",
        lambda tenant_id, **_kwargs: FeatureModel(can_replace_logo=True, webapp_copyright_enabled=True),
    )

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        response = HumanInputFormApi().get("token-1")

    body, status_code, headers = response
    assert status_code == 200
    assert headers == {"Cache-Control": "no-store"}
    assert set(body.keys()) == {
        "site",
        "form_content",
        "inputs",
        "resolved_default_values",
        "user_actions",
        "expiration_time",
        "app_disabled",
    }
    assert body["app_disabled"] is False
    assert body["form_content"] == "Rendered {{#$output.name#}}"
    assert body["inputs"] == [resolved_input.model_dump(mode="json")]
    assert body["resolved_default_values"] == {"name": "Alice", "age": "30", "meta": '{"k": "v"}'}
    assert body["user_actions"] == [{"id": "approve", "title": "Approve", "button_style": "default"}]
    assert body["expiration_time"] == int(expiration_time.timestamp())
    assert body["site"] == {
        "app_id": app_model.id,
        "mode": "chat",
        "end_user_id": None,
        "enable_site": True,
        "site": {
            "title": "My Site",
            "chat_color_theme": "light",
            "chat_color_theme_inverted": False,
            "icon_type": "emoji",
            "icon": "robot",
            "icon_background": "#fff",
            "icon_url": None,
            "description": "desc",
            "copyright": None,
            "privacy_policy": None,
            "input_placeholder": "Ask the app",
            "custom_disclaimer": "",
            "default_language": "en",
            "prompt_public": False,
            "show_workflow_steps": True,
            "use_icon_as_answer_icon": False,
        },
        "model_config": None,
        "plan": "basic",
        "can_replace_logo": True,
        "custom_config": {
            "remove_webapp_brand": True,
            "replace_webapp_logo": None,
        },
    }
    service_mock.get_form_by_token.assert_called_once_with("token-1")
    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_called_once_with("203.0.113.10")


def test_get_form_uses_runtime_select_options(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session
) -> None:
    """GET returns variable-backed select options resolved from runtime state."""

    expiration_time = datetime(2099, 1, 1, tzinfo=UTC)
    _, app_model, _ = _persist_app_site(database_session)
    configured_inputs = [
        {
            "type": "select",
            "output_variable_name": "decision",
            "option_source": {
                "type": "variable",
                "selector": ["start", "options"],
                "value": ["configured"],
            },
        }
    ]
    runtime_inputs = [
        SelectInputConfig(
            output_variable_name="decision",
            option_source=StringListSource(
                type=ValueSourceType.VARIABLE,
                selector=["start", "options"],
                value=["approve", "reject"],
            ),
        )
    ]

    class _FakeDefinition:
        def model_dump(self, mode: str | None = None) -> dict[str, object]:
            return {
                "form_content": "Raw content",
                "rendered_content": "Rendered",
                "inputs": configured_inputs,
                "default_values": {},
                "user_actions": [],
            }

    class _FakeForm:
        def __init__(self, expiration: datetime):
            self.workflow_run_id: str | None = None
            self.app_id = app_model.id
            self.tenant_id = app_model.tenant_id
            self.recipient_type = RecipientType.STANDALONE_WEB_APP
            self.expiration_time = expiration

        def get_definition(self) -> _FakeDefinition:
            return _FakeDefinition()

    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    form = _FakeForm(expiration_time)
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    service_mock.resolve_form_inputs.return_value = runtime_inputs
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    def mock_get_features(tenant_id: str, exclude_vector_space: bool = False) -> FeatureModel:
        return FeatureModel(can_replace_logo=True)

    monkeypatch.setattr(human_input_module.FeatureService, "get_features", mock_get_features)

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        response = HumanInputFormApi().get("token-1")

    body, status_code, headers = response
    assert status_code == 200
    assert headers == {"Cache-Control": "no-store"}
    assert body["inputs"] == [input_config.model_dump(mode="json") for input_config in runtime_inputs]
    service_mock.resolve_form_inputs.assert_called_once_with(form)


@pytest.mark.parametrize(
    "recipient_type",
    [
        RecipientType.STANDALONE_WEB_APP,
        RecipientType.EMAIL_MEMBER,
        RecipientType.EMAIL_EXTERNAL,
        RecipientType.BACKSTAGE,
    ],
)
def test_create_upload_token_returns_token_and_form_expiration(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session, recipient_type: RecipientType
) -> None:
    """POST returns a HITL upload token for an active form token."""

    form = _public_form(recipient_type)
    monkeypatch.setattr(human_input_module.HumanInputService, "get_form_by_token", lambda self, token: form)
    expiration_time = datetime(2099, 1, 1, tzinfo=UTC)
    service_mock = MagicMock()
    service_mock.issue_upload_token.return_value = SimpleNamespace(
        upload_token="hitl_upload_token-1",
        expires_at=expiration_time,
    )
    monkeypatch.setattr(
        human_input_module,
        "application_services",
        lambda: SimpleNamespace(human_input_file_uploads=service_mock),
    )

    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_UPLOAD_TOKEN_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    with app.test_request_context("/api/form/human_input/token-1/upload-token", method="POST"):
        result, status = HumanInputFormUploadTokenApi().post("token-1")

    assert status == 200
    assert result == {
        "upload_token": "hitl_upload_token-1",
        "expires_at": int(expiration_time.timestamp()),
    }
    service_mock.issue_upload_token.assert_called_once_with("token-1")
    limiter_mock.increment_rate_limit.assert_called_once_with("203.0.113.10")


def test_get_form_rejects_console_tokens(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session
) -> None:
    """Console tokens cannot disclose a form through the public Web API."""

    expiration_time = datetime(2099, 1, 2, tzinfo=UTC)
    _, app_model, _ = _persist_app_site(database_session)

    class _FakeDefinition:
        def model_dump(self, mode: str | None = None) -> dict[str, object]:
            return {
                "form_content": "Raw content",
                "rendered_content": "Rendered",
                "inputs": [],
                "default_values": {},
                "user_actions": [],
            }

    class _FakeForm:
        def __init__(self, expiration: datetime):
            self.workflow_run_id: str | None = None
            self.app_id = app_model.id
            self.tenant_id = app_model.tenant_id
            self.expiration_time = expiration
            self.recipient_type = RecipientType.CONSOLE

        def get_definition(self) -> _FakeDefinition:
            return _FakeDefinition()

    form = _FakeForm(expiration_time)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    service_mock.resolve_form_inputs.return_value = list[object]()
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    monkeypatch.setattr(
        human_input_module.FeatureService,
        "get_features",
        lambda tenant_id, **_kwargs: FeatureModel(can_replace_logo=True, webapp_copyright_enabled=True),
    )

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        with pytest.raises(NotFoundError):
            HumanInputFormApi().get("token-1")
    service_mock.ensure_form_active.assert_not_called()
    service_mock.resolve_form_inputs.assert_not_called()


def test_get_form_raises_forbidden_when_site_missing(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session
) -> None:
    """GET raises Forbidden if site cannot be resolved."""

    expiration_time = datetime(2099, 1, 3, tzinfo=UTC)
    _, app_model, _ = _persist_app_site(database_session, include_site=False)

    class _FakeDefinition:
        def model_dump(self, mode: str | None = None) -> dict[str, object]:
            return {
                "form_content": "Raw content",
                "rendered_content": "Rendered",
                "inputs": [],
                "default_values": {},
                "user_actions": [],
            }

    class _FakeForm:
        recipient_type = RecipientType.STANDALONE_WEB_APP

        def __init__(self, expiration: datetime):
            self.workflow_run_id: str | None = None
            self.app_id = app_model.id
            self.tenant_id = app_model.tenant_id
            self.expiration_time = expiration

        def get_definition(self) -> _FakeDefinition:
            return _FakeDefinition()

    form = _FakeForm(expiration_time)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        with pytest.raises(Forbidden):
            HumanInputFormApi().get("token-1")
    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_called_once_with("203.0.113.10")


def test_get_form_raises_forbidden_when_tenant_archived(
    monkeypatch: pytest.MonkeyPatch, app: Flask, database_session: Session
) -> None:
    """GET raises Forbidden when the app's tenant is archived."""

    expiration_time = datetime(2099, 1, 3, tzinfo=UTC)
    tenant, app_model, _ = _persist_app_site(database_session)
    tenant.status = TenantStatus.ARCHIVE
    database_session.commit()

    class _FakeDefinition:
        def model_dump(self, mode: str | None = None) -> dict[str, object]:
            return {
                "form_content": "Raw content",
                "rendered_content": "Rendered",
                "inputs": [],
                "default_values": {},
                "user_actions": [],
            }

    class _FakeForm:
        recipient_type = RecipientType.STANDALONE_WEB_APP

        def __init__(self, expiration: datetime) -> None:
            self.workflow_run_id: str | None = None
            self.app_id: str = app_model.id
            self.tenant_id: str = app_model.tenant_id
            self.expiration_time: datetime = expiration

        def get_definition(self) -> _FakeDefinition:
            return _FakeDefinition()

    form = _FakeForm(expiration_time)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        with pytest.raises(Forbidden):
            HumanInputFormApi().get("token-1")


@pytest.mark.parametrize(
    "recipient_type",
    [
        RecipientType.STANDALONE_WEB_APP,
        RecipientType.EMAIL_MEMBER,
        RecipientType.EMAIL_EXTERNAL,
        RecipientType.BACKSTAGE,
    ],
)
def test_submit_form_accepts_public_tokens(
    monkeypatch: pytest.MonkeyPatch, app: Flask, recipient_type: RecipientType
) -> None:
    """Web, email, and temporary Backstage links can submit through the public API."""

    form = _public_form(recipient_type)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_SUBMIT_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context(
        "/api/form/human_input/token-1",
        method="POST",
        json={"inputs": {"content": "ok"}, "action": "approve"},
    ):
        response, status = HumanInputFormApi().post("token-1")

    assert status == 200
    assert response == {}
    service_mock.submit_form_by_token.assert_called_once_with(
        recipient_type=recipient_type,
        form_token="token-1",
        selected_action_id="approve",
        form_data={"content": "ok"},
        submission_end_user_id=None,
    )
    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_called_once_with("203.0.113.10")


def test_submit_form_rate_limited(monkeypatch: pytest.MonkeyPatch, app: Flask) -> None:
    """POST rejects submissions when rate limit is exceeded."""

    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = True
    monkeypatch.setattr(human_input_module, "_FORM_SUBMIT_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = None
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context(
        "/api/form/human_input/token-1",
        method="POST",
        json={"inputs": {"content": "ok"}, "action": "approve"},
    ):
        with pytest.raises(WebFormRateLimitExceededError):
            HumanInputFormApi().post("token-1")

    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_not_called()
    service_mock.get_form_by_token.assert_not_called()


def test_get_form_rate_limited(monkeypatch: pytest.MonkeyPatch, app: Flask) -> None:
    """GET rejects requests when rate limit is exceeded."""

    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = True
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = None
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        with pytest.raises(WebFormRateLimitExceededError):
            HumanInputFormApi().get("token-1")

    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_not_called()
    service_mock.get_form_by_token.assert_not_called()


def test_get_form_raises_expired(monkeypatch: pytest.MonkeyPatch, app: Flask) -> None:
    class _FakeForm:
        recipient_type = RecipientType.STANDALONE_WEB_APP
        pass

    form = _FakeForm()
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")
    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    service_mock.ensure_form_active.side_effect = FormExpiredError("form-id")
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        with pytest.raises(FormExpiredError):
            HumanInputFormApi().get("token-1")

    service_mock.ensure_form_active.assert_called_once_with(form)
    limiter_mock.is_rate_limited.assert_called_once_with("203.0.113.10")
    limiter_mock.increment_rate_limit.assert_called_once_with("203.0.113.10")


@pytest.mark.parametrize("endpoint", ["submit", "upload-token"])
def test_public_mutations_reject_console_tokens(
    monkeypatch: pytest.MonkeyPatch,
    app: Flask,
    database_session: Session,
    endpoint: str,
) -> None:
    form = _public_form(RecipientType.CONSOLE)
    monkeypatch.setattr(human_input_module.HumanInputService, "get_form_by_token", lambda self, token: form)
    monkeypatch.setattr(
        human_input_module.HumanInputService,
        "submit_form_by_token",
        lambda *args, **kwargs: pytest.fail("Console tokens must not reach form submission"),
    )
    monkeypatch.setattr(
        human_input_module,
        "application_services",
        lambda: pytest.fail("Console tokens must not reach upload-token issuance"),
    )
    for limiter in [human_input_module._FORM_SUBMIT_RATE_LIMITER, human_input_module._FORM_UPLOAD_TOKEN_RATE_LIMITER]:
        monkeypatch.setattr(limiter, "is_rate_limited", lambda address: False)
        monkeypatch.setattr(limiter, "increment_rate_limit", lambda address: None)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    with app.test_request_context(
        "/api/form/human_input/token-1", method="POST", json={"inputs": {}, "action": "approve"}
    ):
        api = HumanInputFormApi() if endpoint == "submit" else HumanInputFormUploadTokenApi()
        with pytest.raises(NotFoundError):
            api.post("token-1")


def test_get_app_site_from_form_resolves_app_site_and_tenant_via_session_factory(
    database_session: Session,
) -> None:
    """Helper resolves App, Site, and active Tenant in one short-lived session_factory session."""

    tenant, app_model, site = _persist_app_site(database_session)
    assert site is not None
    form = _public_form(
        RecipientType.STANDALONE_WEB_APP,
        tenant_id=tenant.id,
        app_id=app_model.id,
    )

    resolved_app, resolved_site, resolved_tenant = human_input_module._get_app_site_from_form(form)

    assert resolved_app.id == app_model.id
    assert resolved_site.id == site.id
    assert resolved_tenant.id == tenant.id
    assert resolved_tenant.plan == "basic"


def test_get_app_site_from_form_rejects_missing_or_mismatched_app(database_session: Session) -> None:
    """Helper raises NotFoundError when App is absent or belongs to another tenant."""

    _, app_model, _ = _persist_app_site(database_session)
    missing_app_form = _public_form(
        RecipientType.STANDALONE_WEB_APP,
        tenant_id=app_model.tenant_id,
        app_id=str(uuid4()),
    )
    mismatched_tenant_form = _public_form(
        RecipientType.STANDALONE_WEB_APP,
        tenant_id=str(uuid4()),
        app_id=app_model.id,
    )

    with pytest.raises(NotFoundError):
        human_input_module._get_app_site_from_form(missing_app_form)

    with pytest.raises(NotFoundError):
        human_input_module._get_app_site_from_form(mismatched_tenant_form)


@pytest.mark.parametrize(
    "recipient_type",
    [
        RecipientType.STANDALONE_WEB_APP,
        RecipientType.EMAIL_MEMBER,
        RecipientType.EMAIL_EXTERNAL,
        RecipientType.BACKSTAGE,
    ],
)
def test_get_form_exposes_app_disabled_flag_without_billing_details(
    monkeypatch: pytest.MonkeyPatch,
    app: Flask,
    database_session: Session,
    recipient_type: RecipientType,
) -> None:
    """GET preserves authorized form viewing while signaling app_disabled=True."""
    tenant, app_model, _ = _persist_app_site(database_session)
    app_model.status = AppStatus.DISABLED
    database_session.commit()

    form = _public_form(recipient_type, tenant_id=tenant.id, app_id=app_model.id)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    service_mock = MagicMock()
    service_mock.get_form_by_token.return_value = form
    service_mock.resolve_form_inputs.return_value = list[object]()
    service_mock.get_form_app_availability.return_value = "disabled"
    monkeypatch.setattr(human_input_module, "HumanInputService", lambda engine: service_mock)
    monkeypatch.setattr(
        human_input_module.FeatureService,
        "get_features",
        lambda tenant_id, **_kwargs: FeatureModel(can_replace_logo=False),
    )

    with app.test_request_context("/api/form/human_input/token-1", method="GET"):
        body, status_code, headers = HumanInputFormApi().get("token-1")

    assert status_code == 200
    assert headers == {"Cache-Control": "no-store"}
    assert body["app_disabled"] is True
    assert body["form_content"] == "Approve"
