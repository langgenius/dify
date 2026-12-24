"""Local OTLP/HTTP receiver for exporter tests."""

from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import override

import pytest


@contextmanager
def otlp_receiver(
    monkeypatch: pytest.MonkeyPatch, *, signal_headers: bool
) -> Generator[tuple[str, list[tuple[str, dict[str, str]]]]]:
    """Install synthetic SDK headers and collect real exports until the caller shuts down both providers."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_COMPRESSION", "gzip")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_METRICS_COMPRESSION", "deflate")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "Authorization=global,x-global=global")
    for signal in ("TRACES", "METRICS"):
        key = f"OTEL_EXPORTER_OTLP_{signal}_HEADERS"
        if signal_headers:
            monkeypatch.setenv(key, f"authorization={signal},x-signal={signal}")
        else:
            monkeypatch.delenv(key, raising=False)

    received: list[tuple[str, dict[str, str]]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.send_header("Content-Length", "0")
            self.end_headers()

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            thread.join(timeout=5)
