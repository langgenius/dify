"""Local conservative pre-invocation estimates for hosted LLM inputs."""

import hashlib
import json
import os
import re
import tempfile
from base64 import b64decode
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from string import punctuation
from typing import NamedTuple

import tiktoken
from pydantic import JsonValue
from tiktoken.registry import ENCODINGS
from tiktoken_ext.openai_public import r50k_pat_str

from graphon.model_runtime.entities.message_entities import (
    PromptMessage,
    PromptMessageTool,
    TextPromptMessageContent,
)

# M1's context size provides a worst-case allowance for opaque media: a URL's
# length is not an estimate for the image/document/audio tokens behind it.
DEFAULT_METERED_CONTEXT_SIZE = 128000
_MESSAGE_OVERHEAD = 16
_TOOL_OVERHEAD = 32
_INVOCATION_OVERHEAD = 16

# tiktoken 0.12's cache keys (SHA-1 of the source URL), content hashes and
# ordinary-text patterns from tiktoken_ext.openai_public. Its constructors can
# download on a cache miss or corruption, even after a successful file check.
_VOCABS = {
    "o200k_base": (
        "fb374d419588a4632f3f557e76b4b70aebbca790",
        "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
        "|".join(
            (
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"\p{N}{1,3}",
                r" ?[^\s\p{L}\p{N}]+[\r\n/]*",
                r"\s*[\r\n]+",
                r"\s+(?!\S)",
                r"\s+",
            )
        ),
    ),
    "cl100k_base": (
        "9b5ad71b2ce5302211f9c61530b329a4922fc6a4",
        "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
        "|".join(
            (
                r"'(?i:[sdmt]|ll|ve|re)",
                r"[^\r\n\p{L}\p{N}]?+\p{L}++",
                r"\p{N}{1,3}+",
                r" ?[^\s\p{L}\p{N}]++[\r\n]*+",
                r"\s++$|\s*[\r\n]|\s+(?!\S)|\s",
            )
        ),
    ),
    "gpt2": (
        "6c7ea1a7e38e3a7f062df639a5b80947f075ffe6",
        "196139668be63f3b5d6574427317ae82f612a97c5d1cdaf36ed2256dbf636783",
        r50k_pat_str,
    ),
}
_PROXY_FAMILIES = ("claude-", "gemini-", "qwen", "grok-", "deepseek-", "gpt-", "o1", "o3", "o4")
_DENSE_ASCII = re.compile(rf"[0-9{re.escape(punctuation)}]{{3,}}")
_VOWEL = re.compile("[aeiouAEIOU]")
_ASCII_WORD = re.compile(r" ?\b[A-Z]?[a-z]{1,19}\b", re.ASCII)


def _gpt2_ranks(data: bytes) -> dict[bytes, int]:
    """Decode the image's verified GPT-2 encoder.json into ordinary byte ranks.

    GPT-2 maps nonprinting bytes and space to successive codepoints from 256.
    Its encoder already contains the merge ranks, excluding the special EOF.
    """
    decoder = {chr(b): b for b in range(256) if chr(b).isprintable() and b != 32}
    remaining = [b for b in range(256) if chr(b) not in decoder]
    decoder.update({chr(256 + i): b for i, b in enumerate(remaining)})
    return {
        bytes(decoder[c] for c in token): rank for token, rank in json.loads(data).items() if token != "<|endoftext|>"
    }


