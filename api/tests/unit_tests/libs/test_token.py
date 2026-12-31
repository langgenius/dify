from collections.abc import Callable
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import cast
from unittest.mock import MagicMock

import pytest
from flask import Flask, Request
from flask import request as flask_request
from werkzeug.exceptions import Unauthorized
from werkzeug.wrappers import Response

from constants import COOKIE_NAME_ACCESS_TOKEN, COOKIE_NAME_WEBAPP_ACCESS_TOKEN
from libs import token
from libs.token import extract_access_token, extract_webapp_access_token, set_csrf_token_to_cookie

CURRENT_AVATAR_PATH = (
    "/console/api/accounts/11111111-1111-1111-1111-111111111111/avatars/22222222-2222-2222-2222-222222222222"
)


@dataclass(eq=False, repr=False)
class MockRequest:
    headers: dict[str, str]
    cookies: dict[str, str]
    args: dict[str, str]
    path: str = "/console/api/test"
    method: str = "GET"


@pytest.mark.parametrize("secure", [False, True])
def test_extract_access_token(config_overrides: Callable[..., None], secure: bool) -> None:
    scheme = "https" if secure else "http"
    config_overrides(
        CONSOLE_WEB_URL=f"{scheme}://console.example.invalid",
        CONSOLE_API_URL=f"{scheme}://api.example.invalid",
        COOKIE_DOMAIN="",
    )

    def _mock_request(headers: dict[str, str], cookies: dict[str, str], args: dict[str, str]) -> Request:
        return cast(Request, MockRequest(headers, cookies, args))

    test_cases = [
        (_mock_request({"Authorization": "Bearer 123"}, {}, {}), "123", "123"),
        (_mock_request({}, {token._real_cookie_name(COOKIE_NAME_ACCESS_TOKEN): "123"}, {}), "123", None),
        (_mock_request({}, {}, {}), None, None),
        (_mock_request({"Authorization": "Bearer_aaa 123"}, {}, {}), None, None),
        (_mock_request({}, {token._real_cookie_name(COOKIE_NAME_WEBAPP_ACCESS_TOKEN): "123"}, {}), None, "123"),
    ]
    for request, expected_console, expected_webapp in test_cases:
        assert extract_access_token(request) == expected_console
        assert extract_webapp_access_token(request) == expected_webapp


def test_real_cookie_name_uses_host_prefix_without_domain(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        CONSOLE_WEB_URL="https://console.example.com",
        CONSOLE_API_URL="https://api.example.com",
        COOKIE_DOMAIN="",
    )

    assert token._real_cookie_name("csrf_token") == "__Host-csrf_token"


def test_real_cookie_name_without_host_prefix_when_domain_present(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        CONSOLE_WEB_URL="https://console.example.com",
        CONSOLE_API_URL="https://api.example.com",
        COOKIE_DOMAIN=".example.com",
    )

    assert token._real_cookie_name("csrf_token") == "csrf_token"


def test_real_cookie_name_places_prefix_after_host_prefix(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        CONSOLE_WEB_URL="https://console.example.com",
        CONSOLE_API_URL="https://api.example.com",
        COOKIE_DOMAIN="",
        COOKIE_NAME_PREFIX="dify-",
    )

    assert token._real_cookie_name("csrf_token") == "__Host-dify-csrf_token"


def test_real_cookie_name_prepends_prefix_when_domain_present(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        CONSOLE_WEB_URL="https://console.example.com",
        CONSOLE_API_URL="https://api.example.com",
        COOKIE_DOMAIN=".example.com",
        COOKIE_NAME_PREFIX="dify-",
    )

    assert token._real_cookie_name("csrf_token") == "dify-csrf_token"


def test_set_csrf_cookie_includes_domain_when_configured(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        CONSOLE_WEB_URL="https://console.example.com",
        CONSOLE_API_URL="https://api.example.com",
        COOKIE_DOMAIN=".example.com",
    )

    response = Response()
    request = MagicMock()

    set_csrf_token_to_cookie(request, response, "abc123")

    cookies = response.headers.getlist("Set-Cookie")
    assert any("csrf_token=abc123" in c for c in cookies)
    assert any("Domain=example.com" in c for c in cookies)
    assert all("__Host-" not in c for c in cookies)


