"""Verify Console web URL gating and delivery behavior for log export ready emails."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from controllers.console.app.log_export_response import _log_export_email_is_available
from libs.email_i18n import EmailType
from services.retention.log_export_task import LogExportKind
from tasks import mail_log_export_task
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.tasks.task_options import task_options


@dataclass(frozen=True, slots=True)
class _FakeAccount:
    email: str
    interface_language: str | None


@dataclass
class _FakeEmailNotifications:
    claimed: bool = True
    claim_calls: list[dict[str, object]] = field(default_factory=list)

    def claim_delivery(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        export_kind: LogExportKind,
        requested_by: str,
    ) -> bool:
        self.claim_calls.append(
            {
                "tenant_id": tenant_id,
                "app_id": app_id,
                "task_id": task_id,
                "export_kind": export_kind,
                "requested_by": requested_by,
            }
        )
        return self.claimed


@dataclass
class _FakeAccountLifecycle:
    account: _FakeAccount | None

    def get_account_by_id(self, _account_id: str) -> _FakeAccount | None:
        return self.account


@dataclass(frozen=True, slots=True)
class _FakeAccounts:
    lifecycle: _FakeAccountLifecycle


@dataclass
class _FakeEmailRepository:
    app_name: str
    read_calls: list[dict[str, object]] = field(default_factory=list)

    def read_app_name(self, *, tenant_id: str, app_id: str, export_kind: LogExportKind) -> str:
        self.read_calls.append({"tenant_id": tenant_id, "app_id": app_id, "export_kind": export_kind})
        return self.app_name


@dataclass(frozen=True, slots=True)
class _FakeServices:
    log_export_email_notifications: _FakeEmailNotifications
    accounts: _FakeAccounts
    log_export_email_repository: _FakeEmailRepository


@dataclass
class _FakeEmailService:
    sent_emails: list[dict[str, object]] = field(default_factory=list)

    def send_email(
        self,
        *,
        email_type: EmailType,
        language_code: str,
        to: str,
        template_context: dict[str, str],
    ) -> None:
        self.sent_emails.append(
            {
                "email_type": email_type,
                "language_code": language_code,
                "to": to,
                "template_context": template_context,
            }
        )


def _fake_services(
    *,
    claimed: bool = True,
    email: str | None = "owner@example.com",
    interface_language: str | None = "zh-Hans",
    app_name: str = "Support Bot",
) -> _FakeServices:
    account = _FakeAccount(email=email, interface_language=interface_language) if email is not None else None
    return _FakeServices(
        log_export_email_notifications=_FakeEmailNotifications(claimed=claimed),
        accounts=_FakeAccounts(lifecycle=_FakeAccountLifecycle(account=account)),
        log_export_email_repository=_FakeEmailRepository(app_name=app_name),
    )


def test_send_log_export_ready_email_uses_console_web_url_and_localized_template() -> None:
    services = _fake_services()
    email_service = _FakeEmailService()
    expires_at = datetime(2026, 12, 9, 8, 30, tzinfo=UTC)

    with (
        config_overrides_context(
            CONSOLE_WEB_URL="https://console.example.com/", CONSOLE_API_URL="https://api.example.com"
        ),
        patch.object(mail_log_export_task.mail, "is_inited", return_value=True),
        patch("extensions.ext_application_services.application_services", return_value=services),
        patch.object(mail_log_export_task, "get_email_i18n_service", return_value=email_service),
    ):
        mail_log_export_task.send_log_export_ready_email_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            task_id="task-1",
            export_kind=LogExportKind.WORKFLOW.value,
            requested_by="account-1",
            expires_at=expires_at.isoformat(),
        )

    assert services.log_export_email_notifications.claim_calls == [
        {
            "tenant_id": "tenant-1",
            "app_id": "app-1",
            "task_id": "task-1",
            "export_kind": LogExportKind.WORKFLOW,
            "requested_by": "account-1",
        }
    ]
    assert services.log_export_email_repository.read_calls == [
        {"tenant_id": "tenant-1", "app_id": "app-1", "export_kind": LogExportKind.WORKFLOW}
    ]
    assert email_service.sent_emails == [
        {
            "email_type": EmailType.LOG_EXPORT_READY,
            "language_code": "zh-Hans",
            "to": "owner@example.com",
            "template_context": {
                "app_name": "Support Bot",
                "download_url": "https://console.example.com/log-exports/tenant-1/workflow/app-1/task-1",
                "expires_at": "2026-12-09 08:30 UTC",
            },
        }
    ]


@pytest.mark.parametrize(
    ("mail_inited", "console_web_url", "console_api_url"),
    [
        (False, "https://console.example.com", "https://api.example.com"),
        (True, "", "https://api.example.com"),
    ],
)
def test_send_log_export_ready_email_skips_without_mail_or_console_web_url(
    mail_inited: bool, console_web_url: str, console_api_url: str
) -> None:
    email_service = _FakeEmailService()

    with (
        config_overrides_context(CONSOLE_WEB_URL=console_web_url, CONSOLE_API_URL=console_api_url),
        patch.object(mail_log_export_task.mail, "is_inited", return_value=mail_inited),
        patch("extensions.ext_application_services.application_services") as get_services,
        patch.object(mail_log_export_task, "get_email_i18n_service", return_value=email_service),
    ):
        mail_log_export_task.send_log_export_ready_email_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            task_id="task-1",
            export_kind=LogExportKind.CONVERSATION.value,
            requested_by="account-1",
            expires_at=datetime(2026, 12, 9, 8, 30, tzinfo=UTC).isoformat(),
        )

    get_services.assert_not_called()
    assert email_service.sent_emails == []


@pytest.mark.parametrize(
    ("claimed", "email"),
    [
        (False, "owner@example.com"),
        (True, None),
        (True, ""),
    ],
)
def test_send_log_export_ready_email_skips_when_unclaimed_or_missing_recipient(
    claimed: bool, email: str | None
) -> None:
    services = _fake_services(claimed=claimed, email=email)
    email_service = _FakeEmailService()

    with (
        config_overrides_context(CONSOLE_WEB_URL="https://console.example.com"),
        patch.object(mail_log_export_task.mail, "is_inited", return_value=True),
        patch("extensions.ext_application_services.application_services", return_value=services),
        patch.object(mail_log_export_task, "get_email_i18n_service", return_value=email_service),
    ):
        mail_log_export_task.send_log_export_ready_email_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            task_id="task-1",
            export_kind=LogExportKind.AGENT.value,
            requested_by="account-1",
            expires_at=datetime(2026, 12, 9, 8, 30, tzinfo=UTC).isoformat(),
        )

    assert email_service.sent_emails == []


def test_send_log_export_ready_email_defaults_language_when_unset() -> None:
    services = _fake_services(interface_language=None)
    email_service = _FakeEmailService()

    with (
        config_overrides_context(CONSOLE_WEB_URL="https://console.example.com"),
        patch.object(mail_log_export_task.mail, "is_inited", return_value=True),
        patch("extensions.ext_application_services.application_services", return_value=services),
        patch.object(mail_log_export_task, "get_email_i18n_service", return_value=email_service),
    ):
        mail_log_export_task.send_log_export_ready_email_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            task_id="task-1",
            export_kind=LogExportKind.CONVERSATION.value,
            requested_by="account-1",
            expires_at=datetime(2026, 12, 9, 8, 30, tzinfo=UTC).isoformat(),
        )

    assert len(email_service.sent_emails) == 1
    assert email_service.sent_emails[0]["language_code"] == "en-US"


def test_dispatch_log_export_email_publishes_to_mail_queue_with_expiry() -> None:
    expires_at = datetime(2026, 12, 9, 8, 30, tzinfo=UTC)
    assert task_options(mail_log_export_task.send_log_export_ready_email_task)["queue"] == "mail"

    with patch.object(mail_log_export_task.send_log_export_ready_email_task, "apply_async") as apply_async:
        mail_log_export_task.dispatch_log_export_email(
            tenant_id="tenant-1",
            app_id="app-1",
            task_id="task-1",
            export_kind=LogExportKind.CONVERSATION,
            requested_by="account-1",
            expires_at=expires_at,
        )

    apply_async.assert_called_once_with(
        kwargs={
            "tenant_id": "tenant-1",
            "app_id": "app-1",
            "task_id": "task-1",
            "export_kind": "conversation",
            "requested_by": "account-1",
            "expires_at": expires_at.isoformat(),
        },
        expires=expires_at,
    )


def test_email_availability_requires_console_web_url() -> None:
    with (
        config_overrides_context(CONSOLE_WEB_URL="", CONSOLE_API_URL="https://api.example.com"),
        patch("controllers.console.app.log_export_response.is_mail_enabled", return_value=True),
    ):
        assert not _log_export_email_is_available()

    with (
        config_overrides_context(CONSOLE_WEB_URL="https://console.example.com", CONSOLE_API_URL=""),
        patch("controllers.console.app.log_export_response.is_mail_enabled", return_value=True),
    ):
        assert _log_export_email_is_available()
