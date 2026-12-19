"""Adapters between legacy moderation capabilities, app replacement rules, and model invocation."""

from __future__ import annotations

import json
import logging
import re
import string
from base64 import b64decode
from codecs import getincrementaldecoder, utf_8_decode
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Never
from urllib.parse import unquote

from core.extension.api_based_extension_requestor import APIBasedExtensionPoint, APIBasedExtensionRequestor
from core.moderation.base import Moderation, ModerationInputsResult, ModerationOutputsResult
from core.moderation.base import ModerationAction as LegacyModerationAction
from core.moderation.factory import ModerationFactory
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMStructuredOutput
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)
from machinery.context import AppRequestContext
from services.api_based_extension_application_service import APIBasedExtensionSecretCipher, APIBasedExtensionStore
from services.hosted_moderation_service import HostedModerationUnavailableError
from services.moderation_invocation_errors import (
    ModerationRejectedInvocationError,
    ModerationUnavailableInvocationError,
    PlatformModerationRejectedInvocationError,
)
from services.moderation_service import (
    ModerationPhase,
    ModerationRejectedError,
    ModerationReplacement,
    ModerationRequest,
    ModerationRule,
    ModerationVerdict,
)

if TYPE_CHECKING:
    from core.model_manager import LLMModerationPolicy

logger = logging.getLogger(__name__)


class ChainedLLMModerationPolicy:
    """Apply enabled platform moderation together with an explicitly configured tenant policy."""

    def __init__(self, policies: tuple[LLMModerationPolicy, ...]) -> None:
        """Bind a nonempty set of policies with the same tenant; reject scope mismatches before I/O."""
        if not policies or any(policy.tenant_id != policies[0].tenant_id for policy in policies):
            raise ValueError("Moderation policies must share one tenant scope.")
        self._policies = policies

    @property
    def tenant_id(self) -> str:
        """Return the common immutable tenant scope."""
        return self._policies[0].tenant_id

    def check_inputs(self, prompt_messages: Sequence[PromptMessage]) -> None:
        """Enforce every bound input policy before model or quota effects."""
        for policy in self._policies:
            policy.check_inputs(prompt_messages)

    def check_result(self, result: LLMResult) -> None:
        """Enforce every bound output policy without modifying the completed result."""
        for policy in self._policies:
            policy.check_result(result)

    def check_output(self, response: LLMResult | Generator) -> LLMResult | Generator:
        """Apply every output guard before caller delivery, propagating rejection and backend errors."""
        for policy in self._policies:
            response = policy.check_output(response)
        return response


class ExtensionModerationGateway:
    def __init__(self, *, extensions: APIBasedExtensionStore, cipher: APIBasedExtensionSecretCipher) -> None:
        """Receive scoped extension lookup and decryption ports; construction performs no I/O."""
        self._extensions = extensions
        self._cipher = cipher

    def check(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        request: ModerationRequest,
        phase: ModerationPhase,
    ) -> ModerationVerdict:
        """Validate an existing backend and map its verdict without swallowing failures.

        Credentials are resolved by the legacy adapter within the explicit tenant
        scope. API override verdicts remain flagged rather than rewriting content.
        """
        if rule.type == "api":
            return self._check_api(context, rule=rule, request=request, phase=phase)
        ModerationFactory.validate_config(rule.type, context.tenant_id, rule.config)
        backend = ModerationFactory(rule.type, context.app_id, context.tenant_id, rule.config)
        input_query = request.query if request.inputs is not None else request.text
        result = (
            backend.moderation_for_inputs(dict(request.inputs) if request.inputs is not None else {}, input_query)
            if phase == "input"
            else backend.moderation_for_outputs(request.text)
        )
        return _verdict_from_legacy_result(result)

    def _check_api(
        self,
        context: AppRequestContext,
        *,
        rule: ModerationRule,
        request: ModerationRequest,
        phase: ModerationPhase,
    ) -> ModerationVerdict:
        """Load workspace-scoped extension data before outbound I/O and validate its verdict.

        Missing extensions, decryption failures, HTTP errors, and malformed
        responses fail closed. The query port closes its session before returning.
        """
        Moderation._validate_inputs_and_outputs_config(rule.config, False)
        extension_id = rule.config.get("api_based_extension_id")
        if not isinstance(extension_id, str) or not extension_id:
            raise ValueError("api_based_extension_id is required")
        extension = self._extensions.find_extension(context.tenant_id, extension_id)
        if extension is None:
            raise ValueError("API-based Extension not found. Please check it again.")
        requestor = APIBasedExtensionRequestor(
            extension.api_endpoint, self._cipher.decrypt(context.tenant_id, extension.api_key)
        )
        app_inputs = request.inputs if request.inputs is not None else {}
        input_query = request.query if request.inputs is not None else request.text
        if phase == "input":
            payload = requestor.request(
                APIBasedExtensionPoint.APP_MODERATION_INPUT,
                {"app_id": context.app_id, "inputs": dict(app_inputs), "query": input_query},
            )
            result = ModerationInputsResult.model_validate(payload)
        else:
            payload = requestor.request(
                APIBasedExtensionPoint.APP_MODERATION_OUTPUT, {"app_id": context.app_id, "text": request.text}
            )
            result = ModerationOutputsResult.model_validate(payload)
        if not isinstance(payload.get("flagged"), bool):
            raise ValueError("Moderation API response must include a boolean flagged verdict.")
        return _verdict_from_legacy_result(result)


