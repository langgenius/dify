"""The generic MCP tools over the op catalog: which ops a caller can use, found and described; and dify_skill,
which returns Dify's own skill for agents, read from skills/difyctl/.

A caller's token decides which catalog ops it can call. The filter hides, per entry,
what an agent could not use anyway (internal or deprecated ops, and ops whose MCP switch is off) and,
when the token kind is known, what the op itself would refuse that kind. The refusal
stays the op's: an unknown token or none sees every entry that passes the first rules.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from typing import Any, Final, TypedDict

import yaml

from configs import dify_config
from constants.oauth_bearer import TokenType
from controllers.mcp.mcp import STRUCTURED_OUTPUT_MIN_VERSION
from controllers.openapi._catalog import Bind, CatalogOp, RegisteredOp, op_registry
from controllers.openapi._mcp_call import (
    OpCall,
    OpResult,
    RouteMismatch,
    UnknownOp,
    UnsafeHeaderValue,
    UnsafePathValue,
    call_op,
)
from controllers.openapi._upload import is_binary_leaf, is_part_mapping
from controllers.openapi.auth.spec import Effect, Kind
from core.mcp import types as mcp_types
from services.run_job import JobStartFields

FIND_TOOL: Final = "dify_find"
SKILL_TOOL: Final = "dify_skill"
_FILE_KEY: Final = "file"
# The repository's skills/difyctl/; the API image copies it to the same place beside api/.
_SKILL_DIR: Final = Path(__file__).resolve().parents[3] / "skills" / "difyctl"
_SKILL_FILE: Final = "SKILL.md"
_FRONTMATTER_FENCE: Final = "---"
_HIDDEN_PREFIX: Final = "."
# difyctl marks an embedded file executable by its shebang; dify_skill follows the same rule.
_SHEBANG: Final = "#!"
_NO_SKILL_MESSAGE: Final = "This server does not hold the skill files."
_SKILL_SAVE_AS: Final = "<skills folder>/{name}/<path>"
_CUT_NOTE: Final = (
    "The result was cut at {limit:,} of {length:,} characters. The operation ran; calling it again with the same "
    "input will not return the rest. Narrow the request with `limit`, a filter, or a more specific operation."
)
_CHALLENGE_HEADER: Final = "WWW-Authenticate"
_PASSED_HEADERS: Final = (_CHALLENGE_HEADER, "Cache-Control")
_RETRY_AFTER_HEADER: Final = "Retry-After"
_RETRY_AFTER_MESSAGE: Final = "Retry after {seconds} seconds."
_TEXT_TYPE: Final = "text"
_HINTS_KEY: Final = "hints"
_OP_KEY: Final = "op"
_TOOL_KEY: Final = "tool"
_TOTAL_KEY: Final = "total"
_QUERY_KEY: Final = "query"
_OFFSET_KEY: Final = "offset"
_NEXT_OFFSET_KEY: Final = "next_offset"
_OPS_KEY: Final = "ops"
_INPUT_KEY: Final = "input"
_EXAMPLES_KEY: Final = "examples"
_PROPERTIES_KEY: Final = "properties"
_REQUIRED_KEY: Final = "required"
_PLACEHOLDER: Final = "<{name}>"
UPLOAD_ID_SCHEMA: Final = {
    "type": "string",
    "description": "An upload id from prepare.upload, or the id of a file result",
}
FOLDER_UPLOAD_ID_SCHEMA: Final = {
    "type": "string",
    "description": (
        'The id of a folder upload (prepare.upload with "folder": true); '
        "the server unpacks it and its paths become the keys"
    ),
}
UPLOAD_ID_EXAMPLE: Final = "<upload id>"
_MAPPING_SHAPE_KEYS: Final = ("type", "additionalProperties")
# A word is a run of letters or digits; everything else separates words.
_WORD: Final = re.compile(r"[^\W_]+")
_PLURAL_IES: Final = "ies"
_SINGULAR_Y: Final = "y"
_PLURAL_S: Final = "s"
_DOUBLE_S: Final = "ss"
# The shortest word that matches longer words it begins, so "plugin" finds "plugins" but "app" does not find "apply".
MIN_PREFIX_LETTERS: Final = 4
_ABSENT_OP_VALUES: Final = (None, "")


class CallTool(StrEnum):
    """The tool that calls an op of a given effect."""

    effect: Effect
    meaning: str

    READ = ("dify_read", Effect.READ, "it changes nothing")
    WRITE = ("dify_write", Effect.WRITE, "it creates or updates data")
    DESTRUCTIVE = (
        "dify_destructive",
        Effect.DESTRUCTIVE,
        "it removes or overwrites data, or stops a run, and cannot be undone. Confirm with the human first",
    )

    def __new__(cls, value: str, effect: Effect, meaning: str) -> CallTool:
        """Postcondition: a str member whose value is the tool name, carrying its effect and what that effect
        means for the data."""
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.effect = effect
        obj.meaning = meaning
        return obj

    @property
    def description(self) -> str:
        """Postcondition: the tool description a host may show the model: the effect, what it means, and how to
        call."""
        return _CALL_DESCRIPTION.format(effect=self.effect.value, meaning=self.meaning)

    @classmethod
    def for_effect(cls, effect: Effect) -> CallTool:
        """Postcondition: the member for ``effect``; ``ValueError`` when none."""
        for tool in cls:
            if tool.effect == effect:
                return tool
        raise ValueError(f"no call tool for effect {effect!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class McpCaller:
    """Who sent the MCP request, read once from its headers."""

    authorization: str | None  # the raw Authorization header, forwarded to the op as is
    token: str | None  # the bearer token in ``authorization`` (``extract_bearer_token``), which decides the visible ops
    trace_id: str | None
    protocol_version: str  # the negotiated MCP version, which decides whether results carry structuredContent


# Each rule sees one registered op and the caller's token kind (None if unknown).
type _HiddenWhen = Callable[[RegisteredOp, TokenType | None], bool]


def _hides_flagged_ops(registered: RegisteredOp, token_type: TokenType | None) -> bool:
    """Hides internal and deprecated ops: they are not part of the surface agents should use."""
    if registered.entry["internal"]:
        return True
    return registered.entry["deprecated"]


def _hides_ops_off_mcp(registered: RegisteredOp, token_type: TokenType | None) -> bool:
    """Hides ops whose spec turns MCP off, for every token kind and for none."""
    return not registered.spec.mcp


def _hides_refused_kinds(registered: RegisteredOp, token_type: TokenType | None) -> bool:
    """Hides ops the route would refuse for the token kind: its subject, scope or PAT policy answers 403."""
    if token_type is None:
        return False
    return not registered.spec.admits(token_type)


_RULES: Final[tuple[_HiddenWhen, ...]] = (
    _hides_flagged_ops,
    _hides_ops_off_mcp,
    _hides_refused_kinds,
)


def _file_names(entry: CatalogOp) -> set[str]:
    """Postcondition: the input names the entry binds as files."""
    return {name for name, bind in entry["bind"].items() if bind == Bind.FILE}


def callable_ops(token: str | None) -> dict[str, CatalogOp]:
    """The catalog entries the bearer's token kind can call.

    Precondition: inside a Flask request. Postcondition: the shared entries of the op registry, which the caller
    must not change. A token with an unknown prefix, or no token, gets every entry that passes the other rules.
    """
    token_type = None if token is None else TokenType.for_token(token)
    return {
        op: registered.entry
        for op, registered in op_registry().items()
        if not any(rule(registered, token_type) for rule in _RULES)
    }


def _tool_for(entry: CatalogOp) -> str:
    """Postcondition: the name of the call tool for the entry's effect."""
    return CallTool.for_effect(Effect(entry["effect"])).value


