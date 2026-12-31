"""Prevent user-controlled HTML and XML files, including SVG, from becoming executable documents."""

import os
import re
from collections.abc import Iterable, Iterator
from email.message import Message
from typing import Literal
from urllib.parse import quote

from flask import Response

ACTIVE_CONTENT_MIME_TYPES: frozenset[str] = frozenset(("text/html", "application/xml", "text/xml", "text/xsl"))
ACTIVE_CONTENT_EXTENSIONS: frozenset[str] = frozenset(
    ("html", "htm", "xhtml", "xht", "svg", "svgz", "xml", "xsl", "xslt")
)
_BYTE_RANGE_PATTERN = re.compile(r"^\s*bytes\s*=\s*(?:(\d+)\s*-\s*(\d*)|-\s*(\d+))\s*$", re.IGNORECASE)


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


def resolve_byte_range(range_header: str | None, size: int) -> tuple[int, int] | Literal["unsatisfiable"] | None:
    """Resolve a single `bytes=` Range header against a known file size.

    Preconditions: size is the total file length in bytes; a non-positive size
    means the length is unknown and range handling stays disabled.
    Postconditions: returns the inclusive (start, end) byte range, the tag
    "unsatisfiable" for a well-formed range outside the file, or None when the
    header is absent, malformed, or asks for multiple ranges and must be ignored.
    """
    if not range_header or size <= 0:
        return None
    match = _BYTE_RANGE_PATTERN.match(range_header)
    if not match:
        return None

    start_text, end_text, suffix_text = match.groups()
    try:
        if suffix_text is not None:
            suffix = int(suffix_text)
            if suffix == 0:
                return "unsatisfiable"
            return max(size - suffix, 0), size - 1

        start = int(start_text)
        if start >= size:
            return "unsatisfiable"
        if end_text:
            end = int(end_text)
            if end < start:
                return None
            end = min(end, size - 1)
        else:
            end = size - 1
    except ValueError:
        return None
    return start, end


def _close_content(content: object) -> None:
    """Close a streamed content object when it exposes close(); bytes need no cleanup."""
    close = getattr(content, "close", None)
    if callable(close):
        close()


def _slice_content(content: bytes | Iterable[bytes], start: int, length: int) -> Iterator[bytes]:
    """Return bytes in [start, start + length) from bytes or a byte-chunk iterator.

    Preconditions: 0 <= start and 0 <= length. Postconditions: bytes are sliced
    directly; an iterator is consumed only as far as needed and then closed.
    """
    if isinstance(content, (bytes, bytearray, memoryview)):
        return iter((bytes(content[start : start + length]),))

    def generate() -> Iterator[bytes]:
        iterator = iter(content)
        skip = start
        remaining = length
        try:
            while remaining > 0:
                chunk = next(iterator, None)
                if chunk is None:
                    remaining = 0
                elif chunk:
                    if skip >= len(chunk):
                        skip -= len(chunk)
                    else:
                        piece = chunk[skip:][:remaining]
                        skip = 0
                        remaining -= len(piece)
                        if piece:
                            yield piece
        finally:
            _close_content(content)

    return generate()


def apply_byte_range(
    response: Response,
    *,
    content: bytes | Iterable[bytes],
    size: int,
    range_header: str | None,
) -> Response:
    """Apply a single byte Range request to an already-built full-content response.

    Preconditions: response carries the full content (or an unconsumed iterator
    for it) and a known positive size for satisfiable ranges. Postconditions:
    returns the same response, unchanged when the header is ignored; otherwise
    sets 206 with Content-Range and a sliced body, or 416 with "bytes */size",
    closes the original stream, and leaves Content-Length at 0.
    """
    resolved = resolve_byte_range(range_header, size)
    if resolved is None:
        return response
    if resolved == "unsatisfiable":
        _close_content(content)
        response.status_code = 416
        response.headers["Content-Range"] = f"bytes */{size}"
        response.headers["Content-Length"] = "0"
        response.response = ()
        return response

    start, end = resolved
    length = end - start + 1
    response.status_code = 206
    response.headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    response.headers["Content-Length"] = str(length)
    response.response = _slice_content(content, start, length)
    return response