def _verdict_from_legacy_result(
    result: ModerationInputsResult | ModerationOutputsResult,
) -> ModerationVerdict:
    """Preserve app replacement data while adapting a legacy backend verdict to the use case."""
    action = "overridden" if result.action == LegacyModerationAction.OVERRIDDEN else "direct_output"
    inputs = result.inputs if isinstance(result, ModerationInputsResult) else {}
    query = result.query if isinstance(result, ModerationInputsResult) else ""
    text = result.text if isinstance(result, ModerationOutputsResult) else ""
    replacement = ModerationReplacement(
        action=action,
        preset_response=result.preset_response,
        inputs=inputs,
        query=query,
        text=text,
    )
    return ModerationVerdict(flagged=result.flagged, message=result.preset_response, replacement=replacement)


def _message_text(message: PromptMessage | Mapping[str, object]) -> str:
    """Extract textual content and tool arguments without changing opaque transport payloads.

    Agent gateway dictionaries are validated into a role-specific inspection
    copy; the original payload, including provider extensions, remains untouched.
    Invalid inspection inputs fail closed, and binary attachments are not serialized.
    """
    if isinstance(message, Mapping):
        message_types: dict[str, type[PromptMessage]] = {
            "user": UserPromptMessage,
            "assistant": AssistantPromptMessage,
            "system": SystemPromptMessage,
            "tool": ToolPromptMessage,
        }
        role = message.get("role")
        if not isinstance(role, str) or role not in message_types:
            raise ValueError("Moderation requires a valid prompt message role.")
        message = message_types[role].model_validate(message)
    if isinstance(message.content, str):
        parts = [message.content]
    else:
        parts = ["".join(part.data for part in message.content or () if isinstance(part, TextPromptMessageContent))]
    if isinstance(message, AssistantPromptMessage):
        parts.extend(value for tool in message.tool_calls for value in (tool.function.name, tool.function.arguments))
    return "\n".join(parts)


def _structured_text(result: LLMStructuredOutput) -> str:
    """Serialize a validated structured payload without adding result-envelope keys to moderated content."""
    payload = result.model_dump(mode="json", include={"structured_output"})["structured_output"]
    return json.dumps(payload, ensure_ascii=False)


def prompt_text(prompt_messages: Sequence[PromptMessage]) -> str:
    """Extract all textual model input content without mutating transport payloads."""
    return "\n".join(_message_text(message) for message in prompt_messages)


_URL_SCHEMES = ("http://", "https://", "ftp://")
_URL_UNQUOTE_PASSES = 3
_URL_HOST_PROSE_MIN_LABELS = 6
_URL_PATH_PROSE_MIN_WORDS = 4
_URL_PATH_PROSE_MIN_SEGMENTS = 4

_DATA_URL_BINARY_MEDIA_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/pdf",
        "audio/aac",
        "audio/flac",
        "audio/mp4",
        "audio/mpeg",
        "audio/ogg",
        "audio/wav",
        "audio/webm",
        "audio/x-wav",
        "font/collection",
        "font/otf",
        "font/sfnt",
        "font/ttf",
        "font/woff",
        "font/woff2",
        "image/avif",
        "image/bmp",
        "image/gif",
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/tiff",
        "image/vnd.microsoft.icon",
        "image/webp",
        "image/x-icon",
        "video/mp4",
        "video/mpeg",
        "video/ogg",
        "video/quicktime",
        "video/webm",
        "video/x-msvideo",
    }
)

_BASE64_DATA_CHARS = frozenset(string.ascii_letters + string.digits + "+/")
_BASE64_SIGNAL_CHARS = frozenset("+/=")
_BASE64_PRINTABLE_TEXT_RATIO = 0.8
_BASE64_INSPECT_LENGTH = 4096
_BASE64_TEXT_MIN_LENGTH = 8
_BASE64_PROSE_MIN_WORDS = 4
_BASE64_PROSE_MAX_WORD_LENGTH = 10
_BASE64_PROSE_ANY_CASE_MIN_WORDS = 8
_BASE64_PROSE_FULL_WORD_LENGTH = 4
_BASE64_PROSE_MIN_FULL_WORDS = 2


def _base64_sample_bytes(text: str) -> bytes | None:
    """Validate base64 characters and padding, then decode a leading sample.

    The whole string is checked against the base64 alphabet and length rules
    without allocating a decoded buffer. Only a sample whose length is a
    multiple of four is decoded, so large attachments stay cheap to classify.
    """
    body = text.removesuffix("==") if text.endswith("==") else text.removesuffix("=")
    if not body or len(body) % 4 == 1 or not _BASE64_DATA_CHARS.issuperset(body):
        return None
    padding = -len(body) % 4
    if len(text) != len(body) and len(text) - len(body) != padding:
        return None
    sample = body[:_BASE64_INSPECT_LENGTH]
    try:
        return b64decode(sample + "=" * (-len(sample) % 4), validate=True)
    except ValueError:
        return None


