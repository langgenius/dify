"""Keep what export hid when an edited copy of an app is saved over it in place.

Export shows each saved value in a form without its private parts: accounts, secrets, contact ids, hidden tool
settings. An editor sends that form back, changed or not. Where the sent value still equals what export showed,
the saved value is kept; where the editor changed it, the sent value wins. Export alone decides what is private,
so this rule carries no list of private fields.

Invariant: a saved private value stays only with the same item (the same node, tool, provider, variable or
contact, by the fields in ``_IDENTITY``). It never moves onto an item the editor replaced, added or reordered into
an ambiguous position.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any, Final

from services.workflow.http_keys import key_place
from services.workflow.tool_credentials import ToolCredentialSource

_STEP_DATA: Final = "data"
_OWN_ACCOUNT: Final = ToolCredentialSource.WORKSPACE
# Which fields make an item the same one after an edit, by the key the item sits under.
_IDENTITY: Final[Mapping[str, tuple[str, ...]]] = {
    "nodes": ("id",),
    _STEP_DATA: ("type", "provider_type", "provider_id", "plugin_id", "tool_name"),
    "environment_variables": ("id", "value_type"),
    "model": ("plugin_id", "model_provider"),
    "dify_tools": ("provider_type", "provider_id", "plugin_id", "provider", "tool_name"),
    "cli_tools": ("id", "name"),
    "secret_refs": ("name", "key", "env_name", "variable"),
    "contacts": ("name", "email", "channel"),
    "value": ("type", "provider_name", "tool_name"),
}
_ABSENT: Final = object()


def canonical(value: object) -> str:
    """A text form in which equal values are equal and ``True`` differs from ``1``."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=repr)


def same_value(first: object, second: object) -> bool:
    return canonical(first) == canonical(second)


def _identity(key: str, item: object) -> tuple[object, ...]:
    if not isinstance(item, Mapping):
        return ()
    named = tuple(item.get(name) for name in _IDENTITY[key])
    return (*named, item.get("credential_source") or _OWN_ACCOUNT, *key_place(item)) if key == _STEP_DATA else named


def step_identity(data: object) -> tuple[object, ...]:
    """What makes a step's data the same one after an edit; a save keeps its hidden values only while this holds.

    Beside the fields it includes how a tool step signs in and where an HTTP step sends its key.
    """
    return _identity(_STEP_DATA, data)


def keep_hidden(saved: Any, shown: Any, sent: Any, key: str = "") -> Any:
    """``sent``, with the saved value wherever export hid it and the editor left what export showed.

    Preconditions: ``shown`` is what export makes of ``saved``; ``key`` is the key the values sit under, empty at
    the root. Postconditions: returns a new value and changes no argument. A field export removed comes back only
    inside an item the identity fields prove is the same one.
    """
    if saved is _ABSENT:
        return sent
    if same_value(sent, shown):
        return copy.deepcopy(saved)
    if isinstance(saved, Mapping) and isinstance(shown, Mapping) and isinstance(sent, Mapping):
        return _keep_hidden_fields(saved, shown, sent, key)
    if isinstance(saved, list) and isinstance(shown, list) and isinstance(sent, list) and key in _IDENTITY:
        return _keep_hidden_items(saved, shown, sent, key)
    return sent


def _keep_hidden_fields(
    saved: Mapping[str, Any], shown: Mapping[str, Any], sent: Mapping[str, Any], key: str
) -> Mapping[str, Any]:
    if key in _IDENTITY and _identity(key, sent) != _identity(key, shown):
        return sent
    removed = [name for name in saved if key in _IDENTITY and name not in shown and name not in sent]
    kept = {
        name: keep_hidden(saved.get(name, _ABSENT), shown.get(name, _ABSENT), sent.get(name, _ABSENT), name)
        for name in [*sent, *removed]
    }
    return {name: value for name, value in kept.items() if value is not _ABSENT}


def _keep_hidden_items(saved: list[Any], shown: list[Any], sent: list[Any], key: str) -> list[Any]:
    # Export keeps list positions, so saved and shown items line up only when the lists are the same length.
    matches = _match_items(shown, sent, key) if len(saved) == len(shown) else {}
    return [
        keep_hidden(saved[matches[position]], shown[matches[position]], item, key) if position in matches else item
        for position, item in enumerate(sent)
    ]


def _match_items(shown: Sequence[Any], sent: Sequence[Any], key: str) -> dict[int, int]:
    """Each sent position matched to the shown item it is, first by equal value, then by a unique identity.

    Two candidates of one identity could hold different accounts, so such a sent item is left unmatched.
    """
    free = list(range(len(shown)))
    matches: dict[int, int] = {}
    shown_forms = [canonical(item) for item in shown]
    for position, item in enumerate(sent):
        form = canonical(item)
        found = next((index for index in free if shown_forms[index] == form), None)
        if found is not None:
            matches[position] = found
            free.remove(found)
    for position, item in enumerate(sent):
        same = [index for index in free if _identity(key, shown[index]) == _identity(key, item)]
        rivals = [
            other
            for other in range(len(sent))
            if other not in matches and _identity(key, sent[other]) == _identity(key, item)
        ]
        if position not in matches and len(same) == len(rivals) == 1:
            matches[position] = same[0]
            free.remove(same[0])
    return matches