@lru_cache(maxsize=len(_VOCABS))
def _cached_encoding(directory: str, name: str) -> tiktoken.Encoding | None:
    """Read one pinned local vocabulary once per worker, without touching the registry.

    Call only with a configured directory and a pinned name. Missing, unreadable
    or corrupt caches yield None. Only parse bytes whose digest matched, and
    never invoke a remote-capable loader.
    """
    key, digest, pattern = _VOCABS[name]
    path = Path(directory) / key
    try:
        if not path.is_file():
            return None
        with path.open("rb") as source:
            data = source.read(4 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            return None
        if name == "gpt2":
            ranks = _gpt2_ranks(data)
        else:
            ranks = {b64decode(token): int(rank) for token, rank in (line.split() for line in data.splitlines())}
        return tiktoken.Encoding(name, pat_str=pattern, mergeable_ranks=ranks, special_tokens={})
    except (OSError, ValueError):
        return None


class _LocalEncoding(NamedTuple):
    bpe: tiktoken.Encoding
    exact: bool


def _local_encoding(model_name: str) -> _LocalEncoding | None:
    """Prefer the model's own BPE, then a local proxy for known families only.

    Recheck the in-memory registry on each call even after a disk miss.
    An unknown family or completely cold worker uses the text heuristic.
    """
    try:
        exact = tiktoken.encoding_name_for_model(model_name)
    except KeyError:
        if not model_name.lower().startswith(_PROXY_FAMILIES):
            return None
        exact = None

    directory = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR"))
    if directory is None:
        directory = os.path.join(tempfile.gettempdir(), "data-gym-cache")
    candidates = dict.fromkeys([exact, *_VOCABS]) if exact else _VOCABS
    for name in candidates:
        encoding = ENCODINGS.get(name)
        if encoding is None and directory and name in _VOCABS:
            encoding = _cached_encoding(directory, name)
        if encoding is not None:
            return _LocalEncoding(encoding, name == exact)
    return None


def _estimate_text(text: str, encoding: _LocalEncoding | None) -> int:
    """Budget ordinary text with a 25% exact or 35% proxy margin, rounded up.

    Without a usable tokenizer, discount only bounded English words (including
    a leading space) at three bytes per token, rounding each word separately.
    Other bytes retain their full allowance. This is a reservation heuristic,
    not a guaranteed bound for arbitrary text or proprietary tokenizers.
    """
    if encoding is None:
        return _estimate_without_bpe(text)
    try:
        if encoding.exact:
            tokens = len(encoding.bpe.encode_ordinary(text))
            return (tokens * 5 + 3) // 4
        # A proxy may merge a long number or symbol run where another BPE
        # emits single digits (e.g. Qwen). Tokenize one representative digit
        # in context and budget each remaining byte in the run separately.
        compact = _DENSE_ASCII.sub("0", text)
        tokens = len(encoding.bpe.encode_ordinary(compact))
        # Keep a floor for CJK characters and emoji merged by the proxy.
        extra_bytes = 0 if text.isascii() else len(text.encode("utf-8", errors="surrogatepass")) - len(text)
        return len(text) - len(compact) + max((tokens * 27 + 19) // 20, extra_bytes)
    except Exception:
        # A tokenizer failure must not bypass pre-invocation reservation.
        return _estimate_without_bpe(text)


def _estimate_without_bpe(text: str) -> int:
    """Return a positive budget for nonempty text, preserving all non-ASCII bytes.

    Bound word length and require a vowel to avoid discounting long opaque
    identifiers, consonant runs, or arbitrary mixed-case code as prose.
    """
    estimate = len(text.encode("utf-8", errors="surrogatepass"))
    for match in _ASCII_WORD.finditer(text):
        if _VOWEL.search(text, match.start(), match.end()):
            size = match.end() - match.start()
            estimate -= size - (size + 2) // 3
    return estimate


def _estimate_content_block(block: object, encoding: _LocalEncoding | None, opaque_allowance: int) -> int:
    """Count text block protocol data or reserve a context-sized opaque block allowance."""
    try:
        if isinstance(block, TextPromptMessageContent):
            return _MESSAGE_OVERHEAD + _estimate_text(block.model_dump_json(exclude_none=True), encoding)
        if isinstance(block, Mapping) and block.get("type") == "text" and isinstance(block.get("data"), str):
            return _MESSAGE_OVERHEAD + _estimate_text(json.dumps(dict(block), ensure_ascii=False), encoding)
    except Exception:
        return _MESSAGE_OVERHEAD + opaque_allowance
    return _MESSAGE_OVERHEAD + opaque_allowance


def estimate_input_tokens(
    *,
    model_name: str,
    prompt_messages: Sequence[PromptMessage | Mapping[str, JsonValue]],
    tools: Sequence[PromptMessageTool] | None = None,
    context_size: int = DEFAULT_METERED_CONTEXT_SIZE,
) -> int:
    """Estimate all prompt and tool protocol data without network or plugin calls.

    Empty message and tool sequences cost zero; every nonempty sequence costs
    a positive integer. The caller may provide a larger model context size for
    opaque media allowances. Agent Gateway maps are estimated without parsing
    or rewriting their provider-specific fields.
    """
    if not prompt_messages and not tools:
        return 0
    encoding = _local_encoding(model_name)
    opaque_allowance = max(DEFAULT_METERED_CONTEXT_SIZE, context_size)
    total = _INVOCATION_OVERHEAD
    for message in prompt_messages:
        total += _MESSAGE_OVERHEAD
        content = message.get("content") if isinstance(message, Mapping) else message.content
        try:
            # Count role, name, assistant tool calls and opaque protocol state
            # independently of media. In particular, never tokenize base64 media.
            envelope = (
                json.dumps({key: value for key, value in message.items() if key != "content"}, ensure_ascii=False)
                if isinstance(message, Mapping)
                else message.model_dump_json(exclude={"content"}, exclude_none=True)
            )
            total += _estimate_text(envelope, encoding)
        except Exception:
            # Serialization failures and unknown message shapes are not free.
            total += opaque_allowance
        if isinstance(content, str):
            total += _estimate_text(content, encoding)
        elif isinstance(content, list):
            total += sum(_estimate_content_block(block, encoding, opaque_allowance) for block in content)
        elif content is not None:
            total += opaque_allowance
    for tool in tools or ():
        total += _TOOL_OVERHEAD
        try:
            total += _estimate_text(tool.model_dump_json(exclude_none=True), encoding)
        except Exception:
            total += opaque_allowance
    return total
