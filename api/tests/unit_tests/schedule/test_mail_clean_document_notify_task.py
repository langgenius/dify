"""Unit tests for localized document auto-disable notification emails."""

from pathlib import Path

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums import CloudPlan
from libs.email_i18n import EmailI18nService, FlaskEmailRenderer, create_default_email_config
from models.account import TenantAccountJoin, TenantAccountRole
from models.dataset import DatasetAutoDisableLog
from schedule import mail_clean_document_notify_task as task_module
from services.entities.feature_entities import BrandingModel
from tests.helpers.unit.model_factories import make_account, make_dataset, make_tenant


class _DefaultBrandingService:
    def get_branding_config(self) -> BrandingModel:
        return BrandingModel()


class _RecordingEmailSender:
    def __init__(self) -> None:
        self.sent_emails: list[dict[str, str]] = []

    def send_email(self, to: str, subject: str, html_content: str) -> None:
        self.sent_emails.append({"to": to, "subject": subject, "html_content": html_content})


@pytest.mark.parametrize(
    ("interface_language", "expected_locale", "expected_subject", "expected_alpha", "expected_beta"),
    [
        (
            "ja-JP",
            "ja-JP",
            "Dify ナレッジベースのドキュメント自動無効化のお知らせ",
            "ナレッジベース「KB Alpha」：ドキュメント 2 件",
            "ナレッジベース「KB Beta」：ドキュメント 1 件",
        ),
        (
            None,
            "en-US",
            "Dify Knowledge Base auto disable notification",
            "Knowledge base KB Alpha: 2 document(s)",
            "Knowledge base KB Beta: 1 document(s)",
        ),
    ],
)
def test_mail_clean_document_notify_task_uses_owner_locale_and_dataset_counts(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    interface_language: str | None,
    expected_locale: str,
    expected_subject: str,
    expected_alpha: str,
    expected_beta: str,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id="tenant-1"))
        session.add(
            make_account(account_id="account-1", email="owner@example.com", interface_language=interface_language)
        )
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.OWNER))
        session.add(make_dataset(dataset_id="dataset-1", tenant_id="tenant-1", name="KB Alpha", created_by="account-1"))
        session.add(make_dataset(dataset_id="dataset-2", tenant_id="tenant-1", name="KB Beta", created_by="account-1"))
        session.add_all(
            [
                DatasetAutoDisableLog(tenant_id="tenant-1", dataset_id="dataset-1", document_id="doc-1"),
                DatasetAutoDisableLog(tenant_id="tenant-1", dataset_id="dataset-1", document_id="doc-2"),
                DatasetAutoDisableLog(tenant_id="tenant-1", dataset_id="dataset-2", document_id="doc-3"),
            ]
        )

    sender = _RecordingEmailSender()
    email_service = EmailI18nService(
        config=create_default_email_config(),
        renderer=FlaskEmailRenderer(),
        branding_service=_DefaultBrandingService(),
        sender=sender,
    )
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[3] / "templates"))

    monkeypatch.setattr(task_module.mail, "is_inited", lambda: True)
    monkeypatch.setattr(task_module.session_factory, "create_session", sqlite_session_factory)
    monkeypatch.setattr(task_module.FeatureService, "get_workspace_plan", lambda _tenant_id: CloudPlan.PROFESSIONAL)
    monkeypatch.setattr(task_module, "get_email_i18n_service", lambda: email_service)
    monkeypatch.setattr(task_module.dify_config, "CONSOLE_WEB_URL", "https://console.example.com")

    with app.app_context():
        task_module.mail_clean_document_notify_task()

    assert len(sender.sent_emails) == 1
    message = sender.sent_emails[0]
    assert message["to"] == "owner@example.com"
    assert message["subject"] == expected_subject
    assert f'<html lang="{expected_locale}" dir="ltr">' in message["html_content"]
    assert expected_alpha in message["html_content"]
    assert expected_beta in message["html_content"]
    assert 'href="https://console.example.com/datasets"' in message["html_content"]

    with sqlite_session_factory() as session:
        logs = session.scalars(select(DatasetAutoDisableLog)).all()
        assert len(logs) == 3
        assert all(log.notified is True for log in logs)