def _singular(word: str) -> str:
    """Postcondition: ``word`` without a plural ending: a final "ies" becomes "y", else a final "s" is dropped
    unless the word ends in "ss"."""
    if word.endswith(_PLURAL_IES):
        return word.removesuffix(_PLURAL_IES) + _SINGULAR_Y
    if word.endswith(_DOUBLE_S):
        return word
    return word.removesuffix(_PLURAL_S)


def _words(text: str) -> frozenset[str]:
    """Postcondition: the distinct lowercase words of ``text``, split on anything that is not a letter or digit,
    each without its plural ending; never an empty word."""
    singulars = (_singular(word) for word in _WORD.findall(text.lower()))
    return frozenset(word for word in singulars if word)


def _words_match(one: str, other: str) -> bool:
    """Postcondition: True when the words are equal, or the shorter has at least ``MIN_PREFIX_LETTERS``
    letters and the longer begins with it."""
    if one == other:
        return True
    shorter, longer = sorted((one, other), key=len)
    if len(shorter) < MIN_PREFIX_LETTERS:
        return False
    return longer.startswith(shorter)


def _score(query_words: frozenset[str], op: str, entry: CatalogOp) -> int:
    """Postcondition: how many of ``query_words`` match a word of the op id or summary."""
    op_words = _words(f"{op} {entry['summary']}")
    return sum(any(_words_match(word, op_word) for op_word in op_words) for word in query_words)


