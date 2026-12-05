"""Transport adapter for provider OAuth redirects."""

from contextlib import closing
from urllib.parse import urlsplit

from flask import Request
from werkzeug.test import EnvironBuilder

from core.plugin.utils.http_parser import serialize_request


def serialize_oauth_request(callback_url: str, query_string: bytes) -> bytes:
    """Rebuild a GET from the configured endpoint and encoded provider parameters for plugin dispatch."""
    if any(char in query_string for char in (b"\r", b"\n", b" ")):
        raise ValueError("Invalid OAuth callback query")
    url = urlsplit(callback_url)
    origin = f"{url.scheme}://{url.netloc}" if url.netloc else None
    with closing(
        EnvironBuilder(path=url.path, base_url=origin, query_string=query_string.decode(), method="GET")
    ) as builder:
        return serialize_request(Request(builder.get_environ()))
