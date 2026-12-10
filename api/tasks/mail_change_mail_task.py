import logging
import time
from collections.abc import Callable
from typing import Final, NamedTuple, Protocol

import click
from celery import shared_task

from extensions.ext_mail import Mail, mail
from libs.email_i18n import EmailI18nService, EmailType, get_email_i18n_service

logger = logging.getLogger(__name__)


class _SendChangeCode(Protocol):
    def __call__(self, language: str, to: str, code: str, phase: str) -> None: ...


class _SendChangeCompleted(Protocol):
    def __call__(self, language: str, to: str) -> None: ...


class ChangeEmailDelivery(NamedTuple):
    """The two email handlers that Celery registers on the mail queue."""

    send_code: _SendChangeCode
    send_completed: _SendChangeCompleted


def create_change_email_delivery(
    mail_service: Mail, email_service_factory: Callable[[], EmailI18nService]
) -> ChangeEmailDelivery:
    """Bind worker dependencies while leaving the queued arguments and task names intact."""

    def send_change_mail_task(language: str, to: str, code: str, phase: str) -> None:
        """
        Send change email notification with internationalization support.

        Args:
            language: Language code for email localization
            to: Recipient email address
            code: Email verification code
            phase: Change email phase ('old_email' or 'new_email')
        """
        if not mail_service.is_inited():
            return

        logger.info(click.style(f"Start change email mail to {to}", fg="green"))
        start_at = time.perf_counter()

        try:
            email_service = email_service_factory()
            email_service.send_change_email(
                language_code=language,
                to=to,
                code=code,
                phase=phase,
            )

            end_at = time.perf_counter()
            logger.info(
                click.style(f"Send change email mail to {to} succeeded: latency: {end_at - start_at}", fg="green")
            )
        except Exception:
            logger.exception("Send change email mail to %s failed", to)

    def send_change_mail_completed_notification_task(language: str, to: str) -> None:
        """
        Send change email completed notification with internationalization support.

        Args:
            language: Language code for email localization
            to: Recipient email address
        """
        if not mail_service.is_inited():
            return

        logger.info(click.style(f"Start change email completed notify mail to {to}", fg="green"))
        start_at = time.perf_counter()

        try:
            email_service = email_service_factory()
            email_service.send_email(
                email_type=EmailType.CHANGE_EMAIL_COMPLETED,
                language_code=language,
                to=to,
                template_context={
                    "to": to,
                    "email": to,
                },
            )

            end_at = time.perf_counter()
            logger.info(
                click.style(
                    f"Send change email completed mail to {to} succeeded: latency: {end_at - start_at}",
                    fg="green",
                )
            )
        except Exception:
            logger.exception("Send change email completed mail to %s failed", to)

    return ChangeEmailDelivery(send_change_mail_task, send_change_mail_completed_notification_task)


_delivery = create_change_email_delivery(mail, get_email_i18n_service)
send_change_mail_task: Final = shared_task(queue="mail")(_delivery.send_code)
send_change_mail_completed_notification_task: Final = shared_task(queue="mail")(_delivery.send_completed)