def _ranked(query_words: frozenset[str], entries: Mapping[str, CatalogOp]) -> list[str]:
    """Postcondition: the op ids with a score above 0, highest score first, then by op id; with no query
    words, every op id by id."""
    if not query_words:
        return sorted(entries)
    scores = {op: _score(query_words, op, entry) for op, entry in entries.items()}
    return sorted((op for op, score in scores.items() if score), key=lambda op: (-scores[op], op))


def find_ops(query: str, *, token: str | None, offset: int = 0) -> dict[str, Any]:
    """The ops the token can call that best match the words of ``query``, one page at a time.

    Precondition: inside a Flask request; offset is 0 or more. Postcondition: ``{"total", "ops"}``, each op
    ``{"op", "summary", "effect", "tool"}`` where "tool" is the call tool for that effect. An op's score is how
    many distinct query words match a word of its id or summary (see ``_words`` and ``_words_match``); ops scoring
    0 are left out. Ops come highest score first, then by op id; a query with no words lists every op by id. The
    page holds at most ``FIND_PAGE_SIZE`` matches from ``offset`` on; ``total`` counts every match, and
    ``next_offset`` is present only when more matches follow the page.
    """
    entries = callable_ops(token)
    matched = _ranked(_words(query), entries)
    end = offset + FIND_PAGE_SIZE
    ops = [
        {
            _OP_KEY: op,
            "summary": entries[op]["summary"],
            "effect": entries[op]["effect"],
            _TOOL_KEY: _tool_for(entries[op]),
        }
        for op in matched[offset:end]
    ]
    page: dict[str, Any] = {_TOTAL_KEY: len(matched), _OPS_KEY: ops}
    if end < len(matched):
        page[_NEXT_OFFSET_KEY] = end
    return page


def describe_op(op: str, *, token: str | None) -> dict[str, Any]:
    """One op's input schema and examples, its file fields shown as upload ids.

    Precondition: inside a Flask request. Postcondition: returns
    ``{"op", "summary", "effect", "tool", "input", "examples"}``; raises ``UnknownOp`` when the op is missing or
    hidden from this token. The input also holds the fields the op's kind adds (``_KIND_INPUTS``), and every
    example names every required input (``_with_placeholders``). The shared registry entry is not changed.
    """
    entry = callable_ops(token).get(op)
    if entry is None:
        raise UnknownOp(op)
    viewed, examples = _input_as_upload_ids(entry, _file_names(entry))
    required: list[str] = viewed[_REQUIRED_KEY]
    schema = {**viewed, _PROPERTIES_KEY: {**viewed[_PROPERTIES_KEY], **_KIND_INPUTS.get(entry["kind"], {})}}
    return {
        _OP_KEY: op,
        "summary": entry["summary"],
        "effect": entry["effect"],
        _TOOL_KEY: _tool_for(entry),
        _INPUT_KEY: schema,
        _EXAMPLES_KEY: _with_placeholders(examples, required),
    }


# The input fields an op of each kind takes besides its own: a stream op's job, which the call layer sends as headers.
_KIND_INPUTS: Final[Mapping[str, Mapping[str, Any]]] = {
    Kind.SSE.value: JobStartFields.model_json_schema()[_PROPERTIES_KEY],
}


def _input_as_upload_ids(entry: CatalogOp, files: set[str]) -> tuple[Any, list[dict[str, Any]]]:
    """Postcondition: every file part in the schema is ``UPLOAD_ID_SCHEMA`` and every string inside an example's
    file field is ``UPLOAD_ID_EXAMPLE``, the shapes a JSON body carries."""
    examples = [{**example, _INPUT_KEY: _example_input(example[_INPUT_KEY], files)} for example in entry["examples"]]
    return _with_upload_ids(entry["input"]), examples


