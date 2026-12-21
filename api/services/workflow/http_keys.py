"""The API key typed into an HTTP step, which an app folder never shows.

A key belongs to the place it is sent to: the sign-in type, the header and the address's origin. A save puts it back
only while all of these stay the same, since an edited address could send it to someone else. A key that only names
a variable is no secret and is shown.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from graphon.enums import BuiltinNodeTypes
from graphon.variables.template_resolution import VARIABLE_PATTERN
from libs.helper import generate_text_hash

_AUTHORIZATION: Final = "authorization"
_CONFIG: Final = "config"
_KEY: Final = "api_key"
_SIGNS_IN: Final = "api-key"
# The engine's header for a sign-in that names none.
_DEFAULT_HEADER: Final = "Authorization"
# Only an address every reader splits the same way has a known origin; anything else is compared whole.
_ORIGIN: Final = re.compile(r"(https?)://([a-z0-9.-]+)(?::(\d+))?(?=[/?#]|$)", re.IGNORECASE)
_DEFAULT_PORTS: Final = {"http": "80", "https": "443"}
_SECRET_NAME: Final = re.compile(r"authorization|api[-_]?key|token|secret|cookie|password", re.IGNORECASE)
_SCHEME_WORD: Final = re.compile(r"\s*(bearer|basic|token)?\s*", re.IGNORECASE)


@dataclass(frozen=True)
class TypedKey:
    """A key typed into a saved step: where it is sent, and its digest to know it again."""

    place: tuple[str, ...]
    digest: str = field(repr=False)


def _config(data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    authorization = data.get(_AUTHORIZATION) if data.get("type") == BuiltinNodeTypes.HTTP_REQUEST else None
    config = authorization.get(_CONFIG) if isinstance(authorization, Mapping) else None
    return config if isinstance(config, Mapping) else None


def _with_key(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    authorization = data[_AUTHORIZATION]
    return {**data, _AUTHORIZATION: {**authorization, _CONFIG: {**authorization[_CONFIG], _KEY: key}}}


def _literal(text: str) -> str:
    """``text`` without the variables a run fills in; anything else that looks like one is sent as it is."""
    return VARIABLE_PATTERN.sub("", text).strip()


def _is_blank(key: object) -> bool:
    return key is None or (isinstance(key, str) and not key.strip())


def _typed(data: Mapping[str, Any]) -> object | None:
    """The key as it is saved: an unfinished step may hold it as a number, and it is a secret all the same."""
    config = _config(data)
    key = config.get(_KEY) if config is not None else None
    only_variables = isinstance(key, str) and not _literal(key)
    return None if _is_blank(key) or only_variables else key


def _origin(url: object) -> str:
    match = _ORIGIN.match(str(url).strip())
    if match is None:
        return str(url)
    scheme, host, port = match.group(1).lower(), match.group(2).lower(), match.group(3)
    return f"{scheme}://{host}:{port or _DEFAULT_PORTS[scheme]}"


def key_place(data: Mapping[str, Any]) -> tuple[str, ...]:
    """Where an HTTP step sends its key; empty for a step without a sign-in to keep a key for."""
    config = _config(data)
    if config is None:
        return ()
    header = str(config.get("header") or _DEFAULT_HEADER).lower()
    return str(data[_AUTHORIZATION].get("type")), str(config.get("type")), header, _origin(data.get("url"))


def typed_key(data: Mapping[str, Any]) -> TypedKey | None:
    key = _typed(data)
    return None if key is None else TypedKey(key_place(data), generate_text_hash(json.dumps(key, sort_keys=True)))


def without_typed_key(data: Mapping[str, Any]) -> dict[str, Any]:
    """The step's data as a folder shows it: a typed key is blank."""
    return dict(data) if _typed(data) is None else _with_key(data, "")


def with_blank_key(data: Mapping[str, Any]) -> dict[str, Any]:
    """The step's data with a key left out, empty or only spaces written as "", since all of them say the same."""
    config = _config(data)
    return _with_key(data, "") if config is not None and _is_blank(config.get(_KEY)) else dict(data)


def without_saved_key(data: Mapping[str, Any], saved: TypedKey | None, *, shown: Mapping[str, Any]) -> dict[str, Any]:
    """The step's data with its key blank when it is the saved one, so writing the saved key is no edit.

    ``shown`` is the saved step as its folder shows it; a setting ``data`` leaves out is read from there.
    """
    whole = {**shown, **data}
    if saved is None or typed_key(whole) != saved:
        return dict(data)
    return {**data, _AUTHORIZATION: without_typed_key(whole)[_AUTHORIZATION]}


def needs_key(data: Mapping[str, Any]) -> bool:
    """Whether the step signs in with a key and holds none."""
    authorization = data.get(_AUTHORIZATION) if data.get("type") == BuiltinNodeTypes.HTTP_REQUEST else None
    signs_in = isinstance(authorization, Mapping) and authorization.get("type") == _SIGNS_IN
    return signs_in and _is_blank((_config(data) or {}).get(_KEY))


def secret_headers(data: Mapping[str, Any]) -> list[str]:
    """The headers of an HTTP step whose name says credential and whose value is typed in."""
    headers = data.get("headers") if data.get("type") == BuiltinNodeTypes.HTTP_REQUEST else None
    lines = (line.partition(":") for line in headers.splitlines()) if isinstance(headers, str) else ()
    return [
        name.strip()
        for name, _, value in lines
        if _SECRET_NAME.search(name) and not _SCHEME_WORD.fullmatch(_literal(value))
    ]
