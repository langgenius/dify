import hmac
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from flask import Request
from werkzeug.exceptions import Unauthorized
from werkzeug.wrappers import Response

from configs import dify_config
from constants import (
    COOKIE_NAME_ACCESS_TOKEN,
    COOKIE_NAME_CSRF_TOKEN,
    COOKIE_NAME_PASSPORT,
    COOKIE_NAME_REFRESH_TOKEN,
    COOKIE_NAME_WEBAPP_ACCESS_TOKEN,
    HEADER_NAME_CSRF_TOKEN,
    HEADER_NAME_PASSPORT,
)
from libs.passport import PassportService

logger = logging.getLogger(__name__)

CSRF_WHITE_LIST = [
    re.compile(r"/console/api/apps/[a-f0-9-]+/workflows/draft"),
    re.compile(r"/console/api/workflow-run-archives/downloads/[a-f0-9]+/file"),
    re.compile(r"/console/api/apps/[a-f0-9-]+/(?:conversation|workflow)-log-exports/[a-f0-9-]+/file"),
    re.compile(r"/console/api/agent/[a-f0-9-]+/log-exports/[a-f0-9-]+/file"),
]
_ACCOUNT_AVATAR_FILE_PATH = re.compile(r"/console/api/accounts/[a-f0-9-]+/avatars/[a-f0-9-]+")


# server is behind a reverse proxy, so we need to check the url
def is_secure() -> bool:
    return dify_config.CONSOLE_WEB_URL.startswith("https") and dify_config.CONSOLE_API_URL.startswith("https")


def _cookie_domain() -> str | None:
    """
    Returns the normalized cookie domain.

    Leading dots are stripped from the configured domain. Historically, a leading dot
    indicated that a cookie should be sent to all subdomains, but modern browsers treat
    'example.com' and '.example.com' identically. This normalization ensures consistent
    behavior and avoids confusion.
    """
    domain = dify_config.COOKIE_DOMAIN.strip()
    domain = domain.removeprefix(".")
    return domain or None


def _real_cookie_name(cookie_name: str) -> str:
    prefixed_name = dify_config.COOKIE_NAME_PREFIX + cookie_name
    if is_secure() and _cookie_domain() is None:
        return "__Host-" + prefixed_name
    return prefixed_name