def _with_upload_ids(node: Any) -> Any:
    """Postcondition: a copy of the schema ``node`` with every file part replaced by ``UPLOAD_ID_SCHEMA``, and
    every mapping of file parts also taking one folder upload id, as the parse layer accepts."""
    if isinstance(node, list):
        return [_with_upload_ids(item) for item in node]
    if not isinstance(node, Mapping):
        return node
    if is_binary_leaf(node):
        return dict(UPLOAD_ID_SCHEMA)
    rewritten = {key: _with_upload_ids(value) for key, value in node.items()}
    if is_part_mapping(node):
        return _or_folder_upload_id(rewritten)
    return rewritten


def _or_folder_upload_id(mapping: dict[str, Any]) -> dict[str, Any]:
    """Postcondition: ``mapping`` or one folder upload id; the field's title and description stay outside."""
    shape = {key: mapping.pop(key) for key in _MAPPING_SHAPE_KEYS}
    return {**mapping, "anyOf": [dict(FOLDER_UPLOAD_ID_SCHEMA), shape]}


def _example_input(input: Mapping[str, Any], files: set[str]) -> dict[str, Any]:
    """Postcondition: the example input with every string inside a file field replaced by ``UPLOAD_ID_EXAMPLE``,
    as the parse layer reads every string there as an id; other fields as they are."""
    return {name: _upload_id_leaves(value) if name in files else value for name, value in input.items()}


def _upload_id_leaves(value: Any) -> Any:
    if isinstance(value, str):
        return UPLOAD_ID_EXAMPLE
    if isinstance(value, list):
        return [_upload_id_leaves(item) for item in value]
    if isinstance(value, dict):
        return {key: _upload_id_leaves(item) for key, item in value.items()}
    return value


def _with_placeholders(examples: list[dict[str, Any]], required: list[str]) -> list[dict[str, Any]]:
    """Postcondition: each example with every required input it leaves out (as ``workspace_id``, which difyctl fills
    in itself) set to a ``<name>`` placeholder, ahead of the inputs it names."""
    return [
        {
            **example,
            _INPUT_KEY: {
                **{name: _PLACEHOLDER.format(name=name) for name in required if name not in example[_INPUT_KEY]},
                **example[_INPUT_KEY],
            },
        }
        for example in examples
    ]


# Operations one dify_find search answers; the agent reads on with next_offset.
FIND_PAGE_SIZE: Final = 20

MCP_INSTRUCTIONS: Final = """This server runs operations of a Dify server. Five tools: dify_find, dify_read, dify_write, dify_destructive, dify_skill.

1. First call dify_read with op "get.workspace" and input {}. It confirms the login and lists the workspaces of this login, with their ids. The list may be empty: app operations still work. To find apps, call get.console_app: it needs no workspace and lists every app this login may use.
2. Operations on a workspace, such as plugins, model providers and tool credentials, take workspace_id. Nothing fills it in for you: pass an id from the workspace list in step 1, and do not guess one.
3. Before calling an operation, look it up: dify_find with a few words lists operations; dify_find with op "<id>" returns its input schema and examples. Operation ids can change between server versions, so do not guess them.
4. Call an operation with the tool that dify_find names for it. dify_destructive operations cannot be undone: confirm with the human first.
5. To run or test an app, call the operation dify_find shows for it, then call wait.job with the returned job id until the status is final. One call waits at most 10 seconds. To stop a job, call stop.job. A status of "paused" means the run needs human input: follow the hints, or tell the human what the note says. Repeating an idempotency_key returns the same job, also when it failed (for example as not confirmed): to run again, use a new key. Chat, agent and completion apps cannot be run over MCP yet, and their run operations are not listed. Tell the human to run them with difyctl or in Dify.
6. Every result may carry "hints": ready-made next calls. Prefer them over building a call yourself.
7. Files travel beside a call, never inside it. To send a local file: call prepare.upload, run the returned upload command for your shell before upload_before, then put the returned id in the operation's file field. prepare.upload also answers in app_file_max_bytes the largest file an app takes by type (image, audio, video, other): check the file's size before sending. To send a folder: call prepare.upload with "folder": true; its command zips the folder's contents and sends the zip, and the server unpacks it. For a file variable of an app, the field is "files": {"<variable name>": "<id>"} on the run or test operation. An operation that returns a file answers {"file": {"id", "download_url", ...}}: pass that id to another operation's file field, or save the file at once with curl -fsSL -o <name> "<download_url>". The link stops working at download_before and the id at expires_at: keep the id, not the link. When an id is refused, the answer says why; usually, prepare and send again. A file variable also takes a URL in "inputs": {"transfer_method": "remote_url", "url": "https://...", "type": "document"}.
8. An operation that dify_find does not list is not available to this login.
9. A busy server answers 429 with the seconds to wait in a "Retry after" line: wait that long, then call again.
10. dify_skill returns Dify's own skill for agents. If no Dify skill is installed in this session, call it once before your first task and follow its SKILL.md."""  # noqa: E501

