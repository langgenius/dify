"""The API key typed into an HTTP step, which an app folder never shows.

A key belongs to the place it is sent to: the sign-in type, the header and the address's origin. A save puts it back
only while all of these stay the same, since an edited address could send it to someone else. A host that comes from
a variable is followed one step back, to the value or the step that gives it. A key that only names a variable is no
secret and is shown.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final

from domain.workflow.agent_job import with_settings_once, without_session_generations
from domain.workflow.agent_node import AGENT_PACKAGE_REF_KEY, is_dify_agent_node_data
from graphon.enums import BuiltinNodeTypes
from graphon.variables.template_resolution import VARIABLE_PATTERN

AUTHORIZATION_KEY: Final = "authorization"
_CONFIG: Final = "config"
_KEY: Final = "api_key"
_SIGNS_IN: Final = "api-key"
# The engine's header for a sign-in that names none.
_DEFAULT_HEADER: Final = "Authorization"
# Only an address every reader splits the same way has a known origin; anything else is compared whole.
_ORIGIN: Final = re.compile(r"(https?)://([a-z0-9.-]+)(?::(\d+))?(?=[/?#]|$)", re.IGNORECASE)
# Everything before the path, with the variables in it.
_BEFORE_PATH: Final = re.compile(
    rf"(?:{VARIABLE_PATTERN.pattern}|[^/?#])*(?://(?:{VARIABLE_PATTERN.pattern}|[^/?#])*)?"
)
# The workflow section a variable is stored in, by the first part of a selector.
_VARIABLE_LISTS: Final = {"env": "environment_variables", "conversation": "conversation_variables"}
_AGENT_BINDING_KEY: Final = "agent_binding"
_INSTRUCTIONS_KEY: Final = "system_prompt"
_LABELS: Final = frozenset({"title", "desc", "selected"})
_MOVED: Final = ("moved",)
_DEFAULT_PORTS: Final = {"http": "80", "https": "443"}
_SECRET_NAME: Final = re.compile(r"authorization|api[-_]?key|token|secret|cookie|password", re.IGNORECASE)
_SCHEME_WORD: Final = re.compile(r"\s*(bearer|basic|token)?\s*", re.IGNORECASE)


@dataclass(frozen=True)
class TypedKey:
    """A key typed into a saved step: where it is sent, and its digest to know it again."""

    place: tuple[str, ...]
    digest: str = field(repr=False)


def _config(data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    authorization = data.get(AUTHORIZATION_KEY) if data.get("type") == BuiltinNodeTypes.HTTP_REQUEST else None
    config = authorization.get(_CONFIG) if isinstance(authorization, Mapping) else None
    return config if isinstance(config, Mapping) else None


def _with_key(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    authorization = data[AUTHORIZATION_KEY]
    return {**data, AUTHORIZATION_KEY: {**authorization, _CONFIG: {**authorization[_CONFIG], _KEY: key}}}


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
    return str(data[AUTHORIZATION_KEY].get("type")), str(config.get("type")), header, _origin(data.get("url"))


def typed_key(data: Mapping[str, Any]) -> TypedKey | None:
    key = _typed(data)
    if key is None:
        return None
    return TypedKey(key_place(data), hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest())


def _mappings(items: object) -> list[Mapping[str, Any]]:
    return [item for item in items if isinstance(item, Mapping)] if isinstance(items, list) else []


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _step_data(app: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    nodes = _mappings(_mapping(_mapping(app.get("workflow")).get("graph")).get("nodes"))
    return {str(node.get("id")): data for node in nodes if isinstance(data := node.get("data"), Mapping)}


def _step_settings(app: Mapping[str, Any], step_id: str) -> dict[str, Any]:
    """What a step does, the same in an export, in a folder and in the package made of that folder.

    Each of them names a step's own Agent differently, so it is known by its instructions.
    """
    # A folder shows a job's settings once on every step, also on one that is no Agent step any more.
    data = with_settings_once(without_session_generations(_step_data(app).get(step_id, {})))
    if is_dify_agent_node_data(data):
        ref = _mapping(data.get(_AGENT_BINDING_KEY)).get(AGENT_PACKAGE_REF_KEY)
        if isinstance(ref, str):
            data = {**data, _AGENT_BINDING_KEY: {_INSTRUCTIONS_KEY: _instructions(app, ref)}}
    return {key: value for key, value in data.items() if key not in _LABELS}


def _instructions(app: Mapping[str, Any], package_ref: str) -> object:
    package = _mapping(_mapping(app.get("agent_packages")).get(package_ref))
    return _mapping(_mapping(package.get("soul")).get("prompt")).get(_INSTRUCTIONS_KEY) or ""


def _source(app: Mapping[str, Any], selector: str) -> object:
    """What gives the variable its value: a stored variable's type and value, or the settings of the step."""
    owner, _, name = selector.partition(".")
    if owner in _VARIABLE_LISTS:
        name = name.partition(".")[0]
        variables = _mappings(_mapping(app.get("workflow")).get(_VARIABLE_LISTS[owner]))
        return [(item.get("value_type"), item.get("value")) for item in variables if item.get("name") == name]
    return _step_settings(app, owner)


def _host_sources(app: Mapping[str, Any], data: Mapping[str, Any]) -> str:
    before_path = _BEFORE_PATH.match(str(data.get("url") or "").strip())
    selectors = VARIABLE_PATTERN.findall(before_path.group()) if before_path is not None else []
    return json.dumps([_source(app, selector) for selector in selectors], sort_keys=True, default=repr)


def moved_steps(shown: Mapping[str, Any], sent: Mapping[str, Any]) -> frozenset[str]:
    """The steps whose host comes from a variable that ``sent`` gives another value or another source.

    Both are app documents, each as an export, a folder or a package has it. A change further back than the step that
    gives the variable is not seen. Of a step's own Agent only the instructions are compared.
    """
    before = _step_data(shown)
    return frozenset(
        step_id
        for step_id, data in _step_data(sent).items()
        if step_id in before and key_place(data) and _host_sources(shown, before[step_id]) != _host_sources(sent, data)
    )


def keys_after(
    keys: Mapping[str, TypedKey], *, shown: Mapping[str, Any], sent: Mapping[str, Any]
) -> dict[str, TypedKey]:
    """``keys``, where the key of a step in ``moved_steps`` belongs to no place any step has."""
    moved = moved_steps(shown, sent)
    return {step_id: replace(key, place=_MOVED) if step_id in moved else key for step_id, key in keys.items()}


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
    return {**data, AUTHORIZATION_KEY: without_typed_key(whole)[AUTHORIZATION_KEY]}


def needs_key(data: Mapping[str, Any]) -> bool:
    """Whether the step signs in with a key and holds none."""
    authorization = data.get(AUTHORIZATION_KEY) if data.get("type") == BuiltinNodeTypes.HTTP_REQUEST else None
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