def _is_word_shaped(word: str) -> bool:
    """Return whether a word uses one written case rather than base64's mixed case."""
    return word.islower() or word.isupper() or (word[0].isupper() and word[1:].islower())


def _is_prose_window(words: Sequence[str]) -> bool:
    """Return whether a run of short alphabetic tokens reads as prose.

    A long run reads as prose in any case. A shorter run needs enough
    word-shaped tokens, including two of four or more letters. It can contain
    one mixed-case token, such as a proper name.
    """
    if len(words) >= _BASE64_PROSE_ANY_CASE_MIN_WORDS:
        return True
    if len(words) < _BASE64_PROSE_MIN_WORDS:
        return False
    word_shaped = [word for word in words if _is_word_shaped(word)]
    full_word_count = sum(1 for word in word_shaped if len(word) >= _BASE64_PROSE_FULL_WORD_LENGTH)
    return (
        len(words) - len(word_shaped) <= 1
        and len(word_shaped) >= _BASE64_PROSE_MIN_WORDS
        and full_word_count >= _BASE64_PROSE_MIN_FULL_WORDS
    )


def _is_token_separated_prose(text: str) -> bool:
    """Return whether base64 separators join a readable run of short words.

    Digit-only tokens leave both runs intact. Short mixed-case words end the
    word-shaped run. Other non-word and overlong tokens end both runs.
    """
    any_case_run: list[str] = []
    word_shaped_run: list[str] = []
    for word in "".join(" " if character in "+/=" else character for character in text).split():
        if word.isalpha() and len(word) <= _BASE64_PROSE_MAX_WORD_LENGTH:
            any_case_run.append(word)
            if _is_word_shaped(word):
                word_shaped_run.append(word)
            else:
                word_shaped_run.clear()
            if _is_prose_window(word_shaped_run):
                return True
        elif not word.isdigit():
            if _is_prose_window(any_case_run):
                return True
            any_case_run.clear()
            word_shaped_run.clear()
    return _is_prose_window(any_case_run)


def _readable_base64(data: bytes, *, complete: bool) -> str | None:
    """Return readable UTF-8, allowing a sample to end mid-character."""
    try:
        decoded, _ = utf_8_decode(data, "strict", complete)
    except UnicodeDecodeError:
        return None
    if (
        decoded
        and sum(char.isprintable() or char in "\t\n\r" for char in decoded) / len(decoded)
        >= _BASE64_PRINTABLE_TEXT_RATIO
    ):
        return decoded
    return None


def _decode_base64_text(payload: str) -> str | None:
    """Decode validated base64 text in blocks without allocating a full decoded byte buffer."""
    decoder = getincrementaldecoder("utf-8")()
    parts: list[str] = []
    printable = total = 0
    try:
        for start in range(0, len(payload), _BASE64_INSPECT_LENGTH):
            block = payload[start : start + _BASE64_INSPECT_LENGTH]
            data = b64decode(block + "=" * (-len(block) % 4), validate=True)
            text = decoder.decode(data, final=start + len(block) == len(payload))
            printable += sum(char.isprintable() or char in "\t\n\r" for char in text)
            total += len(text)
            parts.append(text)
    except UnicodeDecodeError:
        return None
    if total and printable / total >= _BASE64_PRINTABLE_TEXT_RATIO:
        return "".join(parts).strip()
    return None


def _base64_inspection(payload: str, *, binary_media: bool, explicit: bool) -> str | None:
    """Return decoded prose, an empty string for opaque binary, or None to inspect the original."""
    sample = _base64_sample_bytes(payload)
    if not sample:
        return None
    complete = len(payload.rstrip("=")) <= _BASE64_INSPECT_LENGTH
    sample_text = _readable_base64(sample, complete=complete)
    if sample_text is not None:
        text = sample_text.strip() if complete else _decode_base64_text(payload)
        if text is not None and (explicit or _is_parameter_prose(text)):
            return text
        return None
    if binary_media and not _is_token_separated_prose(payload):
        return ""
    return None


def _url_rest(text: str) -> str | None:
    """Return the visible part after a supported scheme, or None for non-URL text."""
    lower = text[:8].lower()
    for scheme in _URL_SCHEMES:
        if lower.startswith(scheme):
            rest = text[len(scheme) :]
            if rest and all(character.isprintable() and not character.isspace() for character in rest):
                return rest
            return None
    return None


def _decode_url_text(text: str, *, preserve_url: bool = False) -> str:
    """Decode percent escapes until the text stops changing, bounded because escapes nest.

    A fixed small number of passes reaches double-encoded text without letting
    nested escapes cost more than a constant multiple of the input length.
    When a parameter contains a nested URL, stop before decoding its own delimiters.
    """
    for _ in range(_URL_UNQUOTE_PASSES):
        if preserve_url and _url_rest(text) is not None:
            return text
        decoded = unquote(text)
        if decoded == text:
            return decoded
        text = decoded
    return text


