"""Files on the agent's own machine, as an MCP call names them, and the command such a call is answered with.

An agent on MCP sends only text. So a file field holds an object that names a local path, and an operation that answers
a file takes ``save_as``. Dify answers such a call with a shell line, good once, that sends the files, runs the
operation and prints or saves its answer.

The catalog decides which calls these are, never an operation's name: a field it binds as a file, and the kind
``file``. An operation that changes something also needs each file's sha256, so the command can only ever send the file
the agent looked at.
"""

from __future__ import annotations

import mimetypes
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from controllers.openapi._catalog import Bind, RegisteredOp, current_catalog
from controllers.openapi._contract import FileLimits, file_limits_of
from controllers.openapi._inner_call import CallStep, InnerCall
from controllers.openapi._mcp_call import OpCall, OpResult, call_op
from controllers.openapi._shell_command import (
    CallAddress,
    SentFile,
    UnusablePathError,
    check_path,
    fingerprint_lines,
    run_lines,
)
from controllers.openapi._upload import folder_fields, is_binary_leaf, is_part_mapping
from controllers.openapi.auth.spec import Effect, Kind
from controllers.openapi.one_shot_calls import one_shot_call_url
from extensions.ext_application_services import application_services
from services.one_shot_call import CALL_LIFE, CallPart, PlannedCall

SAVE_AS_KEY: Final = "save_as"
SHA256_KEY: Final = "sha256"
_DEFAULT_MIME_TYPE: Final = "application/octet-stream"
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")
_SEPARATORS: Final = re.compile(r"[/\\]+")
_FILE_SHAPE_NOTE: Final = 'write a local file as {"file": "<path>"}'
_RUN_NOTE: Final = (
    "Nothing has run yet. Run the line for your shell in the folder your paths start from. It works once and prints "
    "the operation's answer."
)
_SAVE_NOTE: Final = (
    "Nothing has run yet. Run the line for your shell in the folder your paths start from. It works once and saves the "
    "file, never over an existing one."
)
_FINGERPRINT_NOTE: Final = (
    "Nothing has run yet. This operation changes something, so it needs each file's sha256. Run these lines; each "
    "prints a path and its sha256. Then call again with them in the field, as `write` shows. A zip made here stays "
    "until you delete it."
)


class LocalKind(StrEnum):
    """The key that names a local path, and what the path is."""

    folder: bool
    description: str
    # How an operation that changes something gets the sha256.
    first_step: str

    FILE = (
        "file",
        False,
        "One file on your machine, by path",
        "Call without sha256 first: the answer is the line that prints it",
    )
    FOLDER = (
        "folder",
        True,
        "A folder on your machine, by path. Its files take the whole field",
        "Start with this one: the answer is the line that zips it and prints what to write as folder_zip",
    )
    FOLDER_ZIP = (
        "folder_zip",
        True,
        "A zip of a folder's contents, by path. The server unpacks it",
        "Write the path and the sha256 that the line for the folder printed",
    )

    def __new__(cls, value: str, folder: bool, description: str, first_step: str) -> LocalKind:
        member = str.__new__(cls, value)
        member._value_ = value
        member.folder = folder
        member.description = description
        member.first_step = first_step
        return member

    @property
    def sent_as(self) -> LocalKind:
        """Postcondition: how the same content is named once it has a sha256."""
        return LocalKind.FOLDER_ZIP if self.folder else self


class LocalFileError(ValueError):
    """The input names a local file in a way this operation does not take. Nothing ran."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalFile:
    part: str
    place: str
    kind: LocalKind
    path: str
    sha256: str | None

    def as_part(self) -> CallPart:
        name = _SEPARATORS.split(self.path.rstrip("/\\"))[-1]
        return CallPart(
            name=self.part,
            field=self.place,
            file_name=name,
            mime_type=mimetypes.guess_type(name)[0] or _DEFAULT_MIME_TYPE,
            folder=self.kind.folder,
            sha256=self.sha256,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalCall:
    """One call that needs a command. ``input`` holds a part's name where each file goes."""

    input: dict[str, Any]
    files: tuple[LocalFile, ...]
    save_as: str | None


def local_call(registered: RegisteredOp, input: Mapping[str, Any]) -> LocalCall | None:
    """Postcondition: the call when it names a local file or the operation answers one, else None: it can run at once.
    Raises ``LocalFileError``."""
    reader = _InputReader(registered)
    sent = {name: reader.read(name, value) for name, value in input.items()}
    save_as = None
    if registered.entry["kind"] == Kind.FILE:
        save_as = _checked_path(SAVE_AS_KEY, sent.pop(SAVE_AS_KEY, None))
    if save_as is None and not reader.files:
        return None
    _check_count(reader.files, file_limits_of(registered.spec).max_files)
    return LocalCall(input=sent, files=tuple(reader.files), save_as=save_as)


