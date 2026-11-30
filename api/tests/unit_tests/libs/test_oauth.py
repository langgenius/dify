import urllib.parse
from collections.abc import Callable
from unittest.mock import MagicMock, patch

import httpx
import pytest
from itsdangerous import TimestampSigner

from enums.account import LoginMode
from libs.oauth import (
    AccountOAuthState,
    GitHubOAuth,
    GoogleOAuth,
    OAuth,
    OAuthUserInfo,
    decode_account_oauth_state,
    decode_oauth_state,
    encode_account_oauth_state,
    encode_oauth_state,
)


def test_oauth_base_methods_raise_not_implemented() -> None:
    oauth = OAuth(client_id="id", client_secret="sec", redirect_uri="uri")

    with pytest.raises(NotImplementedError):
        oauth.get_authorization_url()

    with pytest.raises(NotImplementedError):
        oauth.get_access_token("code")

    with pytest.raises(NotImplementedError):
        oauth.get_raw_user_info("token")

    with pytest.raises(NotImplementedError):
        oauth._transform_user_info({})


def test_oauth_state_round_trips_login_context() -> None:
    state = encode_oauth_state(
        invite_token="invite-123",
        timezone="Asia/Shanghai",
        language="zh-Hans",
        redirect_url="/apps?category=workflow",
    )

    assert decode_oauth_state(state) == {
        "invite_token": "invite-123",
        "timezone": "Asia/Shanghai",
        "language": "zh-Hans",
        "redirect_url": "/apps?category=workflow",
    }


def test_oauth_state_returns_empty_payload_for_invalid_state() -> None:
    assert decode_oauth_state("invalid-state") == {}


class BaseOAuthTest:
    """Base class for OAuth provider tests with common fixtures"""

    @pytest.fixture
    def oauth_config(self) -> dict[str, str]:
        return {
            "client_id": "test_client_id",
            "client_secret": "test_client_secret",
            "redirect_uri": "http://localhost/callback",
        }

    def parse_auth_url(self, url: str) -> tuple[urllib.parse.ParseResult, dict[str, list[str]]]:
        """Helper to parse authorization URL"""
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        return parsed, params