FIND_DESCRIPTION: Final = (
    "Search Dify operations by a few words, or pass op to get one operation's input schema and examples. "
    "A search returns the best matches first, each with its op id, summary, effect (read, write or destructive) "
    "and the tool that runs it. Call this before running an operation; operation ids can change between server "
    "versions."
)
SKILL_DESCRIPTION: Final = (
    "Dify's own skill for agents: how to work with this server. If no Dify skill is installed in this session, "
    "call this once before your first task. It returns every file of the skill. If you can write files, save them "
    "into your skills folder as `difyctl/<path>` so the skill stays installed; either way, read `SKILL.md` and "
    "follow it. It does not list workspace skills; those are operations, found with `dify_find`."
)
_CALL_DESCRIPTION: Final = (
    "Run a Dify operation whose effect is {effect}: {meaning}. op is an id from dify_find; input is that "
    "operation's input object, as dify_find shows it. Operations on a workspace take workspace_id in input: get "
    "the ids from op get.workspace. If the operation has another effect, the error names the tool to use."
)
_CALL_SCHEMA: Final = {
    "type": "object",
    "properties": {
        _OP_KEY: {"type": "string", "description": "An operation id from dify_find, such as get.workspace."},
        _INPUT_KEY: {
            "type": "object",
            "description": "The operation's input object, as dify_find with op shows it; {} when it takes none.",
        },
    },
    "required": [_OP_KEY, _INPUT_KEY],
    "additionalProperties": False,
}
_FIND_SCHEMA: Final = {
    "type": "object",
    "properties": {
        _QUERY_KEY: {
            "type": "string",
            "description": "A few words about what you want to do, such as import DSL; empty lists operations by id.",
        },
        _OP_KEY: {
            "type": "string",
            "description": "An operation id; when given, returns its input schema and examples instead of searching.",
        },
        _OFFSET_KEY: {
            "type": "integer",
            "minimum": 0,
            "description": "Where a search page starts; pass the next_offset of the previous page to read on.",
        },
    },
    "additionalProperties": False,
}
_SKILL_SCHEMA: Final = {
    "type": "object",
    "properties": {
        _FILE_KEY: {
            "type": "string",
            "description": "One file's path, such as references/mcp.md; leave it out to get every file.",
        },
    },
    "additionalProperties": False,
}


class SkillFile(TypedDict):
    path: str
    text: str
    executable: bool


class SkillBundle(TypedDict):
    name: str
    description: str
    files: list[SkillFile]


def _frontmatter(text: str) -> dict[str, str]:
    """Postcondition: the YAML mapping between the two leading ``---`` lines of ``text``."""
    _, block, _ = text.split(_FRONTMATTER_FENCE + "\n", 2)
    return yaml.safe_load(block)


def _is_hidden(relative: Path) -> bool:
    """Postcondition: True for a dotfile or a file in a dot folder, such as an editor's or Finder's leftovers."""
    return any(part.startswith(_HIDDEN_PREFIX) for part in relative.parts)


def _read_skill(skill_dir: Path) -> SkillBundle:
    """Precondition: ``skill_dir`` holds a SKILL.md with ``name`` and ``description`` in its frontmatter.
    Postcondition: every visible file under ``skill_dir`` with its path relative to it, its text and whether it is
    executable, SKILL.md first and the others sorted."""
    paths = sorted(
        relative.as_posix()
        for path in skill_dir.rglob("*")
        if path.is_file() and not _is_hidden(relative := path.relative_to(skill_dir))
    )
    files: list[SkillFile] = []
    for relative in [_SKILL_FILE, *(path for path in paths if path != _SKILL_FILE)]:
        text = (skill_dir / relative).read_text(encoding="utf-8")
        files.append(SkillFile(path=relative, text=text, executable=text.startswith(_SHEBANG)))
    meta = _frontmatter(files[0]["text"])
    return SkillBundle(name=meta["name"], description=meta["description"], files=files)


@functools.cache
def skill_bundle() -> SkillBundle | None:
    """Postcondition: the skill read from skills/difyctl/ on the first call, then kept for the process; None when
    this server has no such folder."""
    if not _SKILL_DIR.is_dir():
        return None
    return _read_skill(_SKILL_DIR)