class _InputReader:
    """Replaces every local file in an input by the name of the form part that will carry it."""

    def __init__(self, registered: RegisteredOp) -> None:
        body = registered.spec.catalog.body
        self._bind = registered.entry["bind"]
        self._named = folder_fields(body) if body is not None else frozenset()
        self._takes_folder = _takes_folder(registered)
        self.files: list[LocalFile] = []

    def read(self, name: str, value: Any) -> Any:
        if self._bind.get(name) != Bind.FILE:
            return value
        if name in self._named and isinstance(value, dict) and _kind_of(value) is LocalKind.FILE:
            raise LocalFileError(f'{name}: give each file its name: {{"<name>": {{"file": "<path>"}}}}.')
        return self._replaced(value, place=name, folder=self._takes_folder and name in self._named)

    def _replaced(self, value: Any, *, place: str, folder: bool) -> Any:
        if value is None:
            return None
        if isinstance(value, list):
            return [self._replaced(item, place=f"{place}[{index}]", folder=False) for index, item in enumerate(value)]
        if not isinstance(value, dict):
            raise LocalFileError(f"{place}: {_FILE_SHAPE_NOTE}.")
        kind = _kind_of(value)
        if kind is None:
            return {key: self._replaced(item, place=f"{place}.{key}", folder=False) for key, item in value.items()}
        if kind.folder and not folder:
            raise LocalFileError(f"{place}: this place takes one file, not a folder; {_FILE_SHAPE_NOTE}.")
        if kind is LocalKind.FOLDER and value.get(SHA256_KEY) is not None:
            raise LocalFileError(
                f"{place}: a folder has no {SHA256_KEY}. Call with the folder alone: the answer is the line that zips "
                "it and prints what to write."
            )
        file = LocalFile(
            part=f"p{len(self.files)}",
            place=place,
            kind=kind,
            path=_checked_path(place, value[kind]),
            sha256=_checked_sha256(place, value.get(SHA256_KEY)),
        )
        self.files.append(file)
        return file.part


def _check_count(files: list[LocalFile], most: int | None) -> None:
    if most is not None and len(files) > most:
        raise LocalFileError(f"This operation takes at most {most} files, not {len(files)}.")


def _kind_of(value: Mapping[str, Any]) -> LocalKind | None:
    """Postcondition: the kind when ``value`` names one local path. A mapping whose key happens to be such a word holds
    an object there, not text, so it is not mistaken for one."""
    keys = set(value) - {SHA256_KEY}
    for kind in LocalKind:
        if keys == {kind.value} and isinstance(value[kind], str):
            return kind
    return None


def _checked_path(place: str, path: Any) -> str:
    if not isinstance(path, str):
        raise LocalFileError(f"{place}: give a path on your machine.")
    try:
        check_path(path)
    except UnusablePathError as error:
        raise LocalFileError(f"{place}: {error}.") from error
    return path


