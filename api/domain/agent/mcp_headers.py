"""An Agent turn can supply only the custom headers named by each MCP provider."""

import re
from collections.abc import Iterable, Mapping
from typing import Protocol

PLACEHOLDER = re.compile(r"\{\{\s*request\.headers?\.(.+?)\s*\}\}", re.IGNORECASE)
_HEADER_NAME = re.compile(r"[!#$%&'*+\-.0-9A-Z^_~|a-z\x60]+")
_RESERVED = {
    "AUTHORIZATION",
    "PROXY_AUTHORIZATION",
    "COOKIE",
    "SET_COOKIE",
    "X_API_KEY",
    "X_CSRF_TOKEN",
    "X_APP_PASSPORT",
    "X_APP_CODE",
    "X_DIFY_SSO_TOKEN",
    "HOST",
    "CONNECTION",
    "CONTENT_LENGTH",
    "TRANSFER_ENCODING",
    "UPGRADE",
    "TE",
    "TRAILER",
    "KEEP_ALIVE",
}


def _key(name: str) -> str:
    """Return the WSGI lookup key for a custom header or an empty key for rejected names."""
    key = name.upper().replace("-", "_")
    if not _HEADER_NAME.fullmatch(name) or key in _RESERVED or key.startswith("X_INNER_"):
        return ""
    return key


class HeaderSource(Protocol):
    """Read the initiating request in place, without copying unreferenced fields."""

    def items(self) -> Iterable[tuple[str, str]]: ...


def capture(templates: Mapping[str, str], headers: HeaderSource) -> dict[str, str] | None:
    """Copy referenced values only. None means static configuration, {} means no eligible value was supplied."""
    names = {
        _key(match[1])
        for value in templates.values()
        if isinstance(value, str)
        for match in PLACEHOLDER.finditer(value)
    }
    if not names:
        return None
    return {
        key: value
        for name, value in headers.items()
        if (key := _key(name)) and key in names and value and "\n" not in value and "\r" not in value
    }


def resolve(template: str, values: Mapping[str, str]) -> str:
    """Resolve one provider template once from captured values, never expanding caller input again."""
    return PLACEHOLDER.sub(lambda match: values.get(key, "") if (key := _key(match[1])) else "", template)
