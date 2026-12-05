"""Browser cookies for individually bound Console plugin OAuth callbacks."""

from urllib.parse import urlsplit

from flask import make_response, render_template_string, request
from werkzeug import Response

from configs import dify_config
from libs.exception import BaseHTTPException
from services.plugin.oauth_state import oauth_state_digest


def set_attempt_cookie(
    response: Response, kind: str, digest: str, context_id: str, max_age: int, callback: str
) -> Response:
    """Scope this attempt's cookie to the registered callback and its Redis lifetime."""
    response.set_cookie(
        f"{kind}_oauth_{digest}",
        context_id,
        path=urlsplit(callback).path,
        max_age=max_age,
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
    )
    response.cache_control.no_store = True
    return response


def callback_attempt(kind: str, provider: str) -> tuple[str, str | None]:
    """Select only the browser nonce for the provider state on this redirect."""
    digest = oauth_state_digest(provider, request.query_string)
    return digest, request.cookies.get(f"{kind}_oauth_{digest}")


def clear_attempt_cookie(response: Response, kind: str, digest: str, callback: str) -> Response:
    """Expire only the completed attempt, preserving every other tab's authorization."""
    response.delete_cookie(
        f"{kind}_oauth_{digest}",
        path=urlsplit(callback).path,
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
    )
    return response


def oauth_restart_response(section: str, error: BaseHTTPException) -> Response:
    """Give browser callbacks a fresh start in Console when their original attempt cannot be verified."""
    if request.accept_mimetypes.best_match(("application/json", "text/html")) != "text/html":
        raise error
    response = make_response(
        render_template_string(
            """<!doctype html><html lang="en"><meta charset="utf-8"><title>Restart authorization</title>
            <main><h1>Restart authorization</h1>
            <p>This authorization attempt is no longer valid. Open the integration and start authorization again.</p>
            <a href="{{ settings_url }}">Open integration settings</a></main></html>""",
            settings_url=f"{dify_config.CONSOLE_WEB_URL.rstrip('/')}/integrations/{section}",
        ),
        error.code,
    )
    response.cache_control.no_store = True
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