def _checked_sha256(place: str, value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and _SHA256.fullmatch(value.lower()):
        return value.lower()
    raise LocalFileError(f"{place}: {SHA256_KEY} must be 64 hexadecimal digits.")


def _takes_folder(registered: RegisteredOp) -> bool:
    return file_limits_of(registered.spec).folder is not None


def _changes(registered: RegisteredOp) -> bool:
    return registered.entry["effect"] != Effect.READ


def without_sha256(registered: RegisteredOp, call: LocalCall) -> dict[str, Any] | None:
    """Postcondition: for a call that changes something, the lines that print each missing sha256; None when none is
    missing or needed."""
    if not _changes(registered):
        return None
    missing = [file for file in call.files if file.sha256 is None]
    if not missing:
        return None
    return {
        "get_sha256": [
            {
                "field": file.place,
                **fingerprint_lines(file.path, folder=file.kind is LocalKind.FOLDER).model_dump(),
                "write": {file.kind.sent_as.value: "<the path it prints>", SHA256_KEY: "<the sha256 it prints>"},
            }
            for file in missing
        ],
        "note": _FINGERPRINT_NOTE,
    }


def check_access(op: str, call: LocalCall, *, authorization: str | None, trace_id: str | None) -> OpResult:
    """Postcondition: what the operation's own guard answers this caller; the operation did not run."""
    return call_op(
        OpCall(
            op=op,
            input=call.input,
            authorization=authorization,
            trace_id=trace_id,
            inner=InnerCall(step=CallStep.CHECKED),
        )
    )


def command_answer(
    registered: RegisteredOp, call: LocalCall, *, authorization: str | None, trace_id: str | None
) -> dict[str, Any]:
    """Precondition: ``check_access`` let the caller through and ``without_sha256`` found nothing missing.

    Postcondition: the shell lines that run the call once within ``CALL_LIFE``, and the limits its files must fit.
    """
    _, catalog = current_catalog()
    issued = application_services().one_shot_calls.issue(
        PlannedCall(
            op=registered.spec.catalog.op,
            input=call.input,
            catalog=catalog,
            authorization=authorization,
            trace_id=trace_id,
            changes=_changes(registered),
            parts=tuple(file.as_part() for file in call.files),
        )
    )
    lines = run_lines(
        CallAddress(url=one_shot_call_url(issued.id), secret=issued.secret),
        [SentFile(part=file.part, path=file.path, zip_first=file.kind is LocalKind.FOLDER) for file in call.files],
        save_as=call.save_as,
    )
    answer: dict[str, Any] = {
        "run_this": lines.model_dump(),
        "good_for_seconds": int(CALL_LIFE.total_seconds()),
        "note": _RUN_NOTE if call.save_as is None else _SAVE_NOTE,
    }
    if call.files:
        answer["file_limits"] = _limits_answer(file_limits_of(registered.spec))
    return answer


def _limits_answer(limits: FileLimits) -> dict[str, int]:
    if limits.max_files is None:
        return {"max_bytes": limits.max_bytes}
    return {"max_bytes": limits.max_bytes, "max_files": limits.max_files}


def local_input_schema(registered: RegisteredOp) -> dict[str, Any]:
    """Postcondition: a copy of the operation's input schema in which every file part is a local file object, a field
    that takes a folder also offers one, and an operation that answers a file requires ``save_as``."""
    entry = registered.entry
    schema = _with_local_files(entry["input"], registered)
    if entry["kind"] != Kind.FILE:
        return schema
    save_as = {"type": "string", "description": "Where to save the file on your machine; it must not exist yet"}
    return {
        **schema,
        "properties": {**schema["properties"], SAVE_AS_KEY: save_as},
        "required": [*schema["required"], SAVE_AS_KEY],
    }


def _with_local_files(node: Any, registered: RegisteredOp) -> Any:
    if isinstance(node, list):
        return [_with_local_files(item, registered) for item in node]
    if not isinstance(node, Mapping):
        return node
    if is_binary_leaf(node):
        return _file_schema(LocalKind.FILE, registered)
    rewritten = {key: _with_local_files(value, registered) for key, value in node.items()}
    if not is_part_mapping(node):
        return rewritten
    if not _takes_folder(registered):
        return rewritten
    shape = {key: rewritten.pop(key) for key in ("type", "additionalProperties")}
    kinds = [LocalKind.FOLDER, LocalKind.FOLDER_ZIP] if _changes(registered) else [LocalKind.FOLDER]
    return {**rewritten, "anyOf": [*(_file_schema(kind, registered) for kind in kinds), shape]}


def _file_schema(kind: LocalKind, registered: RegisteredOp) -> dict[str, Any]:
    properties: dict[str, Any] = {kind.value: {"type": "string", "description": "The path"}}
    description = kind.description
    if _changes(registered):
        description = f"{description}. {kind.first_step}"
    if _changes(registered) and kind is not LocalKind.FOLDER:
        properties[SHA256_KEY] = {"type": "string", "description": "The sha256 of the file"}
    return {
        "type": "object",
        "description": description,
        "properties": properties,
        "required": [kind.value],
        "additionalProperties": False,
    }


def local_example(registered: RegisteredOp, input: Mapping[str, Any]) -> dict[str, Any]:
    """Postcondition: the example with every path in a file field written as a local file object."""
    bind = registered.entry["bind"]
    folder = _takes_folder(registered)
    return {
        name: _example_files(value, LocalKind.FOLDER if folder else LocalKind.FILE)
        if bind.get(name) == Bind.FILE
        else value
        for name, value in input.items()
    }


def _example_files(value: Any, kind: LocalKind) -> Any:
    if isinstance(value, str):
        return {kind.value: value}
    if isinstance(value, list):
        return [_example_files(item, LocalKind.FILE) for item in value]
    if isinstance(value, dict):
        return {key: _example_files(item, LocalKind.FILE) for key, item in value.items()}
    return value