def _try_extract_from_header(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization")
    if not auth_header or " " not in auth_header:
        return None
    auth_scheme, auth_token = auth_header.split(None, 1)
    if auth_scheme.lower() != "bearer":
        return None
    return auth_token


def extract_bearer_token(request: Request) -> str | None:
    """The stripped bearer token of the ``Authorization`` header; None if absent, another scheme, or empty."""
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value:
        return None
    return value.strip()


def extract_refresh_token(request: Request) -> str | None:
    return request.cookies.get(_real_cookie_name(COOKIE_NAME_REFRESH_TOKEN))


def extract_csrf_token(request: Request) -> str | None:
    return request.headers.get(HEADER_NAME_CSRF_TOKEN)


def extract_csrf_token_from_cookie(request: Request) -> str | None:
    return request.cookies.get(_real_cookie_name(COOKIE_NAME_CSRF_TOKEN))


def extract_console_cookie_token(request: Request) -> str | None:
    """Cookie-only console session token. Used by /openapi/v1/oauth/device/*
    approval routes, which must not fall through to the Authorization header
    (that's where dfoa_/dfoe_ bearers live — they aren't JWTs)."""
    return request.cookies.get(_real_cookie_name(COOKIE_NAME_ACCESS_TOKEN))


def extract_access_token(request: Request) -> str | None:
    return extract_console_cookie_token(request) or _try_extract_from_header(request)


def is_admin_api_key_request(request: Request) -> bool:
    """Return whether the request carries the configured admin API key as a bearer token.

    Admin API key authentication is header-only so an unrelated console session cookie
    cannot shadow the bearer token used by server-to-server clients.
    """
    admin_api_key = dify_config.ADMIN_API_KEY
    bearer_token = _try_extract_from_header(request)
    if not dify_config.ADMIN_API_KEY_ENABLE or not admin_api_key or not bearer_token:
        return False
    return hmac.compare_digest(bearer_token, admin_api_key)


def extract_webapp_access_token(request: Request) -> str | None:
    return extract_webapp_cookie_token(request) or _try_extract_from_header(request)


def extract_webapp_cookie_token(request: Request) -> str | None:
    """Read the WebApp session without accepting Console cookies or bearer fallback."""
    return request.cookies.get(_real_cookie_name(COOKIE_NAME_WEBAPP_ACCESS_TOKEN))


def extract_webapp_passport(app_code: str, request: Request) -> str | None:
    return request.cookies.get(_real_cookie_name(COOKIE_NAME_PASSPORT + "-" + app_code)) or request.headers.get(
        HEADER_NAME_PASSPORT
    )


def set_access_token_to_cookie(request: Request, response: Response, token: str, samesite: str = "Lax"):
    response.set_cookie(
        _real_cookie_name(COOKIE_NAME_ACCESS_TOKEN),
        value=token,
        httponly=True,
        domain=_cookie_domain(),
        secure=is_secure(),
        samesite=samesite,
        max_age=int(dify_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60),
        path="/",
    )


def set_refresh_token_to_cookie(request: Request, response: Response, token: str):
    response.set_cookie(
        _real_cookie_name(COOKIE_NAME_REFRESH_TOKEN),
        value=token,
        httponly=True,
        domain=_cookie_domain(),
        secure=is_secure(),
        samesite="Lax",
        max_age=int(60 * 60 * 24 * dify_config.REFRESH_TOKEN_EXPIRE_DAYS),
        path="/",
    )


def set_webapp_access_token_to_cookie(
    request: Request, response: Response, token: str, *, expires_at: int, samesite: str = "Lax"
) -> None:
    """Set or expire the Web proof on the issuing host, sharing only a configured, applicable domain.

    Browsers discard the entire Set-Cookie if a separate Web API uses the Console's unrelated Domain.
    The request host can only narrow the configured scope to host-only, never select a new domain.
    """
    domain = _cookie_domain()
    if domain:
        host = urlsplit(request.host_url).hostname
        if host is None or (host != domain.lower() and not host.endswith(f".{domain.lower()}")):
            domain = None
    response.set_cookie(
        _real_cookie_name(COOKIE_NAME_WEBAPP_ACCESS_TOKEN),
        value=token,
        httponly=True,
        domain=domain,
        secure=is_secure(),
        samesite=samesite,
        expires=expires_at,
        path="/",
    )


def set_csrf_token_to_cookie(request: Request, response: Response, token: str):
    response.set_cookie(
        _real_cookie_name(COOKIE_NAME_CSRF_TOKEN),
        value=token,
        httponly=False,
        domain=_cookie_domain(),
        secure=is_secure(),
        samesite="Lax",
        max_age=int(60 * dify_config.ACCESS_TOKEN_EXPIRE_MINUTES),
        path="/",
    )


def _clear_cookie(
    response: Response,
    cookie_name: str,
    samesite: str = "Lax",
    http_only: bool = True,
):
    response.set_cookie(
        _real_cookie_name(cookie_name),
        "",
        expires=0,
        path="/",
        domain=_cookie_domain(),
        secure=is_secure(),
        httponly=http_only,
        samesite=samesite,
    )


def clear_access_token_from_cookie(response: Response, samesite: str = "Lax"):
    _clear_cookie(response, COOKIE_NAME_ACCESS_TOKEN, samesite)


def clear_webapp_access_token_from_cookie(request: Request, response: Response, samesite: str = "Lax") -> None:
    """Expire the Web proof with its original cookie scope; leave Console credentials untouched."""
    set_webapp_access_token_to_cookie(request, response, "", expires_at=0, samesite=samesite)


def clear_refresh_token_from_cookie(response: Response):
    _clear_cookie(response, COOKIE_NAME_REFRESH_TOKEN)


def clear_csrf_token_from_cookie(response: Response):
    _clear_cookie(response, COOKIE_NAME_CSRF_TOKEN, http_only=False)


def build_force_logout_cookie_headers() -> list[str]:
    """
    Generate Set-Cookie header values that clear all auth-related cookies.
    This mirrors the behavior of the standard cookie clearing helpers while
    allowing callers that do not have a Response instance to reuse the logic.
    """
    response = Response()
    clear_access_token_from_cookie(response)
    clear_csrf_token_from_cookie(response)
    clear_refresh_token_from_cookie(response)
    return response.headers.getlist("Set-Cookie")


def check_csrf_token(request: Request, user_id: str):
    # some apis are sent by beacon, so we need to bypass csrf token check
    # since these APIs are post, they are already protected by SameSite: Lax, so csrf is not required.
    if is_admin_api_key_request(request):
        return

    # A read-only image request carries the Console cookie but cannot set the CSRF header.
    if request.method in {"GET", "HEAD"} and _ACCOUNT_AVATAR_FILE_PATH.fullmatch(request.path):
        return

    def _unauthorized():
        raise Unauthorized("CSRF token is missing or invalid.")

    for pattern in CSRF_WHITE_LIST:
        if pattern.fullmatch(request.path):
            return

    csrf_token = extract_csrf_token(request)
    csrf_token_from_cookie = extract_csrf_token_from_cookie(request)

    if csrf_token != csrf_token_from_cookie:
        _unauthorized()

    if not csrf_token:
        _unauthorized()
    try:
        verified = PassportService().verify(csrf_token)
    except Exception:
        _unauthorized()

    if verified.get("sub") != user_id:
        _unauthorized()

    exp: int | None = verified.get("exp")
    if not exp or exp < int(datetime.now(UTC).timestamp()):
        _unauthorized()


def generate_csrf_token(user_id: str) -> str:
    exp_dt = datetime.now(UTC) + timedelta(minutes=dify_config.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "exp": int(exp_dt.timestamp()),
        "sub": user_id,
    }
    return PassportService().issue(payload)
