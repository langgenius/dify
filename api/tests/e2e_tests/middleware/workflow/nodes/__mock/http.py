import os
from collections.abc import Mapping
from json import dumps

import pytest

from core.helper.ssrf_proxy import graphon_ssrf_proxy
from graphon.http import HttpClientProtocol, HttpResponse

MOCK = os.getenv("MOCK_SWITCH", "false") == "true"


class EchoHttpClient:
    """Answer workflow requests in memory without replacing the shared SSRF transport."""

    max_retries_exceeded_error = graphon_ssrf_proxy.max_retries_exceeded_error
    request_error = graphon_ssrf_proxy.request_error

    def _respond(
        self,
        url: str,
        max_retries: int = 0,
        *,
        headers: Mapping[str, str] | None = None,
        data: object = None,
        files: object = None,
        json: object = None,
        content: str | bytes | None = None,
        **options: object,
    ) -> HttpResponse:
        """Return a 404 for the missing URL or echo the supplied headers and body."""
        if url == "http://404.com":
            return HttpResponse(status_code=404, url=url, content=b"Not Found")

        for payload in (data, files, json):
            if payload is not None:
                return HttpResponse(status_code=200, url=url, headers=headers, content=dumps(payload).encode())

        body = content.encode() if isinstance(content, str) else content
        return HttpResponse(status_code=200, url=url, headers=headers, content=b"OK" if body is None else body)

    get = head = post = put = delete = patch = _respond


@pytest.fixture
def setup_http_mock() -> HttpClientProtocol:
    """Give each offline test its own client and keep the SSRF adapter for live runs."""
    return EchoHttpClient() if MOCK else graphon_ssrf_proxy
