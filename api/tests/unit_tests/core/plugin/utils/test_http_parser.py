from io import BytesIO

import pytest
from flask import Request, Response
from werkzeug.datastructures import FileStorage, Headers
from werkzeug.test import EnvironBuilder

from core.plugin.utils.http_parser import (
    deserialize_request,
    deserialize_response,
    serialize_request,
    serialize_response,
)


class TestSerializeRequest:
    @pytest.mark.parametrize(
        ("query_string", "target"),
        [
            pytest.param("", b"/api/search", id="no-query"),
            pytest.param("q=test&limit=10", b"/api/search?q=test&limit=10", id="simple-query"),
            pytest.param("q=what?", b"/api/search?q=what?", id="trailing-question-mark"),
            pytest.param("q=a?b?c", b"/api/search?q=a?b?c", id="internal-question-marks"),
        ],
    )
    def test_query_string(self, query_string: str, target: bytes) -> None:
        """A '?' in the query is data; only the separator of an empty query is dropped."""
        request = Request(EnvironBuilder(path="/api/search", query_string=query_string).get_environ())

        raw_data = serialize_request(request)

        assert raw_data == b"GET " + target + b" HTTP/1.1\r\nHost: localhost\r\n\r\n"
        restored_request = deserialize_request(raw_data)
        assert restored_request.method == "GET"
        assert restored_request.path == "/api/search"
        assert restored_request.query_string == query_string.encode()
        assert dict(restored_request.headers) == {"Host": "localhost"}

    def test_without_headers(self) -> None:
        environ = EnvironBuilder(path="/api/test").get_environ()
        del environ["HTTP_HOST"]

        assert serialize_request(Request(environ)) == b"GET /api/test HTTP/1.1\r\n\r\n"

    def test_headers_and_body(self) -> None:
        request = Request(
            EnvironBuilder(
                method="POST",
                path="/api/data",
                content_type="application/json",
                headers=Headers({"Authorization": "Bearer token123", "X-Custom-Header": "custom-value"}),
                data=b'{"value": 123}',
            ).get_environ()
        )

        assert serialize_request(request) == (
            b"POST /api/data HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: 14\r\n"
            b"Authorization: Bearer token123\r\n"
            b"X-Custom-Header: custom-value\r\n"
            b"\r\n"
            b'{"value": 123}'
        )


class TestDeserializeRequest:
    @pytest.mark.parametrize(
        ("newline", "body"),
        [
            pytest.param(b"\r\n", b"line1\r\n\r\nline2\n\n\x00\xff", id="crlf"),
            pytest.param(b"\n", b"line1\n\nline2\r\n\x00\xff", id="lf"),
        ],
    )
    def test_full_request(self, newline: bytes, body: bytes) -> None:
        """Only the first blank line separates the headers from the body."""
        head = [
            b"POST /api/data?q=a%26b&limit=10 HTTP/1.1",
            b"Host: api.example.com:8000",
            b"Content-Type: text/plain",
            b"Content-Length: " + str(len(body)).encode(),
            b"Authorization: Bearer token123",
            b"X-Callback: https://example.com/hook",
        ]

        request = deserialize_request(newline.join([*head, b"", body]))

        assert request.method == "POST"
        assert request.url == "http://api.example.com:8000/api/data?q=a%26b&limit=10"
        assert request.args.to_dict(flat=False) == {"q": ["a&b"], "limit": ["10"]}
        assert dict(request.headers) == {
            "Host": "api.example.com:8000",
            "Content-Type": "text/plain",
            "Content-Length": str(len(body)),
            "Authorization": "Bearer token123",
            "X-Callback": "https://example.com/hook",
        }
        assert request.get_data() == body

    @pytest.mark.parametrize("newline", [b"\r\n", b"\n"])
    def test_body_without_content_length(self, newline: bytes) -> None:
        raw_data = newline.join([b"PUT /api/text HTTP/1.1", b"Host: localhost", b"", b"line1\r\nline2"])

        request = deserialize_request(raw_data)

        assert request.method == "PUT"
        assert request.content_length == 12
        assert request.get_data() == b"line1\r\nline2"

    @pytest.mark.parametrize("request_line", [b"GET / HTTP/1.1", b"GET /"])
    def test_request_line_only(self, request_line: bytes) -> None:
        request = deserialize_request(request_line + b"\r\n\r\n")

        assert request.method == "GET"
        assert request.url == "http://localhost/"
        assert request.environ["SERVER_PROTOCOL"] == "HTTP/1.1"
        assert dict(request.headers) == {}
        assert request.get_data() == b""

    def test_missing_header_separator_and_malformed_header(self) -> None:
        request = deserialize_request(b"GET /no-separator HTTP/1.1\nInvalidHeader\nHost: localhost\n")

        assert request.method == "GET"
        assert request.path == "/no-separator"
        assert dict(request.headers) == {"Host": "localhost"}
        assert request.get_data() == b""

    @pytest.mark.parametrize(
        ("raw_data", "error"),
        [(b"", "Empty HTTP request"), (b"INVALID\r\n\r\n", "Invalid request line: INVALID")],
    )
    def test_invalid_request(self, raw_data: bytes, error: str) -> None:
        with pytest.raises(ValueError, match=f"^{error}$"):
            deserialize_request(raw_data)

    def test_file_upload_survives_roundtrip(self) -> None:
        text_content = "special chars: \U0001f600\r\n\r\nsecond paragraph".encode()
        binary_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xd8"
        original_request = Request(
            EnvironBuilder(
                method="PUT",
                path="/api/files/123",
                query_string="version=2",
                data={
                    "files": [
                        FileStorage(BytesIO(text_content), filename="doc.txt", content_type="text/plain"),
                        FileStorage(BytesIO(binary_content), filename="image.png", content_type="image/png"),
                    ],
                    "folder": "uploads/2024",
                },
            ).get_environ()
        )

        restored_request = deserialize_request(serialize_request(original_request))

        assert restored_request.method == "PUT"
        assert restored_request.full_path == "/api/files/123?version=2"
        assert [(f.filename, f.content_type, f.read()) for f in restored_request.files.getlist("files")] == [
            ("doc.txt", "text/plain", text_content),
            ("image.png", "image/png", binary_content),
        ]
        assert restored_request.form.to_dict() == {"folder": "uploads/2024"}


