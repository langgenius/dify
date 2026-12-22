"""What an Agent's settings show in an app folder, and how the rest comes back when the folder is saved.

``_AGENT`` lists every setting the folder shows. Anything it does not list is hidden: accounts, secret values,
approvals, a CLI tool's call settings, and every extra field this server does not know. A new setting is one line
beside its group.

- ``shown_settings`` is what export writes.
- ``refused_settings`` names what a sent folder sets although it is hidden.
- ``with_hidden_settings`` puts back what is hidden and fills in what was left out, from the saved Agent.
- ``unconnected_settings`` names what then has no account, secret value or approval, since nothing saved is the same.

Invariant: a hidden value stays only with the item it was saved for, by the fields in the item's ``same``. When two
items could be that one, neither gets it. An item with the same ``known_by`` is still that item after its ``same``
changed: it keeps what is shown and left out, and loses what is hidden.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final, Protocol, override

from services.agent.dsl_entities import is_sensitive_name, strip_sensitive_values
from services.workflow.kept_values import keep_hidden, match_items

type Settings = Mapping[str, Any]


class _Rule(Protocol):
    def show(self, value: Any) -> Any:
        """``value`` without what is hidden in it."""
        ...

    def refused(self, sent: Any, path: str) -> Iterator[str]:
        """Where ``sent``, found at ``path``, sets something hidden."""
        ...

    def restore(self, saved: Any, sent: Any) -> Any:
        """``sent`` with what is hidden or left out as ``saved`` has it."""
        ...

    def unconnected(self, saved: Any, sent: Any, path: str) -> Iterator[str]:
        """Which private items of ``sent``, found at ``path``, are none of the ``saved`` ones."""
        return iter(())


class _Shown(_Rule):
    """A value shown as it is."""

    @override
    def show(self, value: Any) -> Any:
        return value

    @override
    def refused(self, sent: Any, path: str) -> Iterator[str]:
        return iter(())

    @override
    def restore(self, saved: Any, sent: Any) -> Any:
        return sent


class _Parameters(_Rule):
    """Parameters a plugin names: all are shown, those named like a secret as null."""

    @override
    def show(self, value: Any) -> Any:
        return strip_sensitive_values(value)

    @override
    def refused(self, sent: Any, path: str) -> Iterator[str]:
        if isinstance(sent, Mapping):
            blank = self.show(sent)
            yield from (f"{path}.{name}" for name in sent if sent[name] != blank[name])

    @override
    def restore(self, saved: Any, sent: Any) -> Any:
        shown = self.show(saved)
        if isinstance(shown, Mapping) and isinstance(sent, Mapping):
            sent = {**shown, **_with_blanks(saved, shown, sent)}
        return keep_hidden(saved, shown, sent)

    @override
    def unconnected(self, saved: Any, sent: Any, path: str) -> Iterator[str]:
        """The parameters with a secret of an edited list: its entries have no name to give the secret back by."""
        if not isinstance(saved, Mapping) or not isinstance(sent, Mapping):
            return
        for name in saved.keys() & sent.keys():
            had_secret = self.show(saved[name]) != saved[name]
            if had_secret and sent[name] != saved[name] and _has_blank_secret(sent[name]):
                yield f"{path}.{name}"


def _has_blank_secret(value: Any) -> bool:
    if isinstance(value, list):
        return any(_has_blank_secret(item) for item in value)
    if not isinstance(value, Mapping):
        return False
    return any((is_sensitive_name(key) and item is None) or _has_blank_secret(item) for key, item in value.items())


def _with_blanks(saved: Any, shown: Any, sent: Any) -> Any:
    """``sent`` with the blank of each hidden value it left out, at any depth. Other values left out stay out."""
    if not (isinstance(saved, Mapping) and isinstance(shown, Mapping) and isinstance(sent, Mapping)):
        return sent
    blanks = {name: None for name in shown if name not in sent and shown[name] is None and saved[name] is not None}
    return {**{name: _with_blanks(saved.get(name), shown.get(name), item) for name, item in sent.items()}, **blanks}


@dataclass(frozen=True)
class _Fields(_Rule):
    """A group of settings: only ``shown`` ones are shown. ``same`` names those that make it the same after an edit,
    and ``known_by`` those that name it whatever else changed. A setting in ``made_for`` is kept only while the one it
    names there stays."""

    shown: Mapping[str, _Rule]
    same: tuple[str, ...] = ()
    known_by: tuple[str, ...] = ()
    made_for: Mapping[str, str] = field(default_factory=dict[str, str])

    def is_same(self, saved: object, sent: object) -> bool:
        """Whether every ``same`` field ``sent`` has is as saved. One left out says nothing; an empty one is null."""
        if not isinstance(saved, Mapping) or not isinstance(sent, Mapping):
            return False
        return all((saved.get(name) or None) == (sent[name] or None) for name in self.same if name in sent)

    def names_same(self, saved: object, sent: object) -> bool:
        """Whether ``sent`` is the listed item ``saved``: known by its name, or the same in the fields it gives."""
        if self.is_known(saved, sent):
            return True
        return self.is_same(saved, sent) and isinstance(sent, Mapping) and any(sent.get(name) for name in self.same)

    def is_known(self, saved: object, sent: object) -> bool:
        if not self.known_by or not isinstance(saved, Mapping) or not isinstance(sent, Mapping):
            return False
        return all(sent.get(name) and sent[name] == saved.get(name) for name in self.known_by)

    @override
    def show(self, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        return {name: self.shown[name].show(item) for name, item in value.items() if name in self.shown}

    @override
    def refused(self, sent: Any, path: str) -> Iterator[str]:
        if not isinstance(sent, Mapping):
            return
        for name, item in sent.items():
            place = f"{path}.{name}" if path else str(name)
            if name in self.shown:
                yield from self.shown[name].refused(item, place)
            elif item is not None:
                yield place

    @override
    def restore(self, saved: Any, sent: Any) -> Any:
        if not self.is_same(saved, sent):
            if not self.is_known(saved, sent):
                return sent
            saved = self.show(saved)
        changed = {name for name, owner in self.made_for.items() if owner in sent and sent[owner] != saved.get(owner)}
        saved = {name: item for name, item in saved.items() if name not in changed}
        edited = {
            name: self.shown[name].restore(saved[name], item) if name in saved and name in self.shown else item
            for name, item in sent.items()
        }
        kept = {name: item for name, item in saved.items() if name not in self.shown or name not in sent}
        return {**edited, **kept}

    @override
    def unconnected(self, saved: Any, sent: Any, path: str) -> Iterator[str]:
        if isinstance(sent, Mapping):
            before = saved if self.is_same(saved, sent) else {}
            for name in sent.keys() & self.shown.keys():
                yield from self.shown[name].unconnected(
                    before.get(name), sent[name], f"{path}.{name}" if path else name
                )


@dataclass(frozen=True)
class _Items(_Rule):
    """A list of groups. An empty list means none; a list left out is kept by the group that holds it.

    ``private`` items may hold an account, a secret value or an approval.
    """

    item: _Fields
    private: bool = False

    def _matches(self, saved: Any, sent: list[Any]) -> dict[int, int]:
        return match_items(self.show(saved), self.show(sent), self.item.names_same) if isinstance(saved, list) else {}

    @override
    def show(self, value: Any) -> Any:
        return [self.item.show(entry) for entry in value] if isinstance(value, list) else value

    @override
    def refused(self, sent: Any, path: str) -> Iterator[str]:
        if isinstance(sent, list):
            for position, entry in enumerate(sent):
                yield from self.item.refused(entry, f"{path}[{position}]")

    @override
    def restore(self, saved: Any, sent: Any) -> Any:
        if not isinstance(sent, list):
            return sent
        matches = self._matches(saved, sent)
        return [
            self.item.restore(saved[matches[position]], entry) if position in matches else entry
            for position, entry in enumerate(sent)
        ]

    @override
    def unconnected(self, saved: Any, sent: Any, path: str) -> Iterator[str]:
        if not isinstance(sent, list):
            return
        matches = self._matches(saved, sent)
        for position, entry in enumerate(sent):
            place = f"{path}[{position}]"
            before = saved[matches[position]] if position in matches else None
            if self.item.is_same(before, entry):
                yield from self.item.unconnected(before, entry, place)
            elif self.private:
                yield place


_SHOWN: Final = _Shown()
_PARAMETERS: Final = _Parameters()


def _fields(*names: str, same: tuple[str, ...] = (), known_by: tuple[str, ...] = (), **groups: _Rule) -> _Fields:
    return _Fields({**dict.fromkeys(names, _SHOWN), **groups}, same, known_by)


# The account is the provider's, so it stays when the model changes. The parameters are one model's own.
_MODEL: Final = replace(
    _fields("plugin_id", "model_provider", "model", model_settings=_PARAMETERS, same=("plugin_id", "model_provider")),
    made_for={"model_settings": "model"},
)
_HELPER_MODEL: Final = _fields("provider", "name", "mode", completion_params=_PARAMETERS, same=("provider", "name"))

_VARIABLE: Final = _fields(
    "name", "key", "env_name", "variable", "type", "value", "default", "required",
    same=("name", "key", "env_name", "variable"),
)  # fmt: skip
_SECRET: Final = _fields(
    "name", "key", "env_name", "variable", "type", "provider", same=("name", "key", "env_name", "variable")
)
_ENVIRONMENT: Final = _fields(variables=_Items(_VARIABLE), secret_refs=_Items(_SECRET, private=True))

_DIFY_TOOL: Final = _fields(
    "enabled", "provider_type", "provider_id", "plugin_id", "provider", "tool_name", "max_calls_per_run",
    "last_max_calls_per_run", "name", "description",
    runtime_parameters=_PARAMETERS,
    same=("provider_type", "provider_id", "plugin_id", "provider", "tool_name"),
)  # fmt: skip
# An approval was given to one command, so it does not stay when the command changes. A new name changes nothing.
_CLI_TOOL: Final = _fields(
    "id", "enabled", "name", "tool_name", "label", "description", "command", "install_commands", "install_command",
    "install", "setup_command", "dangerous", "dangerous_command", "requires_confirmation", "risk_level",
    "inferred_from",
    env=_ENVIRONMENT,
    same=("id", "command", "install_commands", "install_command", "install", "setup_command"),
    known_by=("id",),
)  # fmt: skip

_RETRIEVAL: Final = _fields(
    "mode", "top_k", "score_threshold", "reranking_mode", "reranking_enable",
    reranking_model=_fields("provider", "model", same=("provider", "model")),
    weights=_fields(
        "weight_type",
        vector_setting=_fields("vector_weight", "embedding_provider_name", "embedding_model_name"),
        keyword_setting=_fields("keyword_weight"),
    ),
    model=_HELPER_MODEL,
)  # fmt: skip
_CONDITIONS: Final = _fields(
    "logical_operator",
    conditions=_Items(_fields("id", "metadata_id", "name", "comparison_operator", "value", same=("id", "name"))),
)
_KNOWLEDGE_SET: Final = _fields(
    "id", "name", "description",
    datasets=_Items(_fields("id", "name", "description", same=("id",))),
    query=_fields("mode", "value"),
    retrieval=_RETRIEVAL,
    metadata_filtering=_fields("mode", model_config=_HELPER_MODEL, conditions=_CONDITIONS),
    same=("id",),
)  # fmt: skip
_KNOWLEDGE: Final = _fields(
    spaces=_Items(_fields("id", "control_space_id", "name", "description", "is_missing", same=("id",))),
    sets=_Items(_KNOWLEDGE_SET),
)

_PEOPLE: Final = _fields(
    contacts=_Items(
        _fields("name", "email", "channel", "method", "contact_method", same=("name", "email", "channel")), private=True
    ),
    tools=_Items(_fields("enabled", "name", "description", same=("name",))),
)

_TOGGLE: Final = _fields("enabled")
_MODERATED: Final = _fields("enabled", "preset_response")
_FEATURES: Final = _fields(
    "opening_statement", "suggested_questions",
    suggested_questions_after_answer=_fields("enabled", "prompt", model=_HELPER_MODEL),
    speech_to_text=_TOGGLE,
    text_to_speech=_fields("enabled", "language", "voice", "autoPlay"),
    retriever_resource=_TOGGLE,
    show_thoughts=_TOGGLE,
    sensitive_word_avoidance=_fields(
        "enabled", "type",
        config=_fields("keywords", "api_based_extension_id", inputs_config=_MODERATED, outputs_config=_MODERATED),
        same=("type",),
    ),
    file_upload=_fields(
        "enabled", "allowed_file_extensions", "allowed_file_types", "allowed_file_upload_methods", "number_limits",
        image=_TOGGLE,
    ),
)  # fmt: skip

_SKILL: Final = _fields(
    "name", "description", "file_kind", "file_id", "is_missing", "size", "hash", "mime_type", same=("name",)
)
_FILE: Final = _fields("name", "file_kind", "file_id", "is_missing", "size", "hash", "mime_type", same=("name",))

_AGENT: Final = _fields(
    "schema_version", "config_note",
    prompt=_fields("system_prompt"),
    model=_MODEL,
    tools=_fields(dify_tools=_Items(_DIFY_TOOL, private=True), cli_tools=_Items(_CLI_TOOL, private=True)),
    knowledge=_KNOWLEDGE,
    human=_PEOPLE,
    env=_ENVIRONMENT,
    config_skills=_Items(_SKILL),
    config_files=_Items(_FILE),
    sandbox=_fields(
        "provider", config=_fields("image", "working_dir", "cpu", env=_Items(_VARIABLE)), same=("provider",)
    ),
    memory=_fields("scope", "budget", artifacts=_Items(_fields("type", "name", same=("type", "name")))),
    app_features=_FEATURES,
    app_variables=_Items(_fields("name", "type", "required", "default", same=("name",))),
    misc_legacy=_FEATURES,
)  # fmt: skip


def shown_settings(settings: Settings) -> dict[str, Any]:
    """An Agent's settings as its folder shows them. Showing them again changes nothing."""
    return _AGENT.show(settings)


def refused_settings(sent: Settings) -> list[str]:
    """Each setting ``sent`` holds that a folder never shows, such as ``tools.cli_tools[0].approved``."""
    return list(_AGENT.refused(sent, ""))


def with_hidden_settings(saved: Settings, sent: Settings) -> dict[str, Any]:
    """``sent`` with every hidden or left-out setting as ``saved`` has it, wherever the item is still the same."""
    return _AGENT.restore(saved, sent)


def unconnected_settings(saved: Settings, sent: Settings) -> list[str]:
    """Each tool, secret or contact of ``sent`` that is none of the saved ones, such as ``tools.dify_tools[1]``."""
    return sorted(_AGENT.unconnected(saved, sent, ""))