@pytest.mark.parametrize(("host", "domain"), [("apps.example.com", "example.com"), ("apps.notexample.com", "")])
def test_webapp_login_and_logout_only_share_an_applicable_cookie_domain(
    app: Flask, config_overrides: Callable[..., None], host: str, domain: str
) -> None:
    config_overrides(
        COOKIE_DOMAIN=".example.com",
        CONSOLE_API_URL="https://api.example.com",
        CONSOLE_WEB_URL="https://console.example.com",
    )
    response = Response()
    with app.test_request_context("/api/account/session", base_url=f"https://{host}"):
        token.set_webapp_access_token_to_cookie(flask_request, response, "proof", expires_at=2_000_000_000)
        token.clear_webapp_access_token_from_cookie(flask_request, response)
    issued, cleared = response.headers.getlist("Set-Cookie")
    for header, value in [(issued, "proof"), (cleared, "")]:
        cookie = SimpleCookie(header)[COOKIE_NAME_WEBAPP_ACCESS_TOKEN]
        assert cookie.value == value
        assert cookie["domain"] == domain
        assert cookie["secure"]
        assert cookie["httponly"]


def test_workflow_run_archive_download_file_bypasses_csrf() -> None:
    request = cast(
        Request,
        MockRequest(
            headers={},
            cookies={},
            args={},
            path="/console/api/workflow-run-archives/downloads/5923ce20291444af45f0580fb49f1cc9/file",
        ),
    )

    token.check_csrf_token(request, "account-1")


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_current_account_avatar_read_bypasses_csrf(method: str) -> None:
    with Flask(__name__).test_request_context(CURRENT_AVATAR_PATH, method=method):
        token.check_csrf_token(flask_request, "account-1")


def test_current_account_avatar_post_requires_csrf() -> None:
    with Flask(__name__).test_request_context(CURRENT_AVATAR_PATH, method="POST"), pytest.raises(Unauthorized):
        token.check_csrf_token(flask_request, "account-1")


def test_non_whitelisted_path_requires_csrf() -> None:
    request = cast(Request, MockRequest(headers={}, cookies={}, args={}, path="/console/api/test"))

    with pytest.raises(Unauthorized):
        token.check_csrf_token(request, "account-1")


def test_exact_workflow_draft_path_bypasses_csrf() -> None:
    request = cast(
        Request,
        MockRequest(
            headers={},
            cookies={},
            args={},
            path="/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft",
        ),
    )

    token.check_csrf_token(request, "account-1")


@pytest.mark.parametrize(
    "path",
    [
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft/variables",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft/nodes/node-1/variables",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft/conversation-variables",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft/iteration/nodes/node-1/run",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflows/draft/loop/nodes/node-1/run",
        "/console/api/workflow-run-archives/downloads/5923ce20291444af45f0580fb49f1cc9/file/extra",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/conversation-log-exports",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/conversation-log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/conversation-log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8/file",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/conversation-log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8/download-url",
        "/console/api/apps/5923ce20-2914-44af-45f0-580fb49f1cc9/workflow-log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8/download-url",
        "/console/api/agent/5923ce20-2914-44af-45f0-580fb49f1cc9/log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8/file",
        "/console/api/agent/5923ce20-2914-44af-45f0-580fb49f1cc9/log-exports/5923ce20-2914-44af-45f0-580fb49f1cc8/download-url",
    ],
)
def test_whitelist_prefix_paths_still_require_csrf(path: str) -> None:
    request = cast(Request, MockRequest(headers={}, cookies={}, args={}, path=path))

    with pytest.raises(Unauthorized):
        token.check_csrf_token(request, "account-1")


def test_admin_api_key_header_bypasses_csrf_when_console_cookie_is_present(
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(
        ADMIN_API_KEY_ENABLE=True,
        ADMIN_API_KEY="admin-key",
        CONSOLE_WEB_URL="http://console.example.com",
        CONSOLE_API_URL="http://api.example.com",
        COOKIE_DOMAIN="",
    )
    request = cast(
        Request,
        MockRequest(
            headers={"Authorization": "Bearer admin-key"},
            cookies={COOKIE_NAME_ACCESS_TOKEN: "console-session"},
            args={},
        ),
    )

    token.check_csrf_token(request, "account-1")