class TestGitHubOAuth(BaseOAuthTest):
    @pytest.fixture
    def oauth(self, oauth_config: dict[str, str]) -> GitHubOAuth:
        return GitHubOAuth(oauth_config["client_id"], oauth_config["client_secret"], oauth_config["redirect_uri"])

    @pytest.mark.parametrize(
        ("invite_token", "timezone", "language", "expected_state"),
        [
            (None, None, None, None),
            ("test_invite_token", None, None, {"invite_token": "test_invite_token"}),
            ("", None, None, None),
            (None, "Asia/Shanghai", None, {"timezone": "Asia/Shanghai"}),
            (None, None, "zh-Hans", {"language": "zh-Hans"}),
            (
                "test_invite_token",
                "Asia/Shanghai",
                "zh-Hans",
                {"invite_token": "test_invite_token", "timezone": "Asia/Shanghai", "language": "zh-Hans"},
            ),
        ],
    )
    def test_should_generate_authorization_url_correctly(
        self,
        oauth: GitHubOAuth,
        oauth_config: dict[str, str],
        invite_token: str | None,
        timezone: str | None,
        language: str | None,
        expected_state: dict[str, str] | None,
    ) -> None:
        url = oauth.get_authorization_url(invite_token, timezone=timezone, language=language)
        parsed, params = self.parse_auth_url(url)

        assert parsed.scheme == "https"
        assert parsed.netloc == "github.com"
        assert parsed.path == "/login/oauth/authorize"
        assert params["client_id"][0] == oauth_config["client_id"]
        assert params["redirect_uri"][0] == oauth_config["redirect_uri"]
        assert params["scope"][0] == "user:email"

        if expected_state:
            assert decode_oauth_state(params["state"][0]) == expected_state
        else:
            assert "state" not in params

    def test_should_preserve_redirect_url_in_state(self, oauth: GitHubOAuth) -> None:
        redirect_url = "/apps?category=workflow"

        url = oauth.get_authorization_url(redirect_url=redirect_url)
        _, params = self.parse_auth_url(url)

        assert decode_oauth_state(params["state"][0]) == {"redirect_url": redirect_url}

    @pytest.mark.parametrize(
        ("response_data", "expected_token", "should_raise"),
        [
            ({"access_token": "test_token"}, "test_token", False),
            ({"error": "invalid_grant"}, None, True),
            ({}, None, True),
        ],
    )
    @patch("libs.oauth._http_client.post", autospec=True)
    def test_should_retrieve_access_token(
        self,
        mock_post: MagicMock,
        oauth: GitHubOAuth,
        response_data: dict[str, str],
        expected_token: str | None,
        should_raise: bool,
    ) -> None:
        mock_post.return_value = httpx.Response(200, json=response_data)

        if should_raise:
            with pytest.raises(ValueError, match="Error in GitHub OAuth: \\{\\}") as exc_info:
                oauth.get_access_token("test_code")
            assert "Error in GitHub OAuth" in str(exc_info.value)
        else:
            token = oauth.get_access_token("test_code")
            assert token == expected_token

    @pytest.mark.parametrize(
        ("user_data", "email_data", "expected_email"),
        [
            # User with primary email from /user/emails (no email in profile)
            (
                {"id": 12345, "login": "testuser", "name": "Test User"},
                [
                    {"email": "secondary@example.com", "primary": False},
                    {"email": "primary@example.com", "primary": True},
                ],
                "primary@example.com",
            ),
            # User with private email (null email and name from API)
            (
                {"id": 12345, "login": "testuser", "name": None, "email": None},
                [{"email": "primary@example.com", "primary": True}],
                "primary@example.com",
            ),
            # User with only verified (non-primary) email
            (
                {"id": 12345, "login": "testuser", "name": "Test User"},
                [{"email": "verified@example.com", "primary": False, "verified": True}],
                "verified@example.com",
            ),
        ],
    )
    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_retrieve_user_info_correctly(
        self,
        mock_get: MagicMock,
        oauth: GitHubOAuth,
        user_data: dict[str, object],
        email_data: list[dict[str, object]],
        expected_email: str,
    ) -> None:
        user_response = httpx.Response(200, json=user_data, request=httpx.Request("GET", oauth._USER_INFO_URL))
        email_response = httpx.Response(200, json=email_data, request=httpx.Request("GET", oauth._EMAIL_INFO_URL))

        mock_get.side_effect = [user_response, email_response]

        user_info = oauth.get_user_info("test_token")

        assert user_info.id == str(user_data["id"])
        assert user_info.name == (user_data["name"] or "")
        assert user_info.email == expected_email
        # The profile email is absent/null, so /user/emails should be called
        assert mock_get.call_count == 2

    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_skip_email_endpoint_when_profile_email_present(
        self, mock_get: MagicMock, oauth: GitHubOAuth
    ) -> None:
        """When the /user profile already contains an email, do not call /user/emails."""
        user_response = httpx.Response(
            200,
            json={"id": 12345, "login": "testuser", "name": "Test User", "email": "profile@example.com"},
            request=httpx.Request("GET", oauth._USER_INFO_URL),
        )
        mock_get.return_value = user_response

        user_info = oauth.get_user_info("test_token")

        assert user_info.email == "profile@example.com"
        # Only /user should be called; /user/emails should be skipped
        mock_get.assert_called_once()

    @pytest.mark.parametrize(
        ("user_data", "email_data"),
        [
            # User with no emails at all
            ({"id": 12345, "login": "testuser", "name": "Test User"}, []),
            # User with only unverified secondary email
            (
                {"id": 12345, "login": "testuser", "name": "Test User"},
                [{"email": "secondary@example.com", "primary": False, "verified": False}],
            ),
            # User with private email and no entries in emails endpoint
            (
                {"id": 12345, "login": "testuser", "name": None, "email": None},
                [],
            ),
        ],
    )
    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_use_noreply_email_when_no_usable_email(
        self, mock_get: MagicMock, oauth: GitHubOAuth, user_data: dict[str, object], email_data: list[dict[str, object]]
    ) -> None:
        user_response = httpx.Response(200, json=user_data, request=httpx.Request("GET", oauth._USER_INFO_URL))
        email_response = httpx.Response(200, json=email_data, request=httpx.Request("GET", oauth._EMAIL_INFO_URL))

        mock_get.side_effect = [user_response, email_response]

        user_info = oauth.get_user_info("test_token")

        assert user_info.id == str(user_data["id"])
        assert user_info.email == "12345@users.noreply.github.com"

    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_use_noreply_email_when_email_endpoint_fails(self, mock_get: MagicMock, oauth: GitHubOAuth) -> None:
        user_response = httpx.Response(
            200,
            json={"id": 12345, "login": "testuser", "name": "Test User"},
            request=httpx.Request("GET", oauth._USER_INFO_URL),
        )
        email_response = httpx.Response(403, request=httpx.Request("GET", oauth._EMAIL_INFO_URL))

        mock_get.side_effect = [user_response, email_response]

        user_info = oauth.get_user_info("test_token")

        assert user_info.id == "12345"
        assert user_info.email == "12345@users.noreply.github.com"

    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_handle_network_errors(self, mock_get: MagicMock, oauth: GitHubOAuth) -> None:
        mock_get.side_effect = httpx.RequestError("Network error")

        with pytest.raises(httpx.RequestError):
            oauth.get_raw_user_info("test_token")


