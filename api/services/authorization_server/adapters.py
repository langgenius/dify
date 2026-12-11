"""Runtime adapters of the authorization server's ports."""

from __future__ import annotations

from core.helper import ssrf_proxy
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES


def fetch_client_metadata(url: str) -> tuple[int, bytes]:
    """Client metadata documents come from arbitrary HTTPS URLs: go through the SSRF proxy.

    The body is streamed and reading stops at the size cap, so an oversized (or endless) document
    is refused without being loaded: ``ResponseLimitError`` for the registry to report.
    """
    response = ssrf_proxy.make_request(
        "GET",
        url,
        max_retries=0,
        stream_response=True,
        timeout=5.0,
        follow_redirects=False,
        # The cap is on decoded bytes, which only an identity response lets the reader enforce.
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
    )
    buffered = ssrf_proxy.buffer_response(response, max_response_bytes=CLIENT_METADATA_MAX_BYTES)
    return buffered.status_code, buffered.content
