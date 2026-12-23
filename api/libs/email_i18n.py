"""Render built-in emails with one locale for their subject and body.

Built-in emails share a Jinja template across locales and branding modes. Their
copy lives in ``api/locales/email``, and an incomplete translation falls back as
a whole to English.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path
from typing import Any, Protocol

from flask import current_app
from pydantic import TypeAdapter

from configs import dify_config
from extensions.ext_mail import Mail, mail
from services.entities.feature_entities import BrandingModel
from services.system_feature_service import SystemFeatureService

_DEFAULT_LOCALE = "en-US"
_RTL_LANGUAGES = frozenset({"ar", "fa"})
_LOCALE_ALIASES = {
    "zh-cn": "zh-hans",
    "zh-tw": "zh-hant",
    "zh-hk": "zh-hant",
}


def _normalize_locale(language_code: str | None) -> str:
    normalized = (language_code or "").strip().replace("_", "-").lower()
    return _LOCALE_ALIASES.get(normalized, normalized)


def _normalize_enabled_locales(enabled_locales: Collection[str] | None) -> frozenset[str]:
    if not enabled_locales:
        return frozenset()
    return frozenset(normalized for item in enabled_locales if (normalized := _normalize_locale(item)))


class EmailType(StrEnum):
    """Enumeration of supported email types."""

    RESET_PASSWORD = auto()
    RESET_PASSWORD_WHEN_ACCOUNT_NOT_EXIST = auto()
    INVITE_MEMBER = auto()
    EMAIL_CODE_LOGIN = auto()
    CHANGE_EMAIL_OLD = auto()
    CHANGE_EMAIL_NEW = auto()
    CHANGE_EMAIL_COMPLETED = auto()
    OWNER_TRANSFER_CONFIRM = auto()
    OWNER_TRANSFER_OLD_NOTIFY = auto()
    OWNER_TRANSFER_NEW_NOTIFY = auto()
    ACCOUNT_DELETION_SUCCESS = auto()
    ACCOUNT_DELETION_VERIFICATION = auto()
    QUEUE_MONITOR_ALERT = auto()
    DOCUMENT_CLEAN_NOTIFY = auto()
    WORKFLOW_COMMENT_MENTION = auto()
    LOG_EXPORT_READY = auto()
    EMAIL_REGISTER = auto()
    EMAIL_REGISTER_WHEN_ACCOUNT_EXIST = auto()
    RESET_PASSWORD_WHEN_ACCOUNT_NOT_EXIST_NO_REGISTER = auto()
    HUMAN_INPUT_APPROVAL_CODE = auto()


_FIXED_BRANDING_EMAILS = frozenset(
    {
        EmailType.ACCOUNT_DELETION_SUCCESS,
        EmailType.ACCOUNT_DELETION_VERIFICATION,
        EmailType.QUEUE_MONITOR_ALERT,
        EmailType.DOCUMENT_CLEAN_NOTIFY,
        EmailType.HUMAN_INPUT_APPROVAL_CODE,
    }
)


@dataclass(frozen=True)
class LocalizedEmailTemplate:
    """One HTML template with a complete English copy bundle as its fallback."""

    template_path: str
    messages: dict[str, dict[str, str]]

    def resolve(
        self,
        language_code: str | None,
        enabled_locales: Collection[str] | None = None,
    ) -> tuple[str, dict[str, str]]:
        """Resolve a locale hint to a complete copy bundle and its canonical locale.

        When ``enabled_locales`` is non-empty, only locales in that allowlist
        are eligible; any other locale falls back to English.
        """
        english = self.messages[_DEFAULT_LOCALE]
        requested = _normalize_locale(language_code)
        locale = next((candidate for candidate in self.messages if candidate.lower() == requested), _DEFAULT_LOCALE)
        allowed = _normalize_enabled_locales(enabled_locales)
        if allowed and _normalize_locale(locale) not in allowed:
            return _DEFAULT_LOCALE, english
        messages = self.messages[locale]
        if all(messages.get(key, "").strip() for key in english):
            return locale, messages
        return _DEFAULT_LOCALE, english


@dataclass(frozen=True)
class EmailContent:
    """Immutable value object containing rendered email content."""

    subject: str
    html_content: str


type EmailI18nConfig = dict[EmailType, LocalizedEmailTemplate]


class EmailRenderer(Protocol):
    """Protocol for email template renderers."""

    def render_template(self, template_path: str, **context: Any) -> str:
        """Render email template with given context."""
        ...


class FlaskEmailRenderer:
    """Flask-based email template renderer."""

    def render_template(self, template_path: str, **context: Any) -> str:
        # Email templates receive their own context and must not run web context
        # processors, which can require a logged-in user even for an OTP email.
        return current_app.jinja_env.get_template(template_path).render(context)


class BrandingService(Protocol):
    """Protocol for branding service abstraction."""

    def get_branding_config(self) -> BrandingModel:
        """Get current branding configuration."""
        ...


class FeatureBrandingService:
    """Feature service based branding implementation."""

    def get_branding_config(self) -> BrandingModel:
        """Get branding configuration from feature service."""
        return SystemFeatureService.get_branding()


class EmailSender(Protocol):
    """Protocol for email sending abstraction."""

    def send_email(self, to: str, subject: str, html_content: str):
        """Send email with given parameters."""
        ...


class FlaskMailSender:
    """Flask-Mail based email sender."""

    def __init__(self, mail_service: Mail | None = None) -> None:
        """Use an injected mail service, or resolve the application mail service at delivery."""
        self._mail_service = mail_service

    def send_email(self, to: str, subject: str, html_content: str):
        """Send email using Flask-Mail."""
        mail_service = self._mail_service if self._mail_service is not None else mail
        if mail_service.is_inited():
            mail_service.send(to=to, subject=subject, html=html_content)


class EmailI18nService:
    """
    Main service for internationalized email handling.

    This service provides a clean API for sending internationalized emails
    with proper branding support and template management.
    """

    def __init__(
        self,
        config: EmailI18nConfig,
        renderer: EmailRenderer,
        branding_service: BrandingService,
        sender: EmailSender,
        enabled_locales: Collection[str] | None = None,
    ):
        self._config = config
        self._renderer = renderer
        self._branding_service = branding_service
        self._sender = sender
        self._enabled_locales = _normalize_enabled_locales(enabled_locales)

    def send_email(
        self,
        email_type: EmailType,
        language_code: str | None,
        to: str,
        template_context: dict[str, Any] | None = None,
    ) -> None:
        """Render the configured email with the supplied variables, then send it to the recipient."""
        email_content = self.render_email(email_type, language_code, template_context)
        self._sender.send_email(to=to, subject=email_content.subject, html_content=email_content.html_content)

    def send_change_email(
        self,
        language_code: str,
        to: str,
        code: str,
        phase: str,
    ):
        """
        Send change email notification with phase-specific handling.

        Args:
            language_code: Target language code
            to: Recipient email address
            code: Verification code
            phase: Either 'old_email' or 'new_email'
        """
        if phase == "old_email":
            email_type = EmailType.CHANGE_EMAIL_OLD
        elif phase == "new_email":
            email_type = EmailType.CHANGE_EMAIL_NEW
        else:
            raise ValueError(f"Invalid phase: {phase}. Must be 'old_email' or 'new_email'")

        self.send_email(
            email_type=email_type,
            language_code=language_code,
            to=to,
            template_context={
                "to": to,
                "code": code,
            },
        )

    def send_raw_email(
        self,
        to: str | list[str],
        subject: str,
        html_content: str,
    ):
        """
        Send a raw email directly without template processing.

        This method is provided for backward compatibility with legacy email
        sending that uses pre-rendered HTML content (e.g., enterprise emails
        with custom templates).

        Args:
            to: Recipient email address(es)
            subject: Email subject
            html_content: Pre-rendered HTML content
        """
        if isinstance(to, list):
            for recipient in to:
                self._sender.send_email(to=recipient, subject=subject, html_content=html_content)
        else:
            self._sender.send_email(to=to, subject=subject, html_content=html_content)

    def render_email(
        self,
        email_type: EmailType,
        language_code: str | None,
        template_context: dict[str, Any] | None = None,
    ) -> EmailContent:
        """Render a configured email without sending it.

        The caller supplies the template variables. Subject and body use the
        same resolved locale, which also determines text direction. Missing
        copy placeholder variables raise before delivery.
        """
        template = self._config.get(email_type)
        if template is None:
            raise ValueError(f"No template configured for email type {email_type}")
        branding = (
            BrandingModel() if email_type in _FIXED_BRANDING_EMAILS else self._branding_service.get_branding_config()
        )
        context = {
            **(template_context or {}),
            "branding_enabled": branding.enabled,
            "application_title": branding.application_title if branding.enabled else "Dify",
        }
        locale, messages = template.resolve(language_code, enabled_locales=self._enabled_locales)
        direction = "rtl" if locale.partition("-")[0] in _RTL_LANGUAGES else "ltr"
        copy = {key: message.format_map(context) for key, message in messages.items()}
        context.update(locale=locale, direction=direction, copy=copy)
        return EmailContent(
            subject=copy["subject"],
            html_content=self._renderer.render_template(template.template_path, **context),
        )


def create_default_email_config(locales_dir: Path | None = None) -> EmailI18nConfig:
    """Load bundled email copy. Every built-in email must have an English subject and template."""
    catalog_dir = locales_dir if locales_dir is not None else Path(__file__).resolve().parents[1] / "locales" / "email"
    catalog_adapter: TypeAdapter[dict[EmailType, dict[str, str]]] = TypeAdapter(dict[EmailType, dict[str, str]])
    catalogs = {path.stem: catalog_adapter.validate_json(path.read_bytes()) for path in catalog_dir.glob("*.json")}
    english = catalogs.get(_DEFAULT_LOCALE, {})
    missing = [
        email_type.value for email_type in EmailType if not english.get(email_type, {}).get("subject", "").strip()
    ]
    if missing:
        raise ValueError(f"Missing English email copy for: {', '.join(missing)}")

    return {
        email_type: LocalizedEmailTemplate(
            template_path=f"{email_type.value}.html",
            messages={locale: catalog[email_type] for locale, catalog in catalogs.items() if email_type in catalog},
        )
        for email_type in EmailType
    }


# Singleton instance for application-wide use
def get_default_email_i18n_service() -> EmailI18nService:
    """Get configured email i18n service with default dependencies."""
    config = create_default_email_config()
    renderer = FlaskEmailRenderer()
    branding_service = FeatureBrandingService()
    sender = FlaskMailSender()

    return EmailI18nService(
        config=config,
        renderer=renderer,
        branding_service=branding_service,
        sender=sender,
        enabled_locales=dify_config.EMAIL_ENABLED_LOCALE_SET,
    )


# Global instance
_email_i18n_service: EmailI18nService | None = None


def get_email_i18n_service() -> EmailI18nService:
    """Get global email i18n service instance."""
    global _email_i18n_service
    if _email_i18n_service is None:
        _email_i18n_service = get_default_email_i18n_service()
    return _email_i18n_service
