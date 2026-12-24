"""HTTP transport for OTLP destinations with their own header configuration."""

from collections.abc import Mapping
from typing import override

from opentelemetry.exporter.otlp.proto.http.version import __version__
from requests import PreparedRequest, Request, Session


class OTLPHeaderSession(Session):
    """Keep one exporter's headers independent of process-wide OTLP credentials."""

    def __init__(self, headers: Mapping[str, str]) -> None:
        """Copy the destination headers into a fresh session without changing SDK environment settings."""
        super().__init__()
        self.headers["Content-Type"] = "application/x-protobuf"
        self.headers["User-Agent"] = f"OTel-OTLP-Exporter-Python/{__version__}"
        self.headers.update(headers)

    @override
    def prepare_request(self, request: Request) -> PreparedRequest:
        """Prepare an SDK POST with only session headers and its supported compression encoding.

        The SDK merges environment headers into every request even with explicit headers.
        Discard that mapping before Requests prepares the body and calculates Content-Length.
        """
        encoding = request.headers.get("Content-Encoding")
        request.headers = {"Content-Encoding": encoding} if encoding in ("gzip", "deflate") else {}
        return super().prepare_request(request)
