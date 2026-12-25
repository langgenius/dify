"""Coverage for the bundled email catalogs and Flask templates."""

import re
from collections import Counter
from pathlib import Path
from string import Formatter

import pytest
from flask import Flask
from jinja2 import StrictUndefined

from configs import dify_config
from constants.languages import languages
from extensions.ext_mail import mail
from libs.email_i18n import (
    EmailI18nConfig,
    EmailI18nService,
    EmailType,
    FlaskEmailRenderer,
    FlaskMailSender,
    create_default_email_config,
    get_default_email_i18n_service,
    get_email_i18n_service,
)
from services.entities.feature_entities import BrandingModel
from services.system_feature_service import SystemFeatureService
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
_DOCUMENT_COUNT = 2467
_DEFERRED_PLACEHOLDER = re.compile(r"\{\{([a-zA-Z_]\w*)\}\}")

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
        {"userName": _RECIPIENT, "knowledge_details": [("Knowledge <Base>", _DOCUMENT_COUNT)], "url": _URL},
        ("Knowledge &lt;Base&gt;", str(_DOCUMENT_COUNT), _URL_HTML, _RECIPIENT),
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
    EmailType.LOG_EXPORT_READY: (
        {"app_name": "My <App>", "download_url": _URL, "expires_at": "2026-12-09 08:00 UTC"},
        ("My &lt;App&gt;", _URL_HTML, "2026-12-09 08:00 UTC"),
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


@pytest.fixture(scope="module")
def email_app() -> Flask:
    return _flask_app()


def test_localized_email_catalogs_keep_keys_and_placeholders(email_config: EmailI18nConfig) -> None:
    formatter = Formatter()
    assert set(email_config) == set(EmailType) == set(_EMAIL_CONTEXTS)
    for template in email_config.values():
        english = template.messages["en-US"]
        assert template.messages.keys() == set(languages), template.template_path
        for locale, messages in template.messages.items():
            assert messages.keys() == english.keys(), (template.template_path, locale)
            for key, message in messages.items():
                source = english[key]
                context = (template.template_path, locale, key)
                expected = Counter(field for _, field, _, _ in formatter.parse(source) if field is not None)
                actual = Counter(field for _, field, _, _ in formatter.parse(message) if field is not None)
                assert message.strip(), context
                assert actual == expected, context
                assert sorted(_DEFERRED_PLACEHOLDER.findall(message)) == sorted(
                    _DEFERRED_PLACEHOLDER.findall(source)
                ), context
                assert message.count("[link]") == source.count("[link]"), context
                assert message.count("[/link]") == source.count("[/link]"), context
                if "[link]" in source:
                    label, closing, _ = message.partition("[link]")[2].partition("[/link]")
                    assert closing, context
                    assert label.strip(), context


_FIXED_LOGO_EMAILS = frozenset(
    {
        EmailType.ACCOUNT_DELETION_SUCCESS,
        EmailType.ACCOUNT_DELETION_VERIFICATION,
        EmailType.QUEUE_MONITOR_ALERT,
        EmailType.DOCUMENT_CLEAN_NOTIFY,
    }
)
_NO_LOGO_EMAILS = frozenset({EmailType.HUMAN_INPUT_APPROVAL_CODE})
_DIFY_LOGO_URL = "https://assets.dify.ai/images/logo.png"


def test_approval_email_renders_without_web_context_processors(email_config: EmailI18nConfig) -> None:
    app = _flask_app()

    @app.context_processor
    def require_logged_in_user() -> dict[str, object]:
        pytest.fail("An anonymous approval request must not load the web user context")

    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=MockEmailSender(),
    )
    with app.test_request_context("/access-request", method="POST"):
        content = service.render_email(
            EmailType.HUMAN_INPUT_APPROVAL_CODE, "en-US", _EMAIL_CONTEXTS[EmailType.HUMAN_INPUT_APPROVAL_CODE][0]
        )
    assert f'dir="ltr">{_CODE}' in content.html_content


