"""Admission rules of the public classic form endpoints, against real form rows."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.errors import NotFoundError
from controllers.web import human_input_form as module
from core.workflow.human_input_adapter import DeliveryMethodType
from core.workflow.nodes.human_input.entities import FormDefinition, UserActionConfig
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from models.human_input import HumanInputDelivery, HumanInputForm, HumanInputFormRecipient, RecipientType


class _OpenLimiter:
    """Stands in for the Redis-backed limiters, which are not under test."""

    def is_rate_limited(self, _key: str) -> bool:
        return False

    def increment_rate_limit(self, _key: str) -> None:
        return None


@pytest.fixture(autouse=True)
def _no_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("_FORM_SUBMIT_RATE_LIMITER", "_FORM_ACCESS_RATE_LIMITER", "_FORM_UPLOAD_TOKEN_RATE_LIMITER"):
        monkeypatch.setattr(module, name, _OpenLimiter())


def _persist_form(session_factory: sessionmaker[Session], recipient_type: RecipientType) -> None:
    expiration_time = datetime(2099, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="# Release",
        rendered_content="# Release",
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        expiration_time=expiration_time,
    )
    with session_factory.begin() as session:
        session.add_all(
            [
                HumanInputForm(
                    id="form-1",
                    tenant_id="tenant-1",
                    app_id="app-1",
                    workflow_run_id=None,
                    conversation_id=None,
                    node_id="node-1",
                    form_kind=HumanInputFormKind.DELIVERY_TEST,
                    form_definition=definition.model_dump_json(),
                    rendered_content=definition.rendered_content,
                    created_at=datetime(2024, 1, 1, tzinfo=UTC),
                    expiration_time=expiration_time,
                    status=HumanInputFormStatus.WAITING,
                ),
                HumanInputDelivery(
                    id="delivery-1",
                    form_id="form-1",
                    delivery_method_type=DeliveryMethodType.WEBAPP,
                    channel_payload="{}",
                ),
                HumanInputFormRecipient(
                    id="recipient-1",
                    form_id="form-1",
                    delivery_id="delivery-1",
                    recipient_type=recipient_type,
                    recipient_payload="{}",
                    access_token="form-token",
                ),
            ]
        )


def _status(session_factory: sessionmaker[Session]) -> HumanInputFormStatus:
    with session_factory() as session:
        form = session.get(HumanInputForm, "form-1")
        assert form is not None
        return form.status


@pytest.mark.parametrize("recipient_type", [RecipientType.BACKSTAGE, RecipientType.CONSOLE])
# spec: human-input-classic-forms/a-signed-in-link-is-refused-on-the-public-page
def test_signed_in_recipients_are_rejected_without_changing_the_form(
    app: Flask, sqlite_session_factory: sessionmaker[Session], recipient_type: RecipientType
) -> None:
    _persist_form(sqlite_session_factory, recipient_type)
    submission: dict[str, object] = {"inputs": {}, "action": "approve"}

    with app.test_request_context("/api/form/human_input/form-token", method="GET"):
        with pytest.raises(NotFoundError):
            module.HumanInputFormApi().get("form-token")
    with app.test_request_context("/api/form/human_input/form-token", method="POST", json=submission):
        with pytest.raises(NotFoundError):
            module.HumanInputFormApi().post("form-token")
    with app.test_request_context("/api/form/human_input/form-token/upload-token", method="POST"):
        with pytest.raises(NotFoundError):
            module.HumanInputFormUploadTokenApi().post("form-token")

    assert _status(sqlite_session_factory) == HumanInputFormStatus.WAITING


@pytest.mark.parametrize(
    "recipient_type", [RecipientType.STANDALONE_WEB_APP, RecipientType.EMAIL_MEMBER, RecipientType.EMAIL_EXTERNAL]
)
def test_public_recipients_can_still_submit(
    app: Flask, sqlite_session_factory: sessionmaker[Session], recipient_type: RecipientType
) -> None:
    _persist_form(sqlite_session_factory, recipient_type)

    with app.test_request_context(
        "/api/form/human_input/form-token", method="POST", json={"inputs": {}, "action": "approve"}
    ):
        module.HumanInputFormApi().post("form-token")

    assert _status(sqlite_session_factory) == HumanInputFormStatus.SUBMITTED