def _url_words(text: str) -> set[str]:
    """Return distinct alphabetic words of at least three characters."""
    normalized = "".join(char if char.isalnum() else " " for char in text)
    return {word.lower() for word in normalized.split() if len(word) >= 3 and word.isalpha()}


_URL_AUTHORITY_END = re.compile(r"[/?#]")
_ENCODED_URL_AUTHORITY_END = re.compile(r"(%(?:25){0,2})(?:2f|3f|23)", re.IGNORECASE)
_ENCODED_QUERY = re.compile(r"%(?:25){0,2}3f", re.IGNORECASE)
_ENCODED_FRAGMENT = re.compile(r"%(?:25){0,2}23", re.IGNORECASE)
_ENCODED_SEMICOLON = re.compile(r"(%(?:25){0,2})3b", re.IGNORECASE)
_ENCODED_AMPERSAND = re.compile(r"%(?:25){0,2}26", re.IGNORECASE)
_ENCODED_EQUALS = re.compile(r"%(?:25){0,2}3d", re.IGNORECASE)
_URL_FILE_EXTENSION = re.compile(r"\.(?:avif|gif|html?|jpe?g|pdf|png|svg|webp)$", re.IGNORECASE)
_CREDENTIAL_PARAMETERS = frozenset(
    {
        "accesstoken",
        "apikey",
        "auth",
        "authorization",
        "code",
        "credential",
        "key",
        "password",
        "policy",
        "refreshtoken",
        "secret",
        "session",
        "sessionid",
        "sig",
        "signature",
        "token",
    }
)
_SIGNED_PARAMETER_PREFIXES = ("x-amz-", "x-goog-", "x-oss-")
_MIME_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.[A-Za-z0-9]{1,10}")
_MIME_CHARSET = re.compile(r"(?:utf-[0-9]+|us-ascii|iso-8859-[0-9]+)", re.IGNORECASE)


def _is_parameter_prose(text: str) -> bool:
    """Recognize a phrase or Unicode text without treating individual ASCII tokens as prose."""
    return not text.isascii() or len(_url_words(text)) >= 2


def _is_parameter_name_prose(name: str) -> bool:
    """Distinguish readable parameter names from conventional short identifiers."""
    return not name.isascii() or " " in name or len(_url_words(name)) >= 3


def _is_credential_parameter(name: str) -> bool:
    """Recognize credential and signing parameter names without inspecting their values."""
    name = name.lower()
    normalized = "".join(char for char in name if char.isalnum())
    return (
        name.startswith(_SIGNED_PARAMETER_PREFIXES)
        or normalized in _CREDENTIAL_PARAMETERS
        or normalized.endswith(("apikey", "credential", "password", "secret", "signature", "token"))
    )


def _url_parameter_text(
    parameters: str,
    separator: str = "&",
    *,
    encoded_prefix: str | None = None,
    inspect_nested: bool = True,
) -> Iterable[str]:
    """Extract readable parameter names and values without forwarding credential fields.

    A legacy tail can encode its structural separators. Match only that layer,
    preserving escapes from values that were already encoded before the tail.
    """
    encoded_separator = _ENCODED_AMPERSAND if separator == "&" else _ENCODED_SEMICOLON
    if encoded_prefix is not None:
        separator_code = "26" if separator == "&" else "3b"
        encoded_token = encoded_prefix + separator_code
        legacy_parameters = re.split(encoded_token, parameters, flags=re.IGNORECASE)
        if len(legacy_parameters) > 1:
            if separator in parameters:
                return
            parts = legacy_parameters
        else:
            parts = parameters.split(separator)
    else:
        parts = parameters.split(separator)

    for parameter in parts:
        key, equals, value = parameter.partition("=")
        if not equals:
            encoded_equals = _ENCODED_EQUALS.search(parameter)
            if encoded_equals:
                # There is no safe split for an ambiguously encoded assignment
                # inside a normal URL component.
                if encoded_prefix is not None or not encoded_separator.search(parameter):
                    key, equals, value = parameter[: encoded_equals.start()], "=", parameter[encoded_equals.end() :]
                else:
                    value = ""
            else:
                value = parameter
        if equals:
            name = _decode_url_text(key.replace("+", " "))
            if _is_credential_parameter(name):
                value = ""
            elif _is_parameter_name_prose(name):
                yield name
        text = _decode_url_text(value.replace("+", " "), preserve_url=True)
        if _url_rest(text) is not None:
            projected = _url_inspection(text, inspect_nested=False) if inspect_nested else None
            if projected:
                yield projected
        elif _is_parameter_prose(text):
            yield text


def _encoded_url_separator(prefix: str | None, suffix: str) -> re.Pattern[str] | None:
    """Match a legacy structural separator at the encoding depth of the URL boundary."""
    return re.compile(prefix + suffix, re.IGNORECASE) if prefix else None


def _split_url_tail(text: str, separator: str, encoded: re.Pattern[str] | None) -> tuple[str, str]:
    """Split a literal boundary, or an encoded one only in a legacy encoded URL tail."""
    head, found, value = text.partition(separator)
    if not found and encoded is not None and (match := encoded.search(text)):
        return text[: match.start()], text[match.end() :]
    return head, value


