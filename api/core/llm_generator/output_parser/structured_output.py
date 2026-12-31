import json
import re
from collections.abc import Generator, Mapping, Sequence
from copy import deepcopy
from enum import StrEnum
from typing import Any, Literal, NotRequired, cast, overload

import json_repair
from pydantic import TypeAdapter, ValidationError
from typing_extensions import TypedDict

from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.prompts import STRUCTURED_OUTPUT_PROMPT
from core.model_manager import ModelInstance
from graphon.model_runtime.callbacks.base_callback import Callback
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ParameterRule


class ResponseFormat(StrEnum):
    """Constants for model response formats"""

    JSON_SCHEMA = "json_schema"  # model's structured output mode. some model like gemini, gpt-4o,  support this mode.
    JSON = "JSON"  # model's json mode. some model like claude support this mode.
    JSON_OBJECT = "json_object"  # json mode's another alias. some model like deepseek-chat, qwen use this alias.


class SpecialModelType(StrEnum):
    """Constants for identifying model types"""

    GEMINI = "gemini"
    OLLAMA = "ollama"


class ModelParameters(TypedDict, extra_items=Any):
    """Model parameters handed to an invocation of this parser.

    ``json_schema`` and ``response_format`` are the keys negotiated here for
    structured output. Every other provider parameter passes through untouched,
    so unknown keys have to stay legal.
    """

    json_schema: NotRequired[str]
    response_format: NotRequired[str]


_MODEL_PARAMETERS_ADAPTER: TypeAdapter[ModelParameters] = TypeAdapter(ModelParameters)


def parse_model_parameters(raw: Mapping[str, Any] | None = None) -> ModelParameters:
    """Parse raw model parameters into the typed shape at the boundary."""
    return _MODEL_PARAMETERS_ADAPTER.validate_python(dict(raw or {}))


@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: Literal[True],
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> Generator[LLMResultChunkWithStructuredOutput]: ...
@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: Literal[False],
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput: ...
@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: bool = True,
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput | Generator[LLMResultChunkWithStructuredOutput]: ...
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: bool = True,
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput | Generator[LLMResultChunkWithStructuredOutput]:
    """
    Invoke large language model with structured output
    1. This method invokes model_instance.invoke_llm with json_schema
    2. Try to parse the result as structured output

    :param prompt_messages: prompt messages
    :param json_schema: json schema
    :param model_parameters: model parameters
    :param tools: tools for tool calling
    :param stop: stop words
    :param stream: is stream response
    :param callbacks: callbacks
    :return: full response or stream response chunk generator result
    """

    # handle native json schema
    model_parameters_with_json_schema = parse_model_parameters(model_parameters)

    if model_schema.support_structure_output:
        model_parameters_with_json_schema = _handle_native_json_schema(
            provider, model_schema, json_schema, model_parameters_with_json_schema, model_schema.parameter_rules
        )
    else:
        # Set appropriate response format based on model capabilities
        _set_response_format(model_parameters_with_json_schema, model_schema.parameter_rules)

        # handle prompt based schema
        prompt_messages = _handle_prompt_based_schema(
            prompt_messages=prompt_messages,
            structured_output_schema=json_schema,
        )

    llm_result = model_instance.invoke_llm(
        prompt_messages=list(prompt_messages),
        model_parameters=model_parameters_with_json_schema,
        tools=tools,
        stop=stop,
        stream=stream,
        callbacks=callbacks,
        request_metadata=request_metadata,
    )

    if isinstance(llm_result, LLMResult):
        if not isinstance(llm_result.message.content, str):
            raise OutputParserError(
                f"Failed to parse structured output, LLM result is not a string: {llm_result.message.content}"
            )

        return LLMResultWithStructuredOutput(
            structured_output=_parse_structured_output(llm_result.message.content),
            model=llm_result.model,
            message=llm_result.message,
            usage=llm_result.usage,
            system_fingerprint=llm_result.system_fingerprint,
            prompt_messages=llm_result.prompt_messages,
        )
    else:

        def generator() -> Generator[LLMResultChunkWithStructuredOutput]:
            result_text: str = ""
            prompt_messages: Sequence[PromptMessage] = []
            system_fingerprint: str | None = None
            for event in llm_result:
                if isinstance(event, LLMResultChunk):
                    prompt_messages = event.prompt_messages
                    system_fingerprint = event.system_fingerprint

                    match event.delta.message.content:
                        case str():
                            result_text += event.delta.message.content
                        case list():
                            for item in event.delta.message.content:
                                if isinstance(item, TextPromptMessageContent):
                                    result_text += item.data

                yield LLMResultChunkWithStructuredOutput(
                    model=model_schema.model,
                    prompt_messages=prompt_messages,
                    system_fingerprint=system_fingerprint,
                    delta=event.delta,
                )

            yield LLMResultChunkWithStructuredOutput(
                structured_output=_parse_structured_output(result_text),
                model=model_schema.model,
                prompt_messages=prompt_messages,
                system_fingerprint=system_fingerprint,
                delta=LLMResultChunkDelta(
                    index=0,
                    message=AssistantPromptMessage(content=""),
                    usage=None,
                    finish_reason=None,
                ),
            )

        return generator()