class TestSerializeResponse:
    def test_headers_and_binary_body(self) -> None:
        response = Response(
            b"\x00\x01\r\n\r\n\xff",
            status=201,
            headers={"Content-Type": "application/octet-stream", "X-Request-Id": "req-456"},
        )

        assert serialize_response(response) == (
            b"HTTP/1.1 201 CREATED\r\n"
            b"Content-Type: application/octet-stream\r\n"
            b"X-Request-Id: req-456\r\n"
            b"Content-Length: 7\r\n"
            b"\r\n"
            b"\x00\x01\r\n\r\n\xff"
        )

    def test_without_body(self) -> None:
        response = Response(status=204, headers={"Content-Type": "text/plain"})

        assert serialize_response(response) == b"HTTP/1.1 204 NO CONTENT\r\nContent-Type: text/plain\r\n\r\n"


class TestDeserializeResponse:
    @pytest.mark.parametrize(
        ("newline", "body"),
        [
            pytest.param(b"\r\n", b"line1\r\n\r\nline2\n\n\x00\xff", id="crlf"),
            pytest.param(b"\n", b"line1\n\nline2\r\n\x00\xff", id="lf"),
        ],
    )
    def test_full_response(self, newline: bytes, body: bytes) -> None:
        """Repeated headers keep every value and order.

        Regression test for https://github.com/langgenius/dify/issues/35722
        """
        head = [
            b"HTTP/1.1 404 Not Found",
            b"Content-Type: text/plain",
            b"Set-Cookie: session=abc; Path=/; HttpOnly",
            b"Set-Cookie: tracking=xyz; Path=/; Secure",
            b"X-Custom: first",
            b"X-Custom: second",
            b"Location: https://example.com/next",
        ]

        response = deserialize_response(newline.join([*head, b"", body]))

        assert response.status_code == 404
        assert list(response.headers) == [
            ("Content-Type", "text/plain"),
            ("Set-Cookie", "session=abc; Path=/; HttpOnly"),
            ("Set-Cookie", "tracking=xyz; Path=/; Secure"),
            ("X-Custom", "first"),
            ("X-Custom", "second"),
            ("Location", "https://example.com/next"),
        ]
        assert response.get_data() == body

    @pytest.mark.parametrize("body", [b"", b"OK"])
    @pytest.mark.parametrize("status_line", [b"HTTP/1.1 202 Accepted", b"HTTP/1.1 202"])
    def test_without_headers_does_not_gain_default_headers(self, status_line: bytes, body: bytes) -> None:
        response = deserialize_response(status_line + b"\r\n\r\n" + body)

        assert response.status_code == 202
        assert list(response.headers) == []
        assert response.get_data() == body

    def test_missing_header_separator_and_malformed_header(self) -> None:
        response = deserialize_response(b"HTTP/1.1 204 No Content\nInvalidHeader\nX-Test: yes\n")

        assert response.status_code == 204
        assert list(response.headers) == [("X-Test", "yes")]
        assert response.get_data() == b""

    @pytest.mark.parametrize(
        ("raw_data", "error"),
        [(b"", "Empty HTTP response"), (b"INVALID\r\n\r\n", "Invalid status line: INVALID")],
    )
    def test_invalid_response(self, raw_data: bytes, error: str) -> None:
        with pytest.raises(ValueError, match=f"^{error}$"):
            deserialize_response(raw_data)