def _url_inspection(text: str, *, inspect_nested: bool = True) -> str | None:
    """Return readable URL components with credentials and opaque parameters omitted.

    None means the value is ordinary text. An empty string means the URL has
    no text to send. Split query parameters before decoding their values so
    escaped separators stay inside their original value.
    """
    rest = _url_rest(text)
    if rest is None:
        return None
    end = _URL_AUTHORITY_END.search(rest)
    authority = rest[: end.start()] if end else rest
    tail = rest[end.start() :] if end else ""
    # Literal user information is stripped before interpreting encoded separators.
    authority = authority.rsplit("@", 1)[-1]
    encoded_end = _ENCODED_URL_AUTHORITY_END.search(authority)
    if encoded_end:
        tail = _decode_url_text(encoded_end[0]) + authority[encoded_end.end() :] + tail
        authority = authority[: encoded_end.start()]
    host = _decode_url_text(authority).rsplit("@", 1)[-1]
    hostname, colon, port = host.rpartition(":")
    if colon and port.isdigit():
        host = hostname

    encoded_prefix = encoded_end[1] if encoded_end else None
    path_and_query, fragment = _split_url_tail(tail, "#", _encoded_url_separator(encoded_prefix, "23"))
    raw_path, query = _split_url_tail(path_and_query, "?", _encoded_url_separator(encoded_prefix, "3f"))
    path_segments: list[str] = []
    path_parameters: list[str] = []
    if encoded_prefix and (_ENCODED_QUERY.search(raw_path) or _ENCODED_FRAGMENT.search(raw_path)):
        # Avoid emitting a tail whose encoded path/query boundary is ambiguous.
        raw_path = ""
    for part in raw_path.strip("/").split("/"):
        # Partition structural separators while they are still literal; recognize
        # escaped semicolons separately without decoding parameter values twice.
        segment, separator, parameters = part.partition(";")
        parameter_prefix = None
        if not separator:
            encoded_separator = _ENCODED_SEMICOLON.search(part)
            if encoded_separator:
                segment = part[: encoded_separator.start()]
                parameters = part[encoded_separator.end() :]
                parameter_prefix = encoded_separator[1]
        path_segments.append(_decode_url_text(segment))
        path_parameters.extend(
            _url_parameter_text(parameters, ";", encoded_prefix=parameter_prefix, inspect_nested=inspect_nested)
        )
    segment_words = [_url_words(_URL_FILE_EXTENSION.sub("", part)) for part in path_segments]
    parts: list[str] = []
    decoded_host_words = _url_words(host)
    host_has_separators = any(not (char.isalnum() or char in ".-:[]") for char in host)
    if not host.isascii() or (
        len(decoded_host_words) >= 3
        and (
            host_has_separators
            or any("-" in label and len(_url_words(label)) >= 3 for label in host.split("."))
            or host.count(".") + 1 >= _URL_HOST_PROSE_MIN_LABELS
        )
    ):
        parts.append(host)
    if (
        any(not part.isascii() for part in path_segments)
        or any(len(words) >= 3 for words in segment_words)
        or sum(bool(words) for words in segment_words) >= _URL_PATH_PROSE_MIN_SEGMENTS
        and len(set().union(*segment_words)) >= _URL_PATH_PROSE_MIN_WORDS
    ):
        parts.append(" ".join(filter(None, path_segments)))
    parts.extend(path_parameters)
    parts.extend(_url_parameter_text(query, encoded_prefix=encoded_prefix, inspect_nested=inspect_nested))
    parts.extend(_url_parameter_text(fragment, encoded_prefix=encoded_prefix, inspect_nested=inspect_nested))
    return "\n".join(parts)


def _data_url_parameter_text(parameters: Iterable[str]) -> Iterable[str]:
    """Omit conventional MIME metadata and keep other parameter text for inspection."""
    for parameter in parameters:
        key, equals, value = parameter.partition("=")
        if not equals:
            yield _decode_url_text(key)
        elif not _is_credential_parameter(name := _decode_url_text(key)):
            if _is_parameter_name_prose(name):
                yield name
            text = _decode_url_text(value)
            is_charset = name.lower() == "charset" and _MIME_CHARSET.fullmatch(text) is not None
            is_filename = (
                name.lower() in {"name", "filename"}
                and _MIME_FILENAME.fullmatch(text) is not None
                and len(_url_words(text.rsplit(".", 1)[0])) < 3
            )
            if text and not (is_charset or is_filename):
                yield text