class TestGoogleOAuth(BaseOAuthTest):
    @pytest.fixture
    def oauth(self, oauth_config: dict[str, str]) -> GoogleOAuth:
        return GoogleOAuth(oauth_config["client_id"], oauth_config["client_secret"], oauth_config["redirect_uri"])

    @pytest.mark.parametrize(
        ("invite_token", "timezone", "language", "expected_state"),
        [
            (None, None, None, None),
            ("test_invite_token", None, None, {"invite_token": "test_invite_token"}),
            ("", None, None, None),
            (None, "Asia/Shanghai", None, {"timezone": "Asia/Shanghai"}),
            (None, None, "zh-Hans", {"language": "zh-Hans"}),
            (
                "test_invite_token",
                "Asia/Shanghai",
                "zh-Hans",
                {"invite_token": "test_invite_token", "timezone": "Asia/Shanghai", "language": "zh-Hans"},
            ),
        ],
    )
    def test_should_generate_authorization_url_correctly(
        self,
        oauth: GoogleOAuth,
        oauth_config: dict[str, str],
        invite_token: str | None,
        timezone: str | None,
        language: str | None,
        expected_state: dict[str, str] | None,
    ) -> None:
        url = oauth.get_authorization_url(invite_token, timezone=timezone, language=language)
        parsed, params = self.parse_auth_url(url)

        assert parsed.scheme == "https"
        assert parsed.netloc == "accounts.google.com"
        assert parsed.path == "/o/oauth2/v2/auth"
        assert params["client_id"][0] == oauth_config["client_id"]
        assert params["redirect_uri"][0] == oauth_config["redirect_uri"]
        assert params["response_type"][0] == "code"
        assert params["scope"][0] == "openid email"

        if expected_state:
            assert decode_oauth_state(params["state"][0]) == expected_state
        else:
            assert "state" not in params

    def test_should_preserve_redirect_url_in_state(self, oauth: GoogleOAuth) -> None:
        redirect_url = "/apps?category=workflow"

        url = oauth.get_authorization_url(redirect_url=redirect_url)
        _, params = self.parse_auth_url(url)

        assert decode_oauth_state(params["state"][0]) == {"redirect_url": redirect_url}

    @pytest.mark.parametrize(
        ("response_data", "expected_token", "should_raise"),
        [
            ({"access_token": "test_token"}, "test_token", False),
            ({"error": "invalid_grant"}, None, True),
            ({}, None, True),
        ],
    )
    @patch("libs.oauth._http_client.post", autospec=True)
    def test_should_retrieve_access_token(
        self,
        mock_post: MagicMock,
        oauth: GoogleOAuth,
        oauth_config: dict[str, str],
        response_data: dict[str, str],
        expected_token: str | None,
        should_raise: bool,
    ) -> None:
        mock_post.return_value = httpx.Response(200, json=response_data)

        if should_raise:
            with pytest.raises(ValueError, match="Error in Google OAuth: \\{\\}") as exc_info:
                oauth.get_access_token("test_code")
            assert "Error in Google OAuth" in str(exc_info.value)
        else:
            token = oauth.get_access_token("test_code")
            assert token == expected_token

        mock_post.assert_called_once_with(
            oauth._TOKEN_URL,
            data={
                "client_id": oauth_config["client_id"],
                "client_secret": oauth_config["client_secret"],
                "code": "test_code",
                "grant_type": "authorization_code",
                "redirect_uri": oauth_config["redirect_uri"],
            },
            headers={"Accept": "application/json"},
        )

    @pytest.mark.parametrize(
        ("user_data", "expected_name"),
        [
            ({"sub": "123", "email": "test@example.com", "email_verified": True}, ""),
            ({"sub": "123", "email": "test@example.com", "name": "Test User"}, ""),  # Always returns empty string
        ],
    )
    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_retrieve_user_info_correctly(
        self, mock_get: MagicMock, oauth: GoogleOAuth, user_data: dict[str, object], expected_name: str
    ) -> None:
        mock_get.return_value = httpx.Response(200, json=user_data, request=httpx.Request("GET", oauth._USER_INFO_URL))

        user_info = oauth.get_user_info("test_token")

        assert user_info.id == user_data["sub"]
        assert user_info.name == expected_name
        assert user_info.email == user_data["email"]

        mock_get.assert_called_once_with(oauth._USER_INFO_URL, headers={"Authorization": "Bearer test_token"})

    @pytest.mark.parametrize(
        "exception_type",
        [
            httpx.HTTPError,
            httpx.ConnectError,
            httpx.TimeoutException,
        ],
    )
    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_handle_http_errors(
        self, mock_get: MagicMock, oauth: GoogleOAuth, exception_type: type[httpx.HTTPError]
    ) -> None:
        mock_get.side_effect = exception_type("Error")

        with pytest.raises(exception_type):
            oauth.get_raw_user_info("invalid_token")

    @patch("libs.oauth._http_client.get", autospec=True)
    def test_should_handle_http_status_errors(self, mock_get: MagicMock, oauth: GoogleOAuth) -> None:
        response = httpx.Response(401, request=httpx.Request("GET", oauth._USER_INFO_URL))
        mock_get.return_value = response

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            oauth.get_raw_user_info("invalid_token")

        assert exc_info.value.response is response