def _handle_native_json_schema(
    provider: str,
    model_schema: AIModelEntity,
    structured_output_schema: Mapping,
    model_parameters: ModelParameters,
    rules: list[ParameterRule],
) -> ModelParameters:
    """
    Handle structured output for models with native JSON schema support.

    :param model_parameters: Model parameters to update
    :param rules: Model parameter rules
    :return: Updated model parameters with JSON schema configuration
    """
    # Process schema according to model requirements
    schema_json = _prepare_schema_for_model(provider, model_schema, structured_output_schema)

    # Set JSON schema in parameters
    model_parameters["json_schema"] = json.dumps(schema_json, ensure_ascii=False)

    # Set appropriate response format if required by the model
    for rule in rules:
        if rule.name == "response_format" and ResponseFormat.JSON_SCHEMA in rule.options:
            model_parameters["response_format"] = ResponseFormat.JSON_SCHEMA

    return model_parameters


def _set_response_format(model_parameters: ModelParameters, rules: list[ParameterRule]) -> None:
    """
    Set the appropriate response format parameter based on model rules.

    :param model_parameters: Model parameters to update
    :param rules: Model parameter rules
    """
    for rule in rules:
        if rule.name == "response_format":
            if ResponseFormat.JSON in rule.options:
                model_parameters["response_format"] = ResponseFormat.JSON
            elif ResponseFormat.JSON_OBJECT in rule.options:
                model_parameters["response_format"] = ResponseFormat.JSON_OBJECT


def _handle_prompt_based_schema(
    prompt_messages: Sequence[PromptMessage], structured_output_schema: Mapping
) -> list[PromptMessage]:
    """
    Handle structured output for models without native JSON schema support.
    This function modifies the prompt messages to include schema-based output requirements.

    Args:
        prompt_messages: Original sequence of prompt messages

    Returns:
        list[PromptMessage]: Updated prompt messages with structured output requirements
    """
    # Convert schema to string format
    schema_str = json.dumps(structured_output_schema, ensure_ascii=False)

    # Find existing system prompt with schema placeholder
    system_prompt = next(
        (prompt for prompt in prompt_messages if isinstance(prompt, SystemPromptMessage)),
        None,
    )
    structured_output_prompt = STRUCTURED_OUTPUT_PROMPT.replace("{{schema}}", schema_str)
    # Prepare system prompt content
    system_prompt_content = (
        structured_output_prompt + "\n\n" + system_prompt.content
        if system_prompt and isinstance(system_prompt.content, str)
        else structured_output_prompt
    )
    system_prompt = SystemPromptMessage(content=system_prompt_content)

    # Extract content from the last user message

    filtered_prompts = [prompt for prompt in prompt_messages if not isinstance(prompt, SystemPromptMessage)]
    updated_prompt = [system_prompt] + filtered_prompts

    return updated_prompt


# A complete reasoning block at the start of the text, matched on the original string so
# offsets stay valid for characters whose lowercase form has a different length.
_LEADING_REASONING_BLOCK = re.compile(r"\s*<think\b[^>]*>.*?</think>", re.IGNORECASE | re.DOTALL)
_LEADING_REASONING_OPEN = re.compile(r"\s*<think\b", re.IGNORECASE)
_MAPPING_ADAPTER: TypeAdapter[Mapping[str, Any]] = TypeAdapter(Mapping[str, Any])


def _strip_leading_reasoning_blocks(text: str) -> str:
    """Return the answer that follows the reasoning blocks a response opens with.

    Reasoning models emit their chain of thought in a ``<think>`` block that the provider
    concatenates ahead of the answer. Only blocks at the start of the response count as
    reasoning: a ``<think>`` tag later in the text is part of the answer and is kept.

    Preconditions:
        ``text`` is the raw model output; it may be empty and may contain no reasoning.

    Postconditions:
        Pure function, no side effects, never raises; runs in time linear in ``len(text)``.
        Leading whitespace and every leading complete ``<think ...>...</think>`` block
        (tags matched case-insensitively, attributes allowed, whitespace between blocks
        tolerated) are removed, and the remainder is returned with leading whitespace
        stripped. Text without a leading block is returned with only leading whitespace
        stripped. Returns ``""`` when a leading block is never closed (truncated output)
        or when nothing follows the blocks, so callers can tell "no answer" from an answer.
    """
    answer_text = text
    block = _LEADING_REASONING_BLOCK.match(answer_text)
    while block:
        answer_text = answer_text[block.end() :]
        block = _LEADING_REASONING_BLOCK.match(answer_text)
    if _LEADING_REASONING_OPEN.match(answer_text):
        return ""
    return answer_text.lstrip()


