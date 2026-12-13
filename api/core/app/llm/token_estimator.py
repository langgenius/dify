"""Local conservative pre-invocation estimates for hosted LLM inputs."""

import json
from collections.abc import Mapping, Sequence

import tiktoken
from pydantic import JsonValue
from tiktoken.registry import ENCODINGS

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


def _local_encoding(model_name: str) -> tiktoken.Encoding | None:
    """Reuse an initialized local encoding; never trigger tiktoken's lazy download.

    tiktoken caches successfully initialized encodings in its process registry.
    On a cold process or an unknown model, use the UTF-8 byte bound instead.
    """
    try:
        return ENCODINGS.get(tiktoken.encoding_name_for_model(model_name))
    except KeyError:
        return None


def _estimate_text(text: str, encoding: tiktoken.Encoding | None) -> int:
    """Estimate with a 25% integer safety margin or a one-token-per-byte bound."""
    if encoding is not None:
        try:
            # Literal special-token strings in user input are ordinary text.
            tokens = len(encoding.encode_ordinary(text))
            return (tokens * 5 + 3) // 4
        except Exception:
            # A tokenizer failure must not bypass pre-invocation reservation.
            return len(text.encode("utf-8", errors="surrogatepass"))
    return len(text.encode("utf-8", errors="surrogatepass"))


def _estimate_content_block(block: object, encoding: tiktoken.Encoding | None, opaque_allowance: int) -> int:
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