class Unauthenticated(Exception):  # noqa: N818
    """An operation answered 401: the whole MCP request must answer 401 with these headers."""

    def __init__(self, headers: Mapping[str, str]) -> None:
        """Postcondition: keeps a copy of the challenge ``headers`` to send with the 401."""
        super().__init__("unauthenticated")
        self.headers = dict(headers)


class MoreAccessNeeded(Exception):  # noqa: N818
    """An operation answered 403 with a challenge: the whole MCP request must answer that 403, so the client signs
    in again for the access the challenge names."""

    def __init__(self, body: Any, headers: Mapping[str, str]) -> None:
        """Postcondition: keeps the operation's error ``body`` and a copy of the challenge ``headers``."""
        super().__init__("more access needed")
        self.body = body
        self.headers = dict(headers)


def _challenge_headers(result: OpResult) -> dict[str, str]:
    """Postcondition: only the challenge headers of ``result`` that are present."""
    return {name: result.headers[name] for name in _PASSED_HEADERS if name in result.headers}


def tool_list() -> list[mcp_types.Tool]:
    """Postcondition: the five tools, fixed; needs no request, database or catalog."""
    find = mcp_types.Tool(
        name=FIND_TOOL,
        description=FIND_DESCRIPTION,
        inputSchema=_FIND_SCHEMA,
        annotations=mcp_types.ToolAnnotations(readOnlyHint=True),
    )
    calls = [
        mcp_types.Tool(
            name=tool.value,
            description=tool.description,
            inputSchema=_CALL_SCHEMA,
            annotations=mcp_types.ToolAnnotations(
                readOnlyHint=tool.effect is Effect.READ,
                destructiveHint=tool.effect is Effect.DESTRUCTIVE,
            ),
        )
        for tool in CallTool
    ]
    skill = mcp_types.Tool(
        name=SKILL_TOOL,
        description=SKILL_DESCRIPTION,
        inputSchema=_SKILL_SCHEMA,
        annotations=mcp_types.ToolAnnotations(readOnlyHint=True),
    )
    return [find, *calls, skill]


def _error(message: str) -> mcp_types.CallToolResult:
    """Postcondition: a tool error result holding ``message`` as its one text block."""
    return mcp_types.CallToolResult(isError=True, content=[mcp_types.TextContent(type=_TEXT_TYPE, text=message)])


def _supports_structured_output(protocol_version: str) -> bool:
    """MCP versions are YYYY-MM-DD strings, so lexical order is chronological (as in the app-level server)."""
    return protocol_version >= STRUCTURED_OUTPUT_MIN_VERSION


def _json_text(body: Any) -> str:
    """Postcondition: ``body`` as compact JSON text with non-ASCII kept."""
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False)


def _json_result(body: Any, *, protocol_version: str, is_error: bool = False) -> mcp_types.CallToolResult:
    """Postcondition: the body as compact JSON text with non-ASCII kept, with ``isError`` as ``is_error``.

    The operation has run, so a long body never becomes an error of its own: text above ``OPENAPI_MCP_RESULT_MAX_CHARS``
    is cut to that many characters and followed by a second block saying where it was cut, that the operation ran
    and how to narrow the request; a cut result has no ``structuredContent``. Otherwise ``structuredContent`` is
    set only for a non-error object body on a protocol that has it.
    """
    text = _json_text(body)
    if len(text) > dify_config.OPENAPI_MCP_RESULT_MAX_CHARS:
        return _cut_result(text, is_error=is_error)
    result = mcp_types.CallToolResult(content=[mcp_types.TextContent(type=_TEXT_TYPE, text=text)], isError=is_error)
    if is_error:
        return result
    if not isinstance(body, dict):
        return result
    if not _supports_structured_output(protocol_version):
        return result
    result.structuredContent = body
    return result


def _cut_result(text: str, *, is_error: bool) -> mcp_types.CallToolResult:
    """Postcondition: the first ``OPENAPI_MCP_RESULT_MAX_CHARS`` characters of ``text``, then a note naming the limit
    and the full length; ``isError`` as ``is_error``."""
    limit = dify_config.OPENAPI_MCP_RESULT_MAX_CHARS
    note = _CUT_NOTE.format(limit=limit, length=len(text))
    return mcp_types.CallToolResult(
        content=[
            mcp_types.TextContent(type=_TEXT_TYPE, text=text[:limit]),
            mcp_types.TextContent(type=_TEXT_TYPE, text=note),
        ],
        isError=is_error,
    )


