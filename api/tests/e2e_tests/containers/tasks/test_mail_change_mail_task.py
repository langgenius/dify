"""Exercise change-email delivery with the real renderer and mail validation."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from celery import Celery
from flask import Flask
from jinja2 import StrictUndefined

from extensions.ext_mail import Mail
from libs.email_i18n import EmailI18nService, FlaskEmailRenderer, FlaskMailSender, create_default_email_config
from services.entities.feature_entities import BrandingModel
from tasks import mail_change_mail_task
from tasks.mail_change_mail_task import ChangeEmailDelivery, create_change_email_delivery


class RecordingMailClient:
    """Accept validated messages, or raise before recording an accepted delivery."""

    def __init__(self) -> None:
        self.attempts: list[dict[str, str]] = []
        self.messages: list[dict[str, str]] = []
        self.error: Exception | None = None

    def send(self, message: dict[str, str]) -> None:
        """Record an attempt; a configured failure leaves accepted messages unchanged."""
        self.attempts.append(message)
        if self.error is not None:
            raise self.error
        self.messages.append(message)


class DefaultBranding:
    def get_branding_config(self) -> BrandingModel:
        """Return ordinary branding without querying deployment services."""
        return BrandingModel()


class TestMailChangeMailTask:
    @pytest.fixture
    def mail_outbox(self) -> RecordingMailClient:
        """Start each test with an empty transport and no configured failure."""
        return RecordingMailClient()

    @pytest.fixture
    def change_email_delivery(self, mail_outbox: RecordingMailClient) -> Iterator[ChangeEmailDelivery]:
        """Render real templates in a local Flask context and deliver through real Mail."""
        mail_service = Mail(client=mail_outbox, default_send_from="noreply@example.com")
        service = EmailI18nService(
            config=create_default_email_config(),
            renderer=FlaskEmailRenderer(),
            branding_service=DefaultBranding(),
            sender=FlaskMailSender(mail_service),
        )

        def get_email_service() -> EmailI18nService:
            return service

        app = Flask(
            __name__,
            template_folder=str(Path(mail_change_mail_task.__file__).resolve().parents[1] / "templates"),
        )
        app.jinja_env.undefined = StrictUndefined
        with app.app_context():
            yield create_change_email_delivery(mail_service, get_email_service)

    def test_send_change_mail_task_success_old_email_phase(
        self, change_email_delivery: ChangeEmailDelivery, mail_outbox: RecordingMailClient
    ) -> None:
        worker = change_email_delivery.send_code
        with Celery("test-change-mail-code", set_as_current=False) as app:
            task = app.task(shared=False, lazy=False)(worker)
            assert task.name == "tasks.mail_change_mail_task.send_change_mail_task"
            assert task.name == mail_change_mail_task.send_change_mail_task.name
            task.apply(
                kwargs={"language": "en-US", "to": "old@example.com", "code": "123456", "phase": "old_email"},
                throw=True,
            )

        [message] = mail_outbox.messages
        assert message["from"] == "noreply@example.com"
        assert message["to"] == "old@example.com"
        assert message["subject"] == "Check your current email"
        code = BeautifulSoup(message["html"], "html.parser").select_one(".code")
        assert code is not None
        assert code.get_text() == "123456"

    def test_send_change_mail_task_success_new_email_phase(
        self, change_email_delivery: ChangeEmailDelivery, mail_outbox: RecordingMailClient
    ) -> None:
        change_email_delivery.send_code("zh-Hans", "new@example.com", "789012", "new_email")

        [message] = mail_outbox.messages
        assert message["to"] == "new@example.com"
        assert message["subject"] == "确认您的邮箱地址变更"
        code = BeautifulSoup(message["html"], "html.parser").select_one(".code")
        assert code is not None
        assert code.get_text() == "789012"

    def test_send_change_mail_task_mail_not_initialized(self) -> None:
        def unexpected_email_service() -> EmailI18nService:
            pytest.fail("Uninitialized mail must not construct the email service")

        create_change_email_delivery(Mail(), unexpected_email_service).send_code(
            "en-US", "test@example.com", "123456", "old_email"
        )

    def test_send_change_mail_task_email_service_exception(
        self,
        change_email_delivery: ChangeEmailDelivery,
        mail_outbox: RecordingMailClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        error = RuntimeError("Email service failed")
        mail_outbox.error = error

        with caplog.at_level(logging.ERROR, logger=mail_change_mail_task.__name__):
            change_email_delivery.send_code("en-US", "test@example.com", "123456", "old_email")

        [attempt] = mail_outbox.attempts
        assert attempt["to"] == "test@example.com"
        assert attempt["subject"] == "Check your current email"
        assert mail_outbox.messages == []
        assert any(
            record.name == mail_change_mail_task.__name__
            and record.getMessage() == "Send change email mail to test@example.com failed"
            and record.exc_info
            and record.exc_info[1] is error
            for record in caplog.records
        )

    def test_send_change_mail_completed_notification_task_success(
        self, change_email_delivery: ChangeEmailDelivery, mail_outbox: RecordingMailClient
    ) -> None:
        worker = change_email_delivery.send_completed
        with Celery("test-change-mail-completed", set_as_current=False) as app:
            task = app.task(shared=False, lazy=False)(worker)
            assert task.name == "tasks.mail_change_mail_task.send_change_mail_completed_notification_task"
            assert task.name == mail_change_mail_task.send_change_mail_completed_notification_task.name
            task.apply(kwargs={"language": "en-US", "to": "new@example.com"}, throw=True)

        [message] = mail_outbox.messages
        assert message["to"] == "new@example.com"
        assert message["subject"] == "Your login email has been changed"
        assert "new@example.com" in message["html"]

    def test_send_change_mail_completed_notification_task_mail_not_initialized(self) -> None:
        def unexpected_email_service() -> EmailI18nService:
            pytest.fail("Uninitialized mail must not construct the email service")

        create_change_email_delivery(Mail(), unexpected_email_service).send_completed("en-US", "test@example.com")

    def test_send_change_mail_completed_notification_task_email_service_exception(
        self,
        change_email_delivery: ChangeEmailDelivery,
        mail_outbox: RecordingMailClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        error = RuntimeError("Email service failed")
        mail_outbox.error = error

        with caplog.at_level(logging.ERROR, logger=mail_change_mail_task.__name__):
            change_email_delivery.send_completed("en-US", "test@example.com")

        [attempt] = mail_outbox.attempts
        assert attempt["to"] == "test@example.com"
        assert attempt["subject"] == "Your login email has been changed"
        assert mail_outbox.messages == []
        assert any(
            record.name == mail_change_mail_task.__name__
            and record.getMessage() == "Send change email completed mail to test@example.com failed"
            and record.exc_info
            and record.exc_info[1] is error
            for record in caplog.records
        )