def _json_string_inspection(text: str) -> str:
    """Project a decoded JSON string to prose, or omit recognized metadata from the copy."""
    url = _url_inspection(text)
    if url is not None:
        return url
    if text[:5].lower() == "data:":
        header, separator, payload = text.partition(",")
        if separator and header.lower().endswith(";base64"):
            media_type, *parameters = header[5:-7].split(";")
            media = media_type.lower()
            binary = media in _DATA_URL_BINARY_MEDIA_TYPES
            if binary or media in {"", "text/plain", "text/html", "application/json", "image/svg+xml"}:
                decoded = _base64_inspection(payload, binary_media=binary, explicit=True)
                if decoded is not None:
                    return "\n".join(filter(None, (*_data_url_parameter_text(parameters), decoded)))
    if len(text) >= _BASE64_TEXT_MIN_LENGTH:
        opaque_binary = len(text) >= 128 and len(text) % 4 == 0 and not _BASE64_SIGNAL_CHARS.isdisjoint(text)
        decoded = _base64_inspection(text, binary_media=opaque_binary, explicit=False)
        if decoded is not None:
            return decoded
    return text


_JSON_CONTAINER_START = re.compile(
    r"""
    (?:(?<!\S)|(?<=[:：>]))
    (?:
        \{ (?=\s*["}])
        | \[ (?=\s*(?:["{\[\]0-9-]|true\b|false\b|null\b))
    )
    """,
    re.VERBOSE,
)
_JSON_FENCE_OPEN = re.compile(r"^[ \t]*```(?:json)?[ \t]*\r?\n\s*\Z", re.IGNORECASE | re.MULTILINE)
_JSON_FENCE_CLOSE = re.compile(r"[ \t]*\r?\n[ \t]*```[ \t]*(?=\r?\n|\Z)")
_JSON_PROSE_SENTENCE_END = re.compile(r'\n|[。！？][”’」』】）]{0,2}|[.!?]["”’)]{0,2}(?=\s)')
_JSON_PROSE_WHITESPACE = re.compile(r"\s")


def _reject_non_json_constant(constant: str) -> Never:
    """Reject decoder extensions such as NaN so moderation can inspect the raw input."""
    raise ValueError(f"Invalid JSON constant: {constant}")


_JSON_SCHEMA_KEY_CHARS = frozenset(string.ascii_letters + string.digits + "_.$:@-")
_JSON_SCHEMA_KEY_MAX_LENGTH = 32
_JSON_SCHEMA_KEY_MAX_SEPARATORS = 1


def _is_json_schema_key(key: str) -> bool:
    """Return whether a JSON key is a short schema identifier rather than user prose.

    At most one separator character is allowed across every separator in the key
    set, so dotted and colon-joined sentences stay prose no matter which
    separator joins them.
    """
    separators = sum(1 for character in key if not character.isalnum())
    return (
        len(key) <= _JSON_SCHEMA_KEY_MAX_LENGTH
        and _JSON_SCHEMA_KEY_CHARS.issuperset(key)
        and separators <= _JSON_SCHEMA_KEY_MAX_SEPARATORS
    )


def _is_worded_key(key: str) -> bool:
    """Return whether a separator-joined key carries two or more readable words."""
    parts = "".join(" " if not character.isalnum() else character for character in key).split()
    return sum(1 for part in parts if part.isalpha() and len(part) >= 2) >= 2


_KNOWN_SCHEMA_KEYS = frozenset({"article_revision_history", "image_url", "revision_history"})


def _json_object_values(pairs: list[tuple[str, object]]) -> list[object]:
    """Flatten an object into decoded values while retaining prose-like keys.

    Keep ambiguous worded identifiers unless their exact spelling is known
    schema metadata. Preserve each key next to its value in decoded order.
    """
    values: list[object] = []
    for key, value in pairs:
        if key not in _KNOWN_SCHEMA_KEYS and (not _is_json_schema_key(key) or _is_worded_key(key)):
            values.append(key)
        values.append(value)
    return values


_JSON_INPUT_DECODER = json.JSONDecoder(
    object_pairs_hook=_json_object_values,
    parse_constant=_reject_non_json_constant,
)


def _json_value_text(root: object) -> tuple[str, bool] | None:
    """Return readable values in decoded order and whether an attachment or URL was omitted.

    JSON arrays and object values both arrive as lists. An empty string means
    the container has no readable text, and None marks an unpaired surrogate.
    """
    parts: list[str] = []
    filtered = False
    pending = [root]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(reversed(value))
        elif isinstance(value, str):
            text = value.strip()
            if re.search(r"[\ud800-\udfff]", text):
                return None
            if text:
                inspection = _json_string_inspection(text)
                if inspection:
                    parts.append(inspection)
                else:
                    filtered = True
    return "\n".join(parts), filtered


_JSON_BRACKET_PROSE_MAX_FAILURE_DISTANCE = 64
_JSON_BRACKET_PROSE_MAX_RETRIES = 64


def _is_bracket_prose_failure(text: str, start: int, error: json.JSONDecodeError) -> bool:
    """Return whether a failed ``[`` decode is short bracketed prose rather than an array.

    Dates, ranges, and markdown links fail within a few characters and never
    enter a nested container, so the scan may resume just after the bracket.
    Any other failure would re-parse the remaining prompt for every bracket,
    so callers must fall back to the raw text instead of retrying.
    """
    return error.pos - start <= _JSON_BRACKET_PROSE_MAX_FAILURE_DISTANCE and "[" not in text[start + 1 : error.pos]