def _unknown_op(op: str) -> mcp_types.CallToolResult:
    """Postcondition: a tool error saying ``op`` is not an operation this login can call, pointing at ``dify_find``."""
    return _error(f"No operation `{op}`. Use {FIND_TOOL} to search.")


def _string_argument(arguments: Mapping[str, Any], name: str) -> str | None:
    """Postcondition: the argument when it is a non-empty string, else None."""
    value = arguments.get(name)
    if not isinstance(value, str):
        return None
    return value or None


def _run_find(arguments: Mapping[str, Any], caller: McpCaller) -> mcp_types.CallToolResult:
    """Precondition: inside a Flask request.

    Postcondition: ``describe_op`` when ``op`` is a non-empty string, else a search page from ``offset``.

    An ``op`` that is null or empty counts as absent (models fill every schema field), as does a null ``offset``;
    any other non-string ``op``, a non-string ``query``, or an ``offset`` that is not a whole number of 0 or more
    is a tool error.
    """
    if arguments.get(_OP_KEY) not in _ABSENT_OP_VALUES:
        op = _string_argument(arguments, _OP_KEY)
        if op is None:
            return _error("`op` must be a string.")
        try:
            return _json_result(describe_op(op, token=caller.token), protocol_version=caller.protocol_version)
        except UnknownOp:
            return _unknown_op(op)
    query = arguments.get(_QUERY_KEY, "")
    if not isinstance(query, str):
        return _error("`query` must be a string.")
    offset = _offset_argument(arguments)
    if offset is None:
        return _error("`offset` must be a whole number, 0 or more.")
    return _json_result(find_ops(query, token=caller.token, offset=offset), protocol_version=caller.protocol_version)


def _run_skill(arguments: Mapping[str, Any], caller: McpCaller) -> mcp_types.CallToolResult:
    """Postcondition: every file of the skill, SKILL.md first, or only the one ``file`` names, with where each is
    saved; a ``file`` that is not one of the skill's paths is a tool error listing them; a server without
    skills/difyctl/ answers a tool error. Reads only that folder, runs no operation, and is never cut at
    ``OPENAPI_MCP_RESULT_MAX_CHARS``: an agent needs the whole skill, and a client that cuts it still has SKILL.md
    first and ``file`` to read the rest."""
    bundle = skill_bundle()
    if bundle is None:
        return _error(_NO_SKILL_MESSAGE)
    files = bundle["files"]
    requested = arguments.get(_FILE_KEY)
    if requested not in _ABSENT_OP_VALUES:
        files = [entry for entry in files if entry["path"] == requested]
    if not files:
        paths = ", ".join(entry["path"] for entry in bundle["files"])
        return _error(f"No file `{requested}` in the skill. Its files: {paths}.")
    body = {"skill": bundle["name"], "save_as": _SKILL_SAVE_AS.format(name=bundle["name"]), "files": files}
    return mcp_types.CallToolResult(content=[mcp_types.TextContent(type=_TEXT_TYPE, text=_json_text(body))])


def _offset_argument(arguments: Mapping[str, Any]) -> int | None:
    """Postcondition: the ``offset`` argument when it is a whole number of 0 or more, 0 when it is absent or null,
    else None."""
    value = arguments.get(_OFFSET_KEY)
    if value is None:
        return 0
    if isinstance(value, bool):
        return None
    if not isinstance(value, int):
        return None
    if value < 0:
        return None
    return value


_REFUSAL_MESSAGES: Final[Mapping[type[Exception], Callable[[Exception], str]]] = {
    UnsafePathValue: lambda exc: f"Nothing ran: the input is not usable ({exc}).",
    UnsafeHeaderValue: lambda exc: f"Nothing ran: the input is not usable ({exc}).",
    RouteMismatch: lambda exc: "Nothing ran: the input does not address this operation.",
}


def _is_callable_hint(hint: Any, allowed: Mapping[str, CatalogOp]) -> bool:
    """Postcondition: True when ``hint`` is an object whose ``op`` is one of the ``allowed`` ops."""
    if not isinstance(hint, dict):
        return False
    return hint.get(_OP_KEY) in allowed


