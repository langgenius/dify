"""Prevent user-controlled HTML and XML files, including SVG, from becoming executable documents."""

import os
from email.message import Message
from urllib.parse import quote

from flask import Response, has_request_context, request
from werkzeug.http import parse_range_header

ACTIVE_CONTENT_MIME_TYPES: frozenset[str] = frozenset(("text/html", "application/xml", "text/xml", "text/xsl"))
ACTIVE_CONTENT_EXTENSIONS: frozenset[str] = frozenset(
    ("html", "htm", "xhtml", "xht", "svg", "svgz", "xml", "xsl", "xslt")
)


def _normalize_mime_type(mime_type: str | None) -> str:
    if not mime_type:
        return ""
    message = Message()
    message["Content-Type"] = mime_type
    return message.get_content_type().strip().lower()


def _file_extensions(filename: str | None, extension: str | None) -> frozenset[str]:
    """Normalize filename and route extensions; absent values become empty strings."""
    return frozenset(value.lstrip(".").lower() for value in (extension or "", os.path.splitext(filename or "")[1]))


def is_active_content(mime_type: str | None, filename: str | None, extension: str | None = None) -> bool:
    """Recognize HTML/XML metadata, including any +xml MIME subtype; ignore missing metadata."""
    normalized_mime_type = _normalize_mime_type(mime_type)
    # An XML document can contain an active SVG root regardless of its MIME subtype.
    if normalized_mime_type in ACTIVE_CONTENT_MIME_TYPES or normalized_mime_type.endswith("+xml"):
        return True

    return not ACTIVE_CONTENT_EXTENSIONS.isdisjoint(_file_extensions(filename, extension))


def harden_active_content_response(
    response: Response,
    *,
    mime_type: str | None,
    filename: str | None,
    extension: str | None = None,
    inline_svg: bool = False,
) -> bool:
    """Sandbox active content identified by file metadata, without consuming the stream.

    Check both stored metadata and the actual response MIME. Missing types and
    HTML/XML default to downloads. Preview endpoints may allow SVG inline under
    a script-free sandbox; compressed SVGZ always downloads unchanged. Add
    nosniff to every response and return whether content restrictions applied.
    """
    response.headers["X-Content-Type-Options"] = "nosniff"
    response_mime_type = response.mimetype
    missing_mime_type = not (mime_type or "").strip() or not (response_mime_type or "").strip()
    if not (
        missing_mime_type
        or is_active_content(mime_type, filename, extension)
        or is_active_content(response_mime_type, None)
    ):
        return False

    file_extensions = _file_extensions(filename, extension)
    if (
        inline_svg
        and "svgz" not in file_extensions
        and (_normalize_mime_type(mime_type) == "image/svg+xml" or "svg" in file_extensions)
    ):
        response.headers["Content-Type"] = "image/svg+xml"
        response.headers["Content-Disposition"] = "inline"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
        )
    else:
        response.headers["Content-Disposition"] = (
            f"attachment; filename*=UTF-8''{quote(filename)}" if filename else "attachment"
        )
        response.headers["Content-Type"] = "application/octet-stream"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"

    return True


def slice_content_for_range(content, start: int, end: int):
    """Slice the [start, end] byte window out of file content while streaming.

    Joining the whole stream before slicing loads the entire file into
    memory on every ranged request; the full-file path is streamed, so the
    range path should be too. Iterates the source only until the window
    ends, so memory stays bounded by the chunk size instead of the file
    size. Bytes input is sliced directly.
    """
    if isinstance(content, bytes):
        return content[start : end + 1]

    def _windowed():
        pos = 0
        remaining = end - start + 1
        for chunk in content:
            if remaining <= 0:
                break
            chunk_len = len(chunk)
            if pos + chunk_len <= start:
                pos += chunk_len
                continue
            offset = max(start - pos, 0)
            take = min(chunk_len - offset, remaining)
            yield chunk[offset : offset + take]
            remaining -= take
            pos += chunk_len

    return _windowed()


def requested_byte_range(
    mime_type: str | None, size: int, range_media_types: frozenset[str]
) -> tuple[int, int] | str | None:
    """Resolve the request's Range header against the file size.

    Returns (start, end) inclusive for a satisfiable single byte range,
    "unsatisfiable" when the range cannot be served, or None when there is
    no usable Range header and the full file should be sent.
    """
    if mime_type not in range_media_types or size <= 0:
        return None
    if not has_request_context():
        return None
    range_header = request.headers.get("Range")
    if not range_header:
        return None
    # These responses carry no ETag or Last-Modified validator, so an
    # If-Range precondition can never match; RFC 9110 section 13.1.5 then
    # requires ignoring the Range and sending the complete representation.
    if request.headers.get("If-Range"):
        return None
    parsed = parse_range_header(range_header)
    if parsed is None or parsed.units != "bytes" or len(parsed.ranges) != 1:
        return None
    start, stop = parsed.ranges[0]
    if start < 0:
        # suffix form "bytes=-N": the last N bytes; longer than the file means the whole file
        if start == 0:
            return "unsatisfiable"
        start = max(size + start, 0)
        return (start, size - 1)
    if start >= size:
        return "unsatisfiable"
    end = size - 1 if stop is None else min(stop, size) - 1
    return (start, end)