def _json_input_text(text: str) -> str | None:
    """Extract readable JSON values while preserving surrounding prompt text.

    The scan advances past each decoded container, keeping unrelated text and
    inline containers with no readable values (such as footnotes) in place.
    Bare JSON must consume the whole message and may return an empty string.
    None requests raw-text fallback for unmatched, malformed, ambiguous, or
    unencodable input. Extraction never changes the model payload.
    """
    search_from = copied_until = 0
    parts: list[str] = []
    prose_retries = 0
    first_character = len(text) - len(text.lstrip())
    bare_json = text.startswith(("{", "["), first_character)
    while container := _JSON_CONTAINER_START.search(text, search_from):
        start = container.start()
        if bare_json and start != first_character:
            return None
        try:
            root, end = _JSON_INPUT_DECODER.raw_decode(text, start)
        except RecursionError:
            return None
        except json.JSONDecodeError as error:
            prose_retries += 1
            if (
                text[start] != "["
                or prose_retries > _JSON_BRACKET_PROSE_MAX_RETRIES
                or not _is_bracket_prose_failure(text, start, error)
            ):
                return None
            # Bracketed prose such as a date, range, or markdown link is not a
            # container; resume after it instead of discarding earlier JSON.
            # This also admits leading prose before inline JSON in a
            # bare-looking prompt.
            bare_json = False
            search_from = start + 1
            continue
        except ValueError:
            return None
        extracted = _json_value_text(root)
        if extracted is None:
            return None
        prose, filtered = extracted
        if bare_json:
            if text[:start].strip(" \t\r\n"):
                return None
            if not text[end:].strip(" \t\r\n"):
                return prose
            if not re.fullmatch(r"\[[0-9]+\]", text[start:end]):
                return None
            # A leading numeric footnote remains in the surrounding text.
            bare_json = False

        search_from = end
        if prose or filtered:
            prefix = text[copied_until:start]
            if opening_fence := _JSON_FENCE_OPEN.search(prefix):
                closing_fence = _JSON_FENCE_CLOSE.match(text, end)
                if closing_fence is None:
                    return None
                prefix = prefix[: opening_fence.start()]
                end = closing_fence.end()
            elif end < len(text) and not (text[end].isspace() or text[end] in ".,;:!?。！？、，；：<"):
                return None
            parts.extend((prefix.strip(), prose))
            search_from = copied_until = end

    if not parts:
        return None
    parts.append(text[copied_until:].strip())
    combined = "\n".join(part for part in parts if part)
    return None if re.search(r"[\ud800-\udfff]", combined) else combined


def result_text(result: LLMResult) -> str:
    """Extract output message, tool arguments, and any native structured payload."""
    parts = [_message_text(result.message)]
    if isinstance(result, LLMStructuredOutput) and result.structured_output is not None:
        parts.append(_structured_text(result))
    return "\n".join(parts)


type ModerationCheck = Callable[[Iterable[str], ModerationPhase], None]