@pytest.mark.parametrize("email_type", list(EmailType))
def test_all_builtin_emails_render(email_app: Flask, email_config: EmailI18nConfig, email_type: EmailType) -> None:
    renderer = FlaskEmailRenderer()
    sender = MockEmailSender()
    variables, expected_html_fragments = _EMAIL_CONTEXTS[email_type]
    with email_app.app_context():
        for branding_enabled in (False, True):
            service = EmailI18nService(
                config=email_config,
                renderer=renderer,
                branding_service=MockBrandingService(enabled=branding_enabled, application_title="Acme & Co"),
                sender=sender,
            )
            for locale in languages:
                content = service.render_email(email_type, locale, variables)
                direction = "rtl" if locale in {"ar-TN", "fa-IR"} else "ltr"
                assert content.subject, (email_type, locale, branding_enabled)
                assert f'<html lang="{locale}" dir="{direction}">' in content.html_content
                assert '<meta charset="UTF-8"' in content.html_content
                assert f'<body dir="{direction}">' in content.html_content
                assert "font-family: Inter, -apple-system" in content.html_content
                assert "max-width: 600px;" in content.html_content
                assert "<br" not in content.html_content.lower()
                if email_type in _NO_LOGO_EMAILS:
                    assert _DIFY_LOGO_URL not in content.html_content
                elif email_type in _FIXED_LOGO_EMAILS:
                    assert _DIFY_LOGO_URL in content.html_content
                else:
                    assert (_DIFY_LOGO_URL in content.html_content) is not branding_enabled
                for fragment in expected_html_fragments:
                    assert fragment in content.html_content
                if _URL_HTML in expected_html_fragments:
                    assert f'href="{_URL_HTML}"' in content.html_content
                if _CODE in expected_html_fragments:
                    assert f'dir="ltr">{_CODE}' in content.html_content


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
        ("zh-Hans", "zh-Hans", "{brand} 登录验证码", "登录验证码", "立即加入 {brand} 工作空间", "立即登录"),
        (
            "ja-JP",
            "ja-JP",
            "{brand} のログイン認証コード",
            "ログイン認証コード",
            "{brand} のワークスペースへのご招待",
            "ログインする",
        ),
        ("zh-Hant", "zh-Hant", "{brand} 登入驗證碼", "登入驗證碼", "加入 {brand} 工作區", "前往登入"),
        ("en-GB", "en-US", "{brand} Login Code", "Your login code", "Join {brand} Workspace Now", "Login Here"),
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
        assert f'<html lang="{resolved_locale}" dir="ltr">' in sent["html_content"]
        assert ("https://assets.dify.ai/images/logo.png" in sent["html_content"]) is not branding_enabled
        if branding_enabled:
            assert "Acme &amp; Co" in sent["html_content"]


def test_localized_template_falls_back_as_a_bundle_and_uses_catalog_locales(email_app: Flask) -> None:
    config = create_default_email_config()
    template = config[EmailType.INVITE_MEMBER]
    assert template.resolve(None)[0] == "en-US"
    assert template.resolve("zh-CN")[0] == "zh-Hans"
    assert template.resolve("zh-TW")[0] == "zh-Hant"
    assert template.resolve("zh_HK")[0] == "zh-Hant"
    assert template.resolve("ja_JP")[0] == "ja-JP"

    template.messages["ar-TN"].pop("button")
    service = EmailI18nService(
        config=config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=MockEmailSender(),
    )
    variables, _ = _EMAIL_CONTEXTS[EmailType.INVITE_MEMBER]
    with email_app.app_context():
        content = service.render_email(EmailType.INVITE_MEMBER, "ar-TN", variables)

    assert content.subject == "Join Dify Workspace Now"
    assert '<html lang="en-US" dir="ltr">' in content.html_content
    assert "Login Here" in content.html_content


def test_send_change_email_rejects_invalid_phase(email_config: EmailI18nConfig) -> None:
    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=MockEmailSender(),
    )
    with pytest.raises(ValueError, match="Invalid phase: invalid_phase"):
        service.send_change_email("en-US", _RECIPIENT, _CODE, "invalid_phase")


def test_render_email_rejects_unconfigured_email_type() -> None:
    service = EmailI18nService(
        config={},
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=MockEmailSender(),
    )
    with pytest.raises(ValueError, match="No template configured for email type"):
        service.render_email(EmailType.EMAIL_CODE_LOGIN, "en-US")


def test_send_email_raises_before_delivery_when_copy_placeholder_is_missing(
    email_app: Flask, email_config: EmailI18nConfig
) -> None:
    sender = MockEmailSender()
    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=sender,
    )
    with email_app.app_context(), pytest.raises(KeyError, match="WorkspaceName"):
        service.send_email(EmailType.OWNER_TRANSFER_NEW_NOTIFY, "en-US", _RECIPIENT, template_context={})
    assert sender.sent_emails == []


