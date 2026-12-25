from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session

import controllers.web.human_input_form as human_input_module
from core.repositories.human_input_repository import HumanInputFormRecord
from core.workflow.nodes.human_input.entities import FormDefinition
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from models import Tenant
from models.enums import AppStatus, CustomizeTokenStrategy
from models.human_input import RecipientType
from models.model import App, AppMode, IconType, Site
from services.entities.feature_entities import FeatureModel
from services.human_input_service import Form

HumanInputFormApi = human_input_module.HumanInputFormApi


@pytest.fixture
def app() -> Flask:
    """Configure a minimal Flask app for request contexts."""

    app = Flask(__name__)
    app.config["TESTING"] = True
    return app


def _persist_app_site(session: Session) -> tuple[Tenant, App]:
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
    session.add_all([tenant, app_model, site])
    session.commit()
    return tenant, app_model


def _public_form(
    recipient_type: RecipientType,
    *,
    tenant_id: str,
    app_id: str,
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
def test_get_form_exposes_app_disabled_flag_without_billing_details(
    monkeypatch: pytest.MonkeyPatch,
    app: Flask,
    sqlite_session: Session,
    recipient_type: RecipientType,
) -> None:
    """GET preserves authorized form viewing while signaling app_disabled=True."""
    tenant, app_model = _persist_app_site(sqlite_session)
    app_model.status = AppStatus.DISABLED
    sqlite_session.commit()

    form = _public_form(recipient_type, tenant_id=tenant.id, app_id=app_model.id)
    limiter_mock = MagicMock()
    limiter_mock.is_rate_limited.return_value = False
    monkeypatch.setattr(human_input_module, "_FORM_ACCESS_RATE_LIMITER", limiter_mock)
    monkeypatch.setattr(human_input_module, "extract_remote_ip", lambda req: "203.0.113.10")

    monkeypatch.setattr(human_input_module.HumanInputService, "get_form_by_token", lambda self, token: form)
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