def _parse_structured_output(result_text: str) -> Mapping[str, Any]:
    """Parse the model's text output into the structured output object.

    Preconditions:
        ``result_text`` is the complete text the model returned; it may open with
        reasoning blocks (see ``_strip_leading_reasoning_blocks``).

    Postconditions:
        Returns a dict. When the answer after any leading complete reasoning blocks is a
        valid JSON object, it is returned as parsed, without ``json_repair``, so a reasoning
        prefix alone never sends a valid answer through the lossy repair path.
        Otherwise the output is repaired with ``json_repair``: for a response opening with
        a reasoning block that repairs into several candidates, the answer after the blocks
        is preferred if it still repairs into candidates; of a list of candidates the first
        dict wins, or ``{}`` if there is none.
        Raises ``OutputParserError`` when the repaired value is neither a dict nor a list
        (for example empty or non-JSON text). The strict parse only accepts a JSON object,
        so anything else reaches the repair path. No side effects.
    """
    structured_output: Mapping[str, Any] = {}
    parsed: Mapping[str, Any] = {}
    # A truncated or reasoning-only response has no answer to parse strictly, so fall back
    # to the whole text and keep the repair behaviour it had before.
    strict_text = _strip_leading_reasoning_blocks(result_text) or result_text
    try:
        parsed = _MAPPING_ADAPTER.validate_json(strict_text)
        if not isinstance(parsed, dict):
            raise OutputParserError(f"Failed to parse structured output: {result_text}")
        structured_output = parsed
    except ValidationError as caught_error:
        # if the result_text is not a valid json, try to repair it
        temp_parsed = json_repair.loads(result_text)
        if isinstance(temp_parsed, list) and result_text.lstrip().lower().startswith("<think"):
            # The response opens with a reasoning block and repaired into several objects.
            # A JSON object inside the reasoning becomes one of those candidates and the first
            # one wins. Repair what follows the leading blocks instead, and keep that result
            # only if it still yields candidates, so a truncated response behaves as it did
            # before. This drops a prefix rather than substituting every <think> block, which
            # would also empty literal tags inside the answer.
            answer_text = _strip_leading_reasoning_blocks(result_text)
            if answer_text:
                reparsed = json_repair.loads(answer_text)
                if isinstance(reparsed, dict | list):
                    temp_parsed = reparsed
        match temp_parsed:
            case dict():
                pass
            case list():
                # handle reasoning model like deepseek-r1 got '<think>\n\n</think>\n' prefix
                temp_parsed = next((item for item in temp_parsed if isinstance(item, dict)), {})
            case _:
                raise OutputParserError(f"Failed to parse structured output: {result_text}") from caught_error
        structured_output = cast(dict, temp_parsed)
    return structured_output


def _prepare_schema_for_model(provider: str, model_schema: AIModelEntity, schema: Mapping):
    """
    Prepare JSON schema based on model requirements.

    Different models have different requirements for JSON schema formatting.
    This function handles these differences.

    :param schema: The original JSON schema
    :return: Processed schema compatible with the current model
    """

    # Deep copy to avoid modifying the original schema
    processed_schema = dict(deepcopy(schema))

    # Apply model-specific transformations
    if SpecialModelType.GEMINI in model_schema.model:
        remove_additional_properties(processed_schema)
        return processed_schema
    elif SpecialModelType.OLLAMA in provider:
        return processed_schema
    else:
        # Default format with name field
        return {"schema": processed_schema, "name": "llm_response"}


def remove_additional_properties(schema: dict[str, Any] | list[Any] | None) -> None:
    """
    Remove additionalProperties fields from JSON schema.
    Used for models like Gemini that don't support this property.

    :param schema: JSON schema to modify in-place; values that are not a
        mapping are left untouched
    """
    if not isinstance(schema, dict):
        return

    # Remove additionalProperties at current level
    schema.pop("additionalProperties", None)

    # Process nested structures recursively
    for value in schema.values():
        match value:
            case dict():
                remove_additional_properties(value)
            case list():
                for item in value:
                    if isinstance(item, dict):
                        remove_additional_properties(item)
