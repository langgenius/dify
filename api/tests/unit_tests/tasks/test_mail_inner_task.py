"""
Unit tests for mail send tasks.

This module tests the mail sending functionality including:
- Email template rendering modes
- Reset password and inner email tasks
- Mail extension and provider configuration
- Error handling and logging
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from unittest.mock import MagicMock, patch

import pytest

from configs.feature import TemplateMode
from extensions.ext_mail import Mail
from libs.email_i18n import EmailI18nService
from libs.sendgrid import SendGridClient
from libs.smtp import SMTPClient
from tasks.mail_inner_task import _render_template_with_strategy, send_inner_email_task
from tasks.mail_reset_password_task import (
    send_reset_password_mail_task,
    send_reset_password_mail_task_when_account_not_exist,
)


class TestEmailTemplateRendering:
    """Test email template rendering with various scenarios."""

    def test_render_template_unsafe_mode(self, config_overrides: Callable[..., None]) -> None:
        """Test template rendering in unsafe mode with Jinja2 syntax."""
        # Arrange
        body = "Hello {{ name }}, your code is {{ code }}"
        substitutions = {"name": "John", "code": "123456"}

        # Act
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.UNSAFE)
        result = _render_template_with_strategy(body, substitutions)

        # Assert
        assert result == "Hello John, your code is 123456"

    def test_render_template_sandbox_mode(self, config_overrides: Callable[..., None]) -> None:
        """Test template rendering in sandbox mode for security."""
        # Arrange
        body = "Hello {{ name }}, your code is {{ code }}"
        substitutions = {"name": "Alice", "code": "654321"}

        # Act
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.SANDBOX, MAIL_TEMPLATING_TIMEOUT=3)
        result = _render_template_with_strategy(body, substitutions)

        # Assert
        assert result == "Hello Alice, your code is 654321"

    def test_render_template_disabled_mode(self, config_overrides: Callable[..., None]) -> None:
        """Test template rendering when templating is disabled."""
        # Arrange
        body = "Hello {{ name }}, your code is {{ code }}"
        substitutions = {"name": "Bob", "code": "999999"}

        # Act
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.DISABLED)
        result = _render_template_with_strategy(body, substitutions)

        # Assert - should return body unchanged
        assert result == "Hello {{ name }}, your code is {{ code }}"

    def test_render_template_sandbox_timeout(self, config_overrides: Callable[..., None]) -> None:
        """Test that sandbox mode respects timeout settings and range limits."""
        # Arrange - template with very large range (exceeds sandbox MAX_RANGE)
        body = "{% for i in range(1000000) %}{{ i }}{% endfor %}"
        substitutions: dict[str, str] = {}

        # Act & Assert - sandbox blocks ranges larger than MAX_RANGE (100000)
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.SANDBOX, MAIL_TEMPLATING_TIMEOUT=1)
        with pytest.raises((TimeoutError, RuntimeError, OverflowError)):
            _render_template_with_strategy(body, substitutions)

    def test_render_template_invalid_mode(self, config_overrides: Callable[..., None]) -> None:
        """Test that invalid template mode raises ValueError."""
        # Arrange
        body = "Test"
        substitutions: dict[str, str] = {}

        # Act & Assert
        config_overrides(MAIL_TEMPLATING_MODE="invalid_mode")
        with pytest.raises(ValueError, match="Unsupported mail templating mode"):
            _render_template_with_strategy(body, substitutions)

    def test_render_template_with_special_characters(self, config_overrides: Callable[..., None]) -> None:
        """Test template rendering with special characters and HTML."""
        # Arrange
        body = "<h1>Hello {{ name }}</h1><p>Code: {{ code }}</p>"
        substitutions = {"name": "Test<User>", "code": "ABC&123"}

        # Act
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.SANDBOX)
        result = _render_template_with_strategy(body, substitutions)

        # Assert
        assert "Test<User>" in result
        assert "ABC&123" in result

    def test_render_template_missing_variable_sandbox(self, config_overrides: Callable[..., None]) -> None:
        """Test sandbox mode handles missing variables gracefully."""
        # Arrange
        body = "Hello {{ name }}, your code is {{ missing_var }}"
        substitutions = {"name": "John"}

        # Act - sandbox mode renders undefined variables as empty strings by default
        config_overrides(MAIL_TEMPLATING_MODE=TemplateMode.SANDBOX)
        result = _render_template_with_strategy(body, substitutions)

        # Assert - undefined variable is rendered as empty string
        assert "Hello John" in result
        assert "missing_var" not in result  # Variable name should not appear in output


class TestSMTPIntegration:
    """Test SMTP client integration with various configurations."""

    @patch("libs.smtp.smtplib.SMTP_SSL")
    def test_smtp_send_timeout_error(self, mock_smtp_ssl: MagicMock) -> None:
        """Test SMTP send handles timeout errors."""
        # Arrange
        mock_smtp_ssl.side_effect = TimeoutError("Connection timeout")

        client = SMTPClient(
            server="smtp.example.com",
            port=465,
            username="user@example.com",
            password="password123",
            _from="noreply@example.com",
            use_tls=True,
            opportunistic_tls=False,
        )

        mail_data = {"to": "recipient@example.com", "subject": "Test", "html": "<p>Content</p>"}

        # Act & Assert
        with pytest.raises(TimeoutError):
            client.send(mail_data)


class TestMailTaskRetryLogic:
    """Test retry logic for mail sending tasks."""

    @patch("tasks.mail_reset_password_task.get_email_i18n_service")
    @patch("tasks.mail_reset_password_task.mail")
    def test_reset_password_task_success(self, mock_mail: MagicMock, mock_email_service: MagicMock) -> None:
        """Test reset password task sends email successfully."""
        # Arrange
        mock_mail.is_inited.return_value = True
        mock_service = MagicMock()
        mock_email_service.return_value = mock_service

        # Act
        send_reset_password_mail_task(language="zh-Hans", to="user@example.com", code="RESET123")

        # Assert
        mock_service.send_email.assert_called_once()
        sent = mock_service.send_email.call_args.kwargs
        assert sent["to"] == "user@example.com"
        assert sent["language_code"] == "zh-Hans"
        assert sent["template_context"] == {"to": "user@example.com", "code": "RESET123"}

    @patch("tasks.mail_reset_password_task.get_email_i18n_service")
    @patch("tasks.mail_reset_password_task.mail")
    def test_reset_password_when_account_not_exist_with_register(
        self, mock_mail: MagicMock, mock_email_service: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        """Test reset password task when account doesn't exist and registration is allowed."""
        # Arrange
        mock_mail.is_inited.return_value = True
        config_overrides(CONSOLE_WEB_URL="https://console.example.com")
        mock_service = MagicMock()
        mock_email_service.return_value = mock_service

        # Act
        send_reset_password_mail_task_when_account_not_exist(
            language="en-US", to="newuser@example.com", is_allow_register=True
        )

        # Assert
        mock_service.send_email.assert_called_once()
        sent = mock_service.send_email.call_args.kwargs
        assert sent["to"] == "newuser@example.com"
        assert sent["template_context"]["sign_up_url"] == "https://console.example.com/signup"

    @patch("tasks.mail_reset_password_task.get_email_i18n_service")
    @patch("tasks.mail_reset_password_task.mail")
    def test_reset_password_when_account_not_exist_without_register(
        self, mock_mail: MagicMock, mock_email_service: MagicMock
    ) -> None:
        """Test reset password task when account doesn't exist and registration is not allowed."""
        # Arrange
        mock_mail.is_inited.return_value = True
        mock_service = MagicMock()
        mock_email_service.return_value = mock_service

        # Act
        send_reset_password_mail_task_when_account_not_exist(
            language="en-US", to="newuser@example.com", is_allow_register=False
        )

        # Assert
        mock_service.send_email.assert_called_once()
        sent = mock_service.send_email.call_args.kwargs
        assert sent["to"] == "newuser@example.com"
        assert "template_context" not in sent


