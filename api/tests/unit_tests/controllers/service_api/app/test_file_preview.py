"""Unit tests for the Service API file-preview transport boundary."""

from inspect import unwrap
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import pytest
from flask import Flask, Response

from controllers.service_api.app.error import FileAccessDeniedError, FileNotFoundError
from controllers.service_api.app.file_preview import FilePreviewApi, FilePreviewQuery
from models.model import App, EndUser
from services.message_file_preview_service import (
    MessageFilePreview,
    MessageFilePreviewAccessDeniedError,
    MessageFilePreviewNotFoundError,
    MessageFilePreviewRecord,
)


def _preview(
    *,
    mime_type: str | None = "image/jpeg",
    name: str = "test_file.jpg",
    extension: str = "jpg",
    size: int = 1024,
    content: bytes | None = None,
) -> MessageFilePreview:
    return MessageFilePreview(
        content=iter([b"file content"]) if content is None else iter([content]),
        file=MessageFilePreviewRecord(
            key="storage/key/test_file.jpg",
            name=name,
            size=size,
            extension=extension,
            mime_type=mime_type,
        ),
    )


def _app() -> App:
    return App(id=str(uuid4()), tenant_id=str(uuid4()))


def _get(
    *,
    api: FilePreviewApi,
    args: FilePreviewQuery,
    app_model: App,
    file_id: UUID,
) -> Response:
    return unwrap(api.get)(
        api,
        args=args,
        app_model=app_model,
        end_user=EndUser(id=str(uuid4()), app_id=app_model.id, tenant_id=app_model.tenant_id),
        file_id=file_id,
    )


class TestFilePreviewApi:
    @pytest.mark.parametrize("as_attachment", [False, True])
    @pytest.mark.parametrize(
        ("mime_type", "name", "extension", "svg_preview"),
        [
            ("image/svg+xml", "image.txt", "txt", True),
            ("image/png", "image.SVG", "png", True),
            ("image/png", "image.png", ".SVG", True),
            ("text/xml", "image.svg", "bin", True),
            ("application/xml", "image.bin", ".SVG", True),
            ("application/xml", "image.xml", "xml", False),
            ("text/xml", "image.xml", "xml", False),
            (None, "a", "bin", False),
            ("", "a", "bin", False),
            ("image/svg+xml", "image.SVGZ", "svg", False),
            ("image/svg+xml", "image.svg", "SVGZ", False),
        ],
    )
    def test_active_content_preview_respects_download_mode(
        self, mime_type: str | None, name: str, extension: str, svg_preview: bool, as_attachment: bool
    ) -> None:
        preview = _preview(mime_type=mime_type, name=name, extension=extension)

        response = FilePreviewApi()._build_file_response(preview=preview, as_attachment=as_attachment)

        if svg_preview and not as_attachment:
            assert response.headers["Content-Disposition"] == "inline"
            assert response.headers["Content-Type"] == "image/svg+xml"
            assert response.headers["Content-Security-Policy"] == (
                "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
            )
        else:
            assert response.headers["Content-Disposition"].startswith("attachment")
            assert response.headers["Content-Type"] == "application/octet-stream"
            assert response.headers["Content-Security-Policy"] == "default-src 'none'; sandbox"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.response is preview.content

    @patch("controllers.service_api.app.file_preview.application_services")
    def test_get_uses_authenticated_app_scope(self, mock_application_services: Mock) -> None:
        app_model = _app()
        file_id = uuid4()
        preview = _preview()
        service = mock_application_services.return_value.message_file_previews
        service.get_preview.return_value = preview

        response = _get(
            api=FilePreviewApi(),
            args=FilePreviewQuery(),
            app_model=app_model,
            file_id=file_id,
        )

        service.get_preview.assert_called_once_with(
            file_id=str(file_id),
            app_id=app_model.id,
            tenant_id=app_model.tenant_id,
        )
        assert response.response is preview.content
        assert response.mimetype == "image/jpeg"

    @pytest.mark.parametrize(
        ("service_error", "http_error"),
        [
            (MessageFilePreviewNotFoundError(), FileNotFoundError),
            (MessageFilePreviewAccessDeniedError(), FileAccessDeniedError),
        ],
    )
    @patch("controllers.service_api.app.file_preview.application_services")
    def test_get_maps_expected_errors(
        self,
        mock_application_services: Mock,
        service_error: Exception,
        http_error: type[Exception],
    ) -> None:
        mock_application_services.return_value.message_file_previews.get_preview.side_effect = service_error

        with pytest.raises(http_error):
            _get(
                api=FilePreviewApi(),
                args=FilePreviewQuery(),
                app_model=_app(),
                file_id=uuid4(),
            )

    @pytest.mark.parametrize(
        ("preview", "as_attachment"),
        [
            (_preview(), False),
            (_preview(name="报告 1.jpg"), True),
            (_preview(mime_type="text/html", name="unsafe.html", extension="html"), False),
            (_preview(mime_type="video/mp4", name="video.mp4", extension="mp4"), False),
            (_preview(size=0), False),
        ],
    )
    def test_build_file_response(self, preview: MessageFilePreview, as_attachment: bool) -> None:
        response = FilePreviewApi()._build_file_response(
            preview=preview,
            as_attachment=as_attachment,
        )

        assert response.direct_passthrough is True
        assert response.headers["Cache-Control"] == "public, max-age=3600"
        assert ("Content-Length" in response.headers) is (preview.file.size > 0)
        if as_attachment:
            assert response.headers["Content-Disposition"] == (
                "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A%201.jpg"
            )
            assert response.headers["Content-Type"] == "application/octet-stream"
        elif preview.file.mime_type == "text/html":
            assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''unsafe.html"
            assert response.headers["Content-Type"] == "application/octet-stream"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
        else:
            assert response.mimetype == preview.file.mime_type
        if preview.file.mime_type == "video/mp4":
            assert response.headers["Accept-Ranges"] == "bytes"


