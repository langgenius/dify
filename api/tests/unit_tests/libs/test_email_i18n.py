"""Coverage for the bundled email catalogs and Flask templates."""

from pathlib import Path
from string import Formatter

import pytest
from flask import Flask
from jinja2 import StrictUndefined

from extensions.ext_mail import mail
from libs.email_i18n import (
    EmailI18nConfig,
    EmailI18nService,
    EmailType,
    FlaskEmailRenderer,
    FlaskMailSender,
    create_default_email_config,
    get_email_i18n_service,
)
from services.entities.feature_entities import BrandingModel
from tasks import mail_email_code_login, mail_invite_member_task


class MockBrandingService:
    """Mock implementation of BrandingService protocol"""

    def __init__(self, enabled: bool = False, application_title: str = "Dify") -> None:
        self.enabled = enabled
        self.application_title = application_title

    def get_branding_config(self) -> BrandingModel:
        """Return branding configuration with the requested test settings."""
        return BrandingModel(enabled=self.enabled, application_title=self.application_title)


class MockEmailSender:
    """Mock implementation of EmailSender protocol"""

    def __init__(self) -> None:
        self.sent_emails: list[dict[str, str]] = []

    def send_email(self, to: str, subject: str, html_content: str) -> None:
        """Mock send_email that records sent emails"""
        self.sent_emails.append(
            {
                "to": to,
                "subject": subject,
                "html_content": html_content,
            }
        )


_RECIPIENT = "recipient@example.com"
_CODE = "123456"
_URL = "https://console.example.com/action?a=1&b=2"
_URL_HTML = "https://console.example.com/action?a=1&amp;b=2"

# Variables match what the mail tasks and the direct Human Input sender supply.
_EMAIL_CONTEXTS: dict[EmailType, tuple[dict[str, object], tuple[str, ...]]] = {
    EmailType.RESET_PASSWORD: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.RESET_PASSWORD_WHEN_ACCOUNT_NOT_EXIST: ({"to": _RECIPIENT, "sign_up_url": _URL}, (_URL_HTML,)),
    EmailType.RESET_PASSWORD_WHEN_ACCOUNT_NOT_EXIST_NO_REGISTER: ({}, ()),
    EmailType.INVITE_MEMBER: (
        {"to": _RECIPIENT, "inviter_name": "Sam <Admin>", "workspace_name": "My & Workspace", "url": _URL},
        ("Sam &lt;Admin&gt;", _URL_HTML),
    ),
    EmailType.EMAIL_CODE_LOGIN: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.CHANGE_EMAIL_OLD: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.CHANGE_EMAIL_NEW: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.CHANGE_EMAIL_COMPLETED: ({"to": _RECIPIENT, "email": _RECIPIENT}, (_RECIPIENT,)),
    EmailType.OWNER_TRANSFER_CONFIRM: (
        {"WorkspaceName": "My & Workspace", "code": _CODE},
        ("My &amp; Workspace", _CODE),
    ),
    EmailType.OWNER_TRANSFER_OLD_NOTIFY: (
        {"WorkspaceName": "My & Workspace", "NewOwnerEmail": _RECIPIENT},
        ("My &amp; Workspace", _RECIPIENT),
    ),
    EmailType.OWNER_TRANSFER_NEW_NOTIFY: ({"WorkspaceName": "My & Workspace"}, ("My &amp; Workspace",)),
    EmailType.ACCOUNT_DELETION_SUCCESS: ({"to": _RECIPIENT, "email": _RECIPIENT}, ()),
    EmailType.ACCOUNT_DELETION_VERIFICATION: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.QUEUE_MONITOR_ALERT: (
        {"queue_name": "Example <Queue>", "queue_length": 12, "threshold": 10, "alert_time": "2026-11-30 12:00"},
        ("Example &lt;Queue&gt;", "12", "10", "2026-11-30 12:00"),
    ),
    EmailType.DOCUMENT_CLEAN_NOTIFY: (
        {"userName": _RECIPIENT, "knowledge_details": [("Knowledge <Base>", 2)], "url": _URL},
        ("Knowledge &lt;Base&gt;", _URL_HTML, _RECIPIENT),
    ),
    EmailType.WORKFLOW_COMMENT_MENTION: (
        {
            "to": _RECIPIENT,
            "mentioned_name": "Sam",
            "commenter_name": "Taylor",
            "app_name": "My App",
            "comment_content": "This <example>",
            "app_url": _URL,
        },
        ("Sam", "Taylor", "My App", "This &lt;example&gt;", _URL_HTML),
    ),
    EmailType.EMAIL_REGISTER: ({"to": _RECIPIENT, "code": _CODE}, (_CODE,)),
    EmailType.EMAIL_REGISTER_WHEN_ACCOUNT_EXIST: (
        {"to": _RECIPIENT, "account_name": "Sam <Admin>", "login_url": _URL, "reset_password_url": _URL},
        ("Sam &lt;Admin&gt;", _URL_HTML),
    ),
    EmailType.HUMAN_INPUT_APPROVAL_CODE: ({"code": _CODE}, (_CODE,)),
}