class TestInnerEmailTask:
    """Test inner email task with template rendering."""

    @patch("tasks.mail_inner_task.get_email_i18n_service")
    @patch("tasks.mail_inner_task.mail")
    @patch("tasks.mail_inner_task._render_template_with_strategy")
    def test_inner_email_task_logs_failure(
        self,
        mock_render: MagicMock,
        mock_mail: MagicMock,
        mock_email_service: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test inner email task logs failures properly."""
        # Arrange
        mock_mail.is_inited.return_value = True
        mock_render.return_value = "<p>Content</p>"
        mock_service = MagicMock()
        mock_service.send_raw_email.side_effect = Exception("Send failed")
        mock_email_service.return_value = mock_service

        to_list = ["user@example.com"]

        # Act
        with caplog.at_level(logging.ERROR, logger="tasks.mail_inner_task"):
            send_inner_email_task(to=to_list, subject="Test", body="Body", substitutions={})

        # Assert
        assert "Send enterprise mail to ['user@example.com'] failed" in caplog.text
        assert len(caplog.records) == 1
        assert caplog.records[0].exc_info is not None


class TestSendGridIntegration:
    """Test SendGrid client integration."""

    @patch("libs.sendgrid.sendgrid.SendGridAPIClient")
    def test_sendgrid_send_success(self, mock_sg_client: MagicMock) -> None:
        """Test SendGrid client sends email successfully."""
        # Arrange
        mock_client_instance = MagicMock()
        mock_sg_client.return_value = mock_client_instance
        mock_response = MagicMock()
        mock_response.status_code = 202
        mock_client_instance.client.mail.send.post.return_value = mock_response

        client = SendGridClient(sendgrid_api_key="test_api_key", _from="noreply@example.com")

        mail_data = {"to": "recipient@example.com", "subject": "Test Subject", "html": "<p>Test Content</p>"}

        # Act
        client.send(mail_data)

        # Assert
        mock_sg_client.assert_called_once_with(api_key="test_api_key")
        mock_client_instance.client.mail.send.post.assert_called_once()


class TestMailExtension:
    """Test mail extension initialization and configuration."""

    @pytest.fixture(autouse=True)
    def _smtp_config(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(
            MAIL_TYPE="smtp",
            SMTP_SERVER="smtp.example.com",
            SMTP_PORT=465,
            SMTP_USERNAME="user@example.com",
            SMTP_PASSWORD="password123",
            SMTP_USE_TLS=True,
            SMTP_OPPORTUNISTIC_TLS=False,
            MAIL_DEFAULT_SEND_FROM="noreply@example.com",
        )

    def test_mail_init_smtp_configuration(self) -> None:
        """Test mail extension initializes SMTP client correctly."""
        # Arrange
        mail = Mail()
        mock_app = MagicMock()

        # Act
        mail.init_app(mock_app)

        # Assert
        assert mail.is_inited() is True
        assert mail._client is not None

    def test_mail_init_without_mail_type(self, config_overrides: Callable[..., None]) -> None:
        """Test mail extension skips initialization when MAIL_TYPE is not set."""
        # Arrange
        config_overrides(MAIL_TYPE=None)

        mail = Mail()
        mock_app = MagicMock()

        # Act
        mail.init_app(mock_app)

        # Assert
        assert mail.is_inited() is False

    def test_mail_send_validates_parameters(self) -> None:
        """Test mail send validates required parameters."""
        # Arrange
        mail = Mail()
        mail._client = MagicMock()
        mail._default_send_from = "noreply@example.com"

        # Act & Assert - missing to
        with pytest.raises(ValueError, match="mail to is not set"):
            mail.send(to="", subject="Test", html="<p>Content</p>")

        # Act & Assert - missing subject
        with pytest.raises(ValueError, match="mail subject is not set"):
            mail.send(to="test@example.com", subject="", html="<p>Content</p>")

        # Act & Assert - missing html
        with pytest.raises(ValueError, match="mail html is not set"):
            mail.send(to="test@example.com", subject="Test", html="")

    def test_mail_send_uses_default_from(self) -> None:
        """Test mail send uses default from address when not provided."""
        # Arrange
        mail = Mail()
        mock_client = MagicMock()
        mail._client = mock_client
        mail._default_send_from = "default@example.com"

        # Act
        mail.send(to="test@example.com", subject="Test", html="<p>Content</p>")

        # Assert
        mock_client.send.assert_called_once()
        call_args = mock_client.send.call_args[0][0]
        assert call_args["from"] == "default@example.com"


class TestEmailI18nService:
    """Test email internationalization service."""

    @patch("libs.email_i18n.FlaskMailSender")
    def test_email_service_send_raw_email_single_recipient(self, mock_sender_class: MagicMock) -> None:
        """Test email service sends raw email to single recipient."""
        # Arrange
        mock_sender = MagicMock()
        mock_sender_class.return_value = mock_sender

        service = EmailI18nService(
            config={},
            renderer=MagicMock(),
            branding_service=MagicMock(),
            sender=mock_sender,
        )

        # Act
        service.send_raw_email(to="test@example.com", subject="Test", html_content="<p>Content</p>")

        # Assert
        mock_sender.send_email.assert_called_once_with(
            to="test@example.com", subject="Test", html_content="<p>Content</p>"
        )

    @patch("libs.email_i18n.FlaskMailSender")
    def test_email_service_send_raw_email_multiple_recipients(self, mock_sender_class: MagicMock) -> None:
        """Test email service sends raw email to multiple recipients."""
        # Arrange
        mock_sender = MagicMock()
        mock_sender_class.return_value = mock_sender

        service = EmailI18nService(
            config={},
            renderer=MagicMock(),
            branding_service=MagicMock(),
            sender=mock_sender,
        )

        # Act
        service.send_raw_email(
            to=["user1@example.com", "user2@example.com"], subject="Test", html_content="<p>Content</p>"
        )

        # Assert
        assert mock_sender.send_email.call_count == 2
        mock_sender.send_email.assert_any_call(to="user1@example.com", subject="Test", html_content="<p>Content</p>")
        mock_sender.send_email.assert_any_call(to="user2@example.com", subject="Test", html_content="<p>Content</p>")


class TestEdgeCasesAndErrorHandling:
    """
    Test edge cases and error handling scenarios.

    This test class covers unusual inputs, boundary conditions,
    and various error scenarios to ensure robust error handling.
    """

    def test_mail_init_invalid_smtp_config_missing_server(self, config_overrides: Callable[..., None]) -> None:
        """
        Test mail initialization fails when SMTP server is missing.

        Validates that proper error is raised when required SMTP
        configuration parameters are not provided.
        """
        # Arrange
        config_overrides(MAIL_TYPE="smtp", SMTP_SERVER=None, SMTP_PORT=465)

        mail = Mail()
        mock_app = MagicMock()

        # Act & Assert
        with pytest.raises(ValueError, match="SMTP_SERVER and SMTP_PORT are required"):
            mail.init_app(mock_app)

    def test_mail_init_invalid_smtp_opportunistic_tls_without_tls(self, config_overrides: Callable[..., None]) -> None:
        """
        Test mail initialization fails with opportunistic TLS but TLS disabled.

        Opportunistic TLS (STARTTLS) requires TLS to be enabled.
        This test ensures the configuration is validated properly.
        """
        # Arrange
        config_overrides(
            MAIL_TYPE="smtp",
            SMTP_SERVER="smtp.example.com",
            SMTP_PORT=587,
            SMTP_USE_TLS=False,
            SMTP_OPPORTUNISTIC_TLS=True,
        )

        mail = Mail()
        mock_app = MagicMock()

        # Act & Assert
        with pytest.raises(ValueError, match="SMTP_OPPORTUNISTIC_TLS is not supported without enabling SMTP_USE_TLS"):
            mail.init_app(mock_app)

    def test_mail_init_unsupported_mail_type(self, config_overrides: Callable[..., None]) -> None:
        """
        Test mail initialization fails with unsupported mail type.

        Ensures that only supported mail providers (smtp, sendgrid, resend)
        are accepted and invalid types are rejected.
        """
        # Arrange
        config_overrides(MAIL_TYPE="unsupported_provider")

        mail = Mail()
        mock_app = MagicMock()

        # Act & Assert
        with pytest.raises(ValueError, match="Unsupported mail type"):
            mail.init_app(mock_app)


class TestResendIntegration:
    """
    Test Resend email service integration.

    Resend is an alternative email provider that can be used
    instead of SMTP or SendGrid.
    """

    @pytest.fixture(autouse=True)
    def _resend_config(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(
            MAIL_TYPE="resend",
            RESEND_API_KEY="re_test_api_key",
            RESEND_API_URL=None,
            MAIL_DEFAULT_SEND_FROM="noreply@example.com",
        )

    @patch("builtins.__import__", side_effect=__import__)
    def test_mail_init_resend_configuration(self, mock_import: MagicMock) -> None:
        """
        Test mail extension initializes Resend client correctly.

        Validates that Resend API key is properly configured
        and the client is initialized.
        """
        # Arrange
        # Create mock resend module
        mock_resend = MagicMock()
        mock_emails = MagicMock()
        mock_resend.Emails = mock_emails

        # Override import for resend module
        original_import = __import__

        def custom_import(
            name: str,
            globals_: Mapping[str, object] | None = None,
            locals_: Mapping[str, object] | None = None,
            fromlist: Sequence[str] = (),
            level: int = 0,
        ) -> object:
            if name == "resend":
                return mock_resend
            return original_import(name, globals_, locals_, fromlist, level)

        mock_import.side_effect = custom_import

        mail = Mail()
        mock_app = MagicMock()

        # Act
        mail.init_app(mock_app)

        # Assert
        assert mail.is_inited() is True
        assert mock_resend.api_key == "re_test_api_key"

    @patch("builtins.__import__", side_effect=__import__)
    def test_mail_init_resend_with_custom_url(
        self, mock_import: MagicMock, config_overrides: Callable[..., None]
    ) -> None:
        """
        Test mail extension initializes Resend with custom API URL.

        Some deployments may use a custom Resend API endpoint.
        This test ensures custom URLs are properly configured.
        """
        # Arrange
        config_overrides(RESEND_API_URL="https://custom-resend.example.com")

        # Create mock resend module
        mock_resend = MagicMock()
        mock_emails = MagicMock()
        mock_resend.Emails = mock_emails

        # Override import for resend module
        original_import = __import__

        def custom_import(
            name: str,
            globals_: Mapping[str, object] | None = None,
            locals_: Mapping[str, object] | None = None,
            fromlist: Sequence[str] = (),
            level: int = 0,
        ) -> object:
            if name == "resend":
                return mock_resend
            return original_import(name, globals_, locals_, fromlist, level)

        mock_import.side_effect = custom_import

        mail = Mail()
        mock_app = MagicMock()

        # Act
        mail.init_app(mock_app)

        # Assert
        assert mail.is_inited() is True
        assert mock_resend.api_url == "https://custom-resend.example.com"

    def test_mail_init_resend_missing_api_key(self, config_overrides: Callable[..., None]) -> None:
        """
        Test mail initialization fails when Resend API key is missing.

        Resend requires an API key to function. This test ensures
        proper validation of required configuration.
        """
        # Arrange
        config_overrides(RESEND_API_KEY=None)

        mail = Mail()
        mock_app = MagicMock()

        # Act & Assert
        with pytest.raises(ValueError, match="RESEND_API_KEY is not set"):
            mail.init_app(mock_app)