class LLMModerationGuard:
    """Enforce model moderation without changing the request or response text.

    Only recognized platform backend failures allow unchecked segments through.
    After an outage, the rest of the current stream uses cached verdicts only.
    A rejected segment is never delivered. The guard closes the provider stream
    and never retries model generation or refunds completed usage.
    """

    def __init__(
        self,
        *,
        tenant_id: str,
        check: ModerationCheck,
        check_input: bool,
        check_output: bool,
        non_stream_segment_size: int,
        stream_segment_size: int,
        platform: bool = False,
        check_cached: ModerationCheck | None = None,
    ) -> None:
        """Bind a tenant, phase enablement, and positive segment limits without I/O.

        Disabled phases do no work. On a platform backend outage, streaming
        switches to the cache-only checker if supplied; otherwise it has no
        further verdicts to enforce. Explicit policies always propagate failures.
        """
        if not tenant_id:
            raise ValueError("Moderation requires a tenant scope.")
        for segment_size in (non_stream_segment_size, stream_segment_size):
            if segment_size <= 0:
                raise ValueError("Moderation segment sizes must be positive.")
        self._tenant_id = tenant_id
        self._check = check
        self._check_cached = check_cached
        self._check_input = check_input
        self._check_output = check_output
        self._non_stream_segment_size = non_stream_segment_size
        self._stream_segment_size = stream_segment_size
        self._platform = platform

    @property
    def tenant_id(self) -> str:
        """Return the immutable tenant scope used to validate model assembly."""
        return self._tenant_id

    def check_inputs(self, prompt_messages: Sequence[PromptMessage]) -> None:
        """Enforce input verdicts before model/quota effects, unless the platform backend is unavailable.

        Platform policies preserve independent message boundaries and extract JSON text values;
        explicitly supplied policies retain the joined prompt representation.
        """
        if self._check_input:
            texts = (
                [_message_text(message) for message in prompt_messages] or [""]
                if self._platform
                else [prompt_text(prompt_messages)]
            )
            segment_text = self._platform_input_segments if self._platform else self._segments
            segments = (segment for text in texts for segment in segment_text(text, self._non_stream_segment_size))
            self._check_segments(self._check, segments, "input")

    def check_result(self, result: LLMResult) -> None:
        """Check non-streaming output, including structure, without changing the result."""
        if self._check_output:
            segments = self._segments(result_text(result), self._non_stream_segment_size)
            self._check_segments(self._check, segments, "output")

    def _check_segments(self, check: ModerationCheck, segments: Iterable[str], phase: ModerationPhase) -> bool:
        """Return False only for a recognized platform outage that allows the invocation to proceed.

        A rejection always raises. Strict-policy and unexpected failures become
        a safe unavailable error with the original cause retained.
        """
        try:
            check(segments, phase)
        except ModerationRejectedError as error:
            rejection = (
                PlatformModerationRejectedInvocationError(error.phase, str(error))
                if self._platform
                else ModerationRejectedInvocationError(error.phase, str(error))
            )
            raise rejection from error
        except Exception as error:
            if self._platform and isinstance(error, HostedModerationUnavailableError):
                logger.warning(
                    "Platform moderation unavailable; skipping unchecked segments. tenant_id=%s phase=%s reason=%s",
                    self._tenant_id,
                    phase,
                    error,
                )
                return False
            logger.exception("Moderation %s check failed", phase)
            unavailable = ModerationUnavailableInvocationError()
            raise unavailable from error
        return True

    def check_output(self, response: LLMResult | Generator) -> LLMResult | Generator:
        """Return the original result or a guarded stream; only platform unavailability is recoverable.

        Model invocation and accounting must already be complete or owned by the
        supplied stream. No model retry or accounting refund occurs on rejection.
        """
        if not self._check_output:
            return response
        if isinstance(response, Generator):
            return self._check_stream_segments(response)
        self.check_result(response)
        return response

    def _segments(self, text: str, segment_size: int) -> Generator[str]:
        """Yield independent segments within the configured positive size, including an empty input."""
        if len(text) <= segment_size:
            yield text
            return
        start = 0
        while start < len(text):
            end = min(start + segment_size, len(text))
            yield text[start:end]
            start = end

    def _platform_input_segments(self, text: str, segment_size: int) -> Generator[str]:
        """Yield inspection segments within the positive character limit.

        Prefer sentence or line boundaries for JSON prose, then whitespace, then
        the hard limit. Empty extracted prose yields no segments. Raw text retains
        the fixed-width behavior.
        """
        prose = _json_input_text(text)
        if prose is None:
            yield from self._segments(text, segment_size)
            return

        start = 0
        while len(prose) - start > segment_size:
            limit = start + segment_size
            # Include one lookahead character so a boundary at the limit is visible.
            end = max(
                (
                    match.end()
                    for match in _JSON_PROSE_SENTENCE_END.finditer(prose, start, limit + 1)
                    if match.end() <= limit
                ),
                default=start,
            )
            if end == start:
                end = max(
                    (match.start() for match in _JSON_PROSE_WHITESPACE.finditer(prose, start, limit + 1)),
                    default=limit,
                )
            yield prose[start:end].rstrip()
            start = end
            while start < len(prose) and prose[start].isspace():
                start += 1
        if start < len(prose):
            yield prose[start:]

    @staticmethod
    def _stream_fragment(chunk: LLMResultChunk) -> str:
        """Extract textual deltas while concatenating argument fragments across the stream."""
        message = chunk.delta.message
        parts = [_message_text(AssistantPromptMessage(content=message.content))]
        parts.extend(tool.function.arguments for tool in message.tool_calls)
        if isinstance(chunk, LLMStructuredOutput) and chunk.structured_output is not None:
            parts.append(_structured_text(chunk))
        return "".join(parts)

    def _check_stream_segments(self, response: Generator[LLMResultChunk]) -> Generator[LLMResultChunk]:
        """Check each buffer before release and close the stream on every exit.

        After a platform outage, keep enforcing cached flags but make no more
        upstream checks in this stream. Tool names are collected separately so
        repeated names do not interrupt argument fragments within a buffer.
        """
        check: ModerationCheck | None = self._check
        segment_size = self._stream_segment_size
        chunks: list[LLMResultChunk] = []
        fragment_parts: list[str] = []
        tool_names: list[str] = []
        fragment_length = 0
        try:
            for chunk in response:
                chunks.append(chunk)
                fragment = self._stream_fragment(chunk)
                fragment_parts.append(fragment)
                fragment_length += len(fragment)
                for tool in chunk.delta.message.tool_calls:
                    if tool.function.name:
                        tool_names.append(tool.function.name)
                        fragment_length += len(tool.function.name)
                if fragment_length >= segment_size:
                    text = "\n".join(["".join(fragment_parts), *tool_names])
                    if check is not None and not self._check_segments(check, (text,), "output"):
                        check = self._check_cached
                    yield from chunks
                    chunks = []
                    fragment_parts = []
                    tool_names = []
                    fragment_length = 0

            if chunks:
                text = "\n".join(["".join(fragment_parts), *tool_names])
                if text and check is not None:
                    self._check_segments(check, (text,), "output")
                yield from chunks
        finally:
            response.close()