def test_create_default_email_config_requires_english_subject(tmp_path: Path) -> None:
    (tmp_path / "en-US.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing English email copy for:"):
        create_default_email_config(locales_dir=tmp_path)


@pytest.mark.parametrize(
    ("enabled_locales", "requested", "expected"),
    [
        (None, "fr-FR", "fr-FR"),
        (frozenset(), "fr-FR", "fr-FR"),
        ({" ", ""}, "ja-JP", "ja-JP"),
        ({"zh-Hans", "ja-JP"}, "zh-Hans", "zh-Hans"),
        ({"zh-Hans", "ja-JP"}, "zh-CN", "zh-Hans"),
        ({"zh-Hans", "ja-JP"}, "ja_JP", "ja-JP"),
        ({"zh-Hans", "ja-JP"}, "en-US", "en-US"),
        ({"zh-Hans", "ja-JP"}, "fr-FR", "en-US"),
        ({"zh-Hans", "ja-JP"}, "zh-Hant", "en-US"),
        ({"zh-Hans", "ja-JP"}, "zh-TW", "en-US"),
        ({"zh-Hans", "ja-JP"}, "ar-TN", "en-US"),
        ({"zh_cn", "JA-jp"}, "zh-Hans", "zh-Hans"),
        ({"zh_cn", "JA-jp"}, "ja-JP", "ja-JP"),
        ({"zh_cn", "JA-jp"}, "ko-KR", "en-US"),
        ({"en-US"}, "zh-Hans", "en-US"),
        ({"en-US"}, "ja-JP", "en-US"),
    ],
)
def test_localized_template_respects_enabled_locales_allowlist(
    email_config: EmailI18nConfig,
    enabled_locales: set[str] | frozenset[str] | None,
    requested: str,
    expected: str,
) -> None:
    template = email_config[EmailType.INVITE_MEMBER]
    assert template.resolve(requested, enabled_locales=enabled_locales)[0] == expected


def test_render_email_falls_back_to_english_and_ltr_outside_enabled_locales(
    email_app: Flask, email_config: EmailI18nConfig
) -> None:
    service = EmailI18nService(
        config=email_config,
        renderer=FlaskEmailRenderer(),
        branding_service=MockBrandingService(),
        sender=MockEmailSender(),
        enabled_locales={"zh-Hans", "ja-JP"},
    )
    variables, _ = _EMAIL_CONTEXTS[EmailType.INVITE_MEMBER]
    with email_app.app_context():
        allowed = service.render_email(EmailType.INVITE_MEMBER, "zh-Hans", variables)
        fallback = service.render_email(EmailType.INVITE_MEMBER, "ar-TN", variables)

    assert '<html lang="zh-Hans" dir="ltr">' in allowed.html_content
    assert fallback.subject == "Join Dify Workspace Now"
    assert '<html lang="en-US" dir="ltr">' in fallback.html_content
    assert '<body dir="ltr">' in fallback.html_content


def test_default_service_respects_email_enabled_locales_config(
    email_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SystemFeatureService, "get_branding", lambda: BrandingModel())
    variables, _ = _EMAIL_CONTEXTS[EmailType.INVITE_MEMBER]

    monkeypatch.setattr(dify_config, "EMAIL_ENABLED_LOCALES", "")
    unrestricted_service = get_default_email_i18n_service()
    with email_app.app_context():
        unrestricted = unrestricted_service.render_email(EmailType.INVITE_MEMBER, "fr-FR", variables)
    assert '<html lang="fr-FR" dir="ltr">' in unrestricted.html_content

    monkeypatch.setattr(dify_config, "EMAIL_ENABLED_LOCALES", "en-US, zh-Hans, ja-JP")
    restricted_service = get_default_email_i18n_service()
    with email_app.app_context():
        zh_content = restricted_service.render_email(EmailType.INVITE_MEMBER, "zh-Hans", variables)
        ja_content = restricted_service.render_email(EmailType.INVITE_MEMBER, "ja-JP", variables)
        fr_fallback = restricted_service.render_email(EmailType.INVITE_MEMBER, "fr-FR", variables)

    assert '<html lang="zh-Hans" dir="ltr">' in zh_content.html_content
    assert '<html lang="ja-JP" dir="ltr">' in ja_content.html_content
    assert fr_fallback.subject == "Join Dify Workspace Now"
    assert '<html lang="en-US" dir="ltr">' in fr_fallback.html_content