def _response_body(response: Response) -> bytes:
    body = response.response
    if isinstance(body, bytes):
        return body
    return b"".join(chunk.encode() if isinstance(chunk, str) else chunk for chunk in body)


class TestFilePreviewRangeRequests:
    @staticmethod
    def _response(
        app: Flask,
        *,
        content: bytes = b"0123456789",
        mime_type: str = "video/mp4",
        range_header: str | None = None,
        as_attachment: bool = False,
    ) -> Response:
        preview = _preview(
            mime_type=mime_type,
            name="clip.mp4",
            extension="mp4",
            size=len(content),
            content=content,
        )
        headers = {"Range": range_header} if range_header is not None else None
        with app.test_request_context("/preview", headers=headers):
            return FilePreviewApi()._build_file_response(preview=preview, as_attachment=as_attachment)

    @pytest.mark.parametrize(
        ("range_header", "expected_start", "expected_end"),
        [
            ("bytes=0-0", 0, 0),
            ("bytes=2-5", 2, 5),
            ("bytes=5-", 5, 9),
            ("bytes=-3", 7, 9),
            ("bytes=8-100", 8, 9),
            ("bytes=-100", 0, 9),
        ],
    )
    def test_range_request_returns_206_with_only_requested_bytes(
        self, app: Flask, range_header: str, expected_start: int, expected_end: int
    ) -> None:
        content = b"0123456789"
        response = self._response(app, content=content, range_header=range_header)

        assert response.status_code == 206
        assert response.headers["Accept-Ranges"] == "bytes"
        assert response.headers["Content-Range"] == f"bytes {expected_start}-{expected_end}/{len(content)}"
        assert response.headers["Content-Length"] == str(expected_end - expected_start + 1)
        assert _response_body(response) == content[expected_start : expected_end + 1]

    @pytest.mark.parametrize("range_header", ["bytes=10-", "bytes=10-20", "bytes=-0"])
    def test_unsatisfiable_range_returns_416(self, app: Flask, range_header: str) -> None:
        response = self._response(app, range_header=range_header)

        assert response.status_code == 416
        assert response.headers["Accept-Ranges"] == "bytes"
        assert response.headers["Content-Range"] == "bytes */10"
        assert response.headers["Content-Length"] == "0"
        assert _response_body(response) == b""

    @pytest.mark.parametrize(
        "range_header",
        [
            "items=0-3",
            "bytes=0-1,4-5",
            "bytes=5-2",
            "bytes=abc-def",
            pytest.param("bytes=" + "9" * 5000 + "-", id="huge-number"),
        ],
    )
    def test_invalid_range_header_is_ignored(self, app: Flask, range_header: str) -> None:
        content = b"0123456789"
        response = self._response(app, content=content, range_header=range_header)

        assert response.status_code == 200
        assert "Content-Range" not in response.headers
        assert response.headers["Content-Length"] == str(len(content))
        assert _response_body(response) == content

    def test_non_media_preview_ignores_range(self, app: Flask) -> None:
        content = b"0123456789"
        response = self._response(
            app,
            content=content,
            mime_type="image/png",
            range_header="bytes=2-5",
        )

        assert response.status_code == 200
        assert "Accept-Ranges" not in response.headers
        assert "Content-Range" not in response.headers
        assert _response_body(response) == content

    def test_partial_attachment_keeps_download_headers(self, app: Flask) -> None:
        content = b"0123456789"
        response = self._response(app, content=content, range_header="bytes=2-5", as_attachment=True)

        assert response.status_code == 206
        assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''clip.mp4"
        assert response.headers["Content-Type"] == "application/octet-stream"
        assert _response_body(response) == content[2:6]