def _flask_app() -> Flask:
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[3] / "templates"))
    app.jinja_env.undefined = StrictUndefined
    return app


@pytest.fixture(scope="module")
def email_config() -> EmailI18nConfig:
    return create_default_email_config()


def test_localized_email_catalogs_keep_keys_and_placeholders(email_config: EmailI18nConfig) -> None:
    formatter = Formatter()
    assert set(email_config) == set(EmailType) == set(_EMAIL_CONTEXTS)
    for email_type, template in email_config.items():
        english = template.messages["en-US"]
        assert {"zh-Hans", "ja-JP"} <= template.messages.keys()
        for locale, messages in template.messages.items():
            assert messages.keys() == english.keys(), (template.template_path, locale)
            for key, message in messages.items():
                expected = {field for _, field, _, _ in formatter.parse(english[key]) if field is not None}
                actual = {field for _, field, _, _ in formatter.parse(message) if field is not None}
                if (email_type, locale, key) == (EmailType.EMAIL_REGISTER, "zh-Hans", "branded_description"):
                    # The existing Chinese white-label copy names the product here.
                    expected.add("application_title")
                assert message.strip(), (template.template_path, locale, key)
                assert actual == expected, (template.template_path, locale, key)


@pytest.mark.parametrize("email_type", list(EmailType))
@pytest.mark.parametrize("locale", ["en-US", "zh-Hans", "ja-JP"])
@pytest.mark.parametrize("branding_enabled", [False, True])
def test_all_builtin_emails_render(
    email_config: EmailI18nConfig, email_type: EmailType, locale: str, branding_enabled: bool
) -> None:
    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(enabled=branding_enabled, application_title="Acme & Co"),
        sender=MockEmailSender(),
    )
    variables, expected_html_fragments = _EMAIL_CONTEXTS[email_type]
    with _flask_app().app_context():
        content = service.render_email(email_type, locale, variables)
    assert content.subject
    assert f'<html lang="{locale}">' in content.html_content
    for fragment in expected_html_fragments:
        assert fragment in content.html_content


@pytest.mark.parametrize(
    ("phase", "subject"),
    [("old_email", "Check your current email"), ("new_email", "Confirm your new email address")],
)
def test_change_email_verification_uses_corresponding_message(
    email_config: EmailI18nConfig, phase: str, subject: str
) -> None:
    sender = MockEmailSender()
    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=sender,
    )
    with _flask_app().app_context():
        service.send_change_email("en-US", _RECIPIENT, _CODE, phase)
    [message] = sender.sent_emails
    assert message["to"] == _RECIPIENT
    assert message["subject"] == subject
    assert _CODE in message["html_content"]