class TestOAuthUserInfo:
    @pytest.mark.parametrize(
        "user_data",
        [
            {"id": "123", "name": "Test User", "email": "test@example.com"},
            {"id": "456", "name": "", "email": "user@domain.com"},
            {"id": "789", "name": "Another User", "email": "another@test.org"},
        ],
    )
    def test_should_create_user_info_dataclass(self, user_data: dict[str, str]) -> None:
        user_info = OAuthUserInfo(**user_data)

        assert user_info.id == user_data["id"]
        assert user_info.name == user_data["name"]
        assert user_info.email == user_data["email"]


def test_account_oauth_state_is_signed_and_expires(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(SECRET_KEY="end-user-state-test-key")
    now = 1000
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda _self: now)
    original = AccountOAuthState(
        mode=LoginMode.END_USER,
        provider="github",
        nonce="nonce",
        context={"redirect_url": "/chatbot/code?q=a%26b#result"},
    )
    state = encode_account_oauth_state(original)
    assert decode_account_oauth_state(state) == original
    with pytest.raises(ValueError, match="Invalid or expired"):
        decode_account_oauth_state(state + "tampered")
    now += 601
    with pytest.raises(ValueError, match="Invalid or expired"):
        decode_account_oauth_state(state)


@pytest.mark.parametrize("provider", [GitHubOAuth, GoogleOAuth])
def test_provider_authorization_preserves_protected_state(provider: type[OAuth]) -> None:
    oauth = provider(client_id="client", client_secret="secret", redirect_uri="https://api.example.com/callback")
    url = oauth.get_authorization_url(state="end_user.signed-context", redirect_url="/ignored-legacy-target")
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"] == ["end_user.signed-context"]
