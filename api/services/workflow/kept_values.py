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
from collections.abc import Callable, Mapping, Sequence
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
    matches = (
        match_items(shown, sent, lambda one, other: _identity(key, one) == _identity(key, other))
        if len(saved) == len(shown)
        else {}
    )
    return [
        keep_hidden(saved[matches[position]], shown[matches[position]], item, key) if position in matches else item
        for position, item in enumerate(sent)
    ]


def match_items(shown: Sequence[Any], sent: Sequence[Any], is_same: Callable[[object, object], bool]) -> dict[int, int]:
    """Each sent position matched to the shown item it is, first by equal value, then by ``is_same``.

    Two candidates could hold different accounts, so such a sent item is left unmatched. Items that show the same
    are told apart by their order, which only holds while there are as many of them.
    """
    free = list(range(len(shown)))
    matches: dict[int, int] = {}
    shown_forms, sent_forms = ([canonical(item) for item in items] for items in (shown, sent))
    for position, form in enumerate(sent_forms):
        same_form = [index for index in free if shown_forms[index] == form]
        ambiguous = shown_forms.count(form) > 1 and shown_forms.count(form) != sent_forms.count(form)
        found = same_form[0] if same_form and not ambiguous else None
        if found is not None:
            matches[position] = found
            free.remove(found)
    unequal = tuple(free)
    rest = [item for position, item in enumerate(sent) if position not in matches]
    claims = {index: sum(is_same(shown[index], item) for item in rest) for index in unequal}
    for position, item in enumerate(sent):
        candidates = [index for index in unequal if is_same(shown[index], item)] if position not in matches else []
        if len(candidates) == 1 and claims[candidates[0]] == 1:
            matches[position] = candidates[0]
    return matches