@pytest.mark.parametrize("initialized", [False, True])
def test_default_sender_uses_initialized_mail(monkeypatch: pytest.MonkeyPatch, initialized: bool) -> None:
    sent: list[dict[str, str]] = []
    monkeypatch.setattr(mail, "is_inited", lambda: initialized)
    monkeypatch.setattr(mail, "send", lambda **message: sent.append(message))
    FlaskMailSender().send_email(_RECIPIENT, "Subject", "<p>Body</p>")
    assert sent == ([{"to": _RECIPIENT, "subject": "Subject", "html": "<p>Body</p>"}] if initialized else [])


def test_default_service_is_reused() -> None:
    assert get_email_i18n_service() is get_email_i18n_service()


@pytest.mark.parametrize("branding_enabled", [False, True])
@pytest.mark.parametrize(
    ("language", "resolved_locale", "login_subject", "login_body", "invite_subject", "invite_button"),
    [
        ("en-US", "en-US", "{brand} Login Code", "Your login code", "Join {brand} Workspace Now", "Login Here"),
        ("zh-Hans", "zh-Hans", "{brand} 登录验证码", "登录验证码", "立即加入 {brand} 工作空间", "在此登录"),
        (
            "ja-JP",
            "ja-JP",
            "{brand} のログイン認証コード",
            "ログイン認証コード",
            "{brand} のワークスペースへの招待",
            "ログインする",
        ),
        ("zh-Hant", "en-US", "{brand} Login Code", "Your login code", "Join {brand} Workspace Now", "Login Here"),
    ],
)
def test_pilot_tasks_render_localized_subject_and_html(
    monkeypatch: pytest.MonkeyPatch,
    branding_enabled: bool,
    language: str,
    resolved_locale: str,
    login_subject: str,
    login_body: str,
    invite_subject: str,
    invite_button: str,
) -> None:
    app = _flask_app()
    sender = MockEmailSender()
    service = EmailI18nService(
        config=create_default_email_config(),
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(enabled=branding_enabled, application_title="Acme & Co"),
        sender=sender,
    )
    monkeypatch.setattr(mail, "is_inited", lambda: True)
    monkeypatch.setattr(mail_email_code_login, "get_email_i18n_service", lambda: service)
    monkeypatch.setattr(mail_invite_member_task, "get_email_i18n_service", lambda: service)

    with app.app_context():
        mail_email_code_login.send_email_code_login_mail_task(language, "recipient@example.com", "123456")
        mail_invite_member_task.send_invite_member_mail_task(
            language, "recipient@example.com", "invite-token", "A & B <C>", "My Workspace"
        )

    login, invite = sender.sent_emails
    brand = "Acme & Co" if branding_enabled else "Dify"
    assert login["subject"] == login_subject.format(brand=brand)
    assert invite["subject"] == invite_subject.format(brand=brand)
    assert login_body in login["html_content"]
    assert "123456" in login["html_content"]
    assert invite_button in invite["html_content"]
    assert "/activate?token=invite-token" in invite["html_content"]
    assert "A &amp; B &lt;C&gt;" in invite["html_content"]
    for sent in (login, invite):
        assert sent["to"] == "recipient@example.com"
        assert f'<html lang="{resolved_locale}">' in sent["html_content"]
        assert ("https://assets.dify.ai/images/logo.png" in sent["html_content"]) is not branding_enabled
        if branding_enabled:
            assert "Acme &amp; Co" in sent["html_content"]


def test_localized_template_falls_back_as_a_bundle_and_uses_catalog_locales() -> None:
    template = create_default_email_config()[EmailType.INVITE_MEMBER]
    assert template.resolve("zh-CN")[0] == "zh-Hans"
    assert template.resolve("ja_JP")[0] == "ja-JP"

    template.messages["ja-JP"].pop("button")
    assert template.resolve("ja-JP") == ("en-US", template.messages["en-US"])
