"""Deployment mail and shared Redis composition for public email proof."""

import logging
from functools import partial
from smtplib import SMTPException

from jinja2 import TemplateError
from python_http_client.exceptions import HTTPError
from resend.exceptions import ResendError

from core.db.session_factory import session_factory
from extensions.ext_mail import mail
from extensions.ext_redis import redis_client
from libs.email_i18n import EmailType, get_email_i18n_service
from libs.helper import RateLimiter
from services.human_input_v2.email_otp_service import EmailOtpError, EmailOtpService, OtpFailure, OtpMail

logger = logging.getLogger(__name__)


def _send(email: str, otp: str, *, language_code: str) -> None:
    """Render and send an issued code, translating delivery errors to the OTP contract."""
    # Provider exceptions may contain secrets; expose only the OTP failure code.
    try:
        content = get_email_i18n_service().render_email(
            EmailType.HUMAN_INPUT_APPROVAL_CODE, language_code, {"code": otp}
        )
        mail.send(to=email, subject=content.subject, html=content.html_content)
    except (SMTPException, OSError, HTTPError, ResendError, ValueError, KeyError, TemplateError):
        logger.warning("Human Input OTP mail delivery failed")
        raise EmailOtpError(OtpFailure.DELIVERY) from None


def build_email_otp_service(*, language_code: str = "en-US") -> EmailOtpService:
    """Bind the request locale for email delivery; callers without a preference use English."""
    return EmailOtpService(
        session_factory=session_factory.create_session,
        redis=redis_client,
        limiter=RateLimiter(prefix="hitl:otp:sends", max_attempts=5, time_window=3600),
        mail=OtpMail(available=mail.is_inited, send=partial(_send, language_code=language_code)),
    )