def _without_uncallable_hints(body: Any, allowed: Mapping[str, CatalogOp]) -> Any:
    """Postcondition: for an object body with a ``hints`` list, the same body with only the hints whose op is
    in ``allowed``, in order; any other body is returned as it is."""
    if not isinstance(body, dict):
        return body
    hints = body.get(_HINTS_KEY)
    if not isinstance(hints, list):
        return body
    return {**body, _HINTS_KEY: [hint for hint in hints if _is_callable_hint(hint, allowed)]}


def _retry_after_note(result: OpResult) -> mcp_types.TextContent | None:
    """Postcondition: for a 429 whose ``Retry-After`` is a non-negative whole number of seconds, the text
    block naming the wait; None otherwise (an HTTP-date or any other value adds nothing)."""
    if result.status != HTTPStatus.TOO_MANY_REQUESTS:
        return None
    value = result.headers.get(_RETRY_AFTER_HEADER)
    if value is None:
        return None
    if not value.isascii():
        return None
    if not value.isdigit():
        return None
    return mcp_types.TextContent(type=_TEXT_TYPE, text=_RETRY_AFTER_MESSAGE.format(seconds=int(value)))


def _map_result(
    result: OpResult, *, allowed: Mapping[str, CatalogOp], protocol_version: str
) -> mcp_types.CallToolResult:
    """Postcondition: the op's response as a tool result; raises ``Unauthenticated`` on 401 and ``MoreAccessNeeded``
    on a 403 that carries a challenge. A 403 without one, which no sign-in can lift, is a tool error."""
    if result.status == HTTPStatus.UNAUTHORIZED:
        raise Unauthenticated(_challenge_headers(result))
    if result.status == HTTPStatus.FORBIDDEN and _CHALLENGE_HEADER in result.headers:
        raise MoreAccessNeeded(result.body, _challenge_headers(result))
    if result.status >= HTTPStatus.BAD_REQUEST:
        if result.is_json:
            body = _without_uncallable_hints(result.body, allowed)
            error = _json_result(body, protocol_version=protocol_version, is_error=True)
            note = _retry_after_note(result)
            if note is not None:
                error.content.append(note)
            return error
        return _error(f"The operation answered {result.status} without a JSON body.")
    if not result.is_json:
        return _error("The operation returned a non-JSON response, which a tool call cannot carry.")
    body = _without_uncallable_hints(result.body, allowed)
    return _json_result(body, protocol_version=protocol_version)


def _run_call(tool: CallTool, arguments: Mapping[str, Any], caller: McpCaller) -> mcp_types.CallToolResult:
    """Precondition: inside a Flask request.

    Postcondition: the op ran, or a tool error says why it did not.
    """
    op = _string_argument(arguments, _OP_KEY)
    if op is None:
        return _error("`op` must be a non-empty string.")
    op_input = arguments.get(_INPUT_KEY)
    if not isinstance(op_input, dict):
        return _error("`input` must be a JSON object.")
    allowed = callable_ops(caller.token)
    entry = allowed.get(op)
    if entry is None:
        return _unknown_op(op)
    effect = Effect(entry["effect"])
    if effect != tool.effect:
        return _error(f"`{op}` is a {effect.value} operation. Call it with {CallTool.for_effect(effect).value}.")
    try:
        result = call_op(OpCall(op=op, input=op_input, authorization=caller.authorization, trace_id=caller.trace_id))
    except tuple(_REFUSAL_MESSAGES) as refusal:
        return _error(_REFUSAL_MESSAGES[type(refusal)](refusal))
    return _map_result(result, allowed=allowed, protocol_version=caller.protocol_version)


def run_tool(name: str, arguments: Mapping[str, Any], caller: McpCaller) -> mcp_types.CallToolResult:
    """Run one tool call.

    Precondition: inside a Flask request; ``name`` is one of the five tool names (the route
    answers any other name with INVALID_PARAMS).
    Postcondition: a result for the call, with ``isError`` set for every failure except those a
    sign-in can lift, which raise as ``_map_result`` says.
    """
    runner = _NAMED_TOOLS.get(name)
    if runner is not None:
        return runner(arguments, caller)
    return _run_call(CallTool(name), arguments, caller)


# The tools that are not a call tool, by name; a call tool runs an op of its effect.
_NAMED_TOOLS: Final[Mapping[str, Callable[[Mapping[str, Any], McpCaller], mcp_types.CallToolResult]]] = {
    FIND_TOOL: _run_find,
    SKILL_TOOL: _run_skill,
}
