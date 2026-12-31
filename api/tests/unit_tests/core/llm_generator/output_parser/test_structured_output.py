import inspect
import json
from collections.abc import Generator, Iterator, Mapping, Sequence
from copy import deepcopy
from types import SimpleNamespace
from typing import Literal, overload, override

import pytest
from jsonschema import Draft7Validator

from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.output_parser.structured_output import (
    ModelParameters,
    ResponseFormat,
    _handle_prompt_based_schema,
    _parse_structured_output,
    invoke_llm_with_structured_output,
    parse_model_parameters,
    remove_additional_properties,
)
from core.llm_generator.prompts import STRUCTURED_OUTPUT_PROMPT
from core.model_manager import ModelInstance
from graphon.model_runtime.callbacks.base_callback import Callback
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultWithStructuredOutput,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import (
    AIModelEntity,
    FetchFrom,
    ModelFeature,
    ModelType,
    ParameterRule,
    ParameterType,
)


def _response_format_rule(options: list[str]) -> ParameterRule:
    return ParameterRule(
        name="response_format",
        label=I18nObject(en_US="Response format"),
        type=ParameterType.STRING,
        options=options,
    )


def make_model_schema(model: str, *, native: bool = False, response_formats: list[str] | None = None) -> AIModelEntity:
    """Build a model schema; ``response_formats=None`` means it declares no ``response_format`` rule."""
    return AIModelEntity(
        model=model,
        label=I18nObject(en_US=model),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
        features=[ModelFeature.STRUCTURED_OUTPUT] if native else [],
        parameter_rules=[] if response_formats is None else [_response_format_rule(response_formats)],
    )


class _ModelInstance(ModelInstance):
    """Return a configured response while checking the invocation contract.

    Without a response, answer with the stream flag and model parameters that were received.
    """

    def __init__(self, response: LLMResult | Iterator[LLMResultChunk | SimpleNamespace] | None = None) -> None:
        self.response = response
        self.invoked_model_parameters: list[ModelParameters] = []
        self.invoked_prompt_messages: list[Sequence[PromptMessage]] = []

    @overload
    def invoke_llm(
        self,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: dict[str, object] | None = None,
        tools: Sequence[PromptMessageTool] | None = None,
        stop: Sequence[str] | None = None,
        stream: Literal[True] = True,
        callbacks: list[Callback] | None = None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> Generator[LLMResultChunk | SimpleNamespace]: ...

    @overload
    def invoke_llm(
        self,
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, object] | None = None,
        tools: Sequence[PromptMessageTool] | None = None,
        stop: Sequence[str] | None = None,
        *,
        stream: Literal[False],
        callbacks: list[Callback] | None = None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> LLMResult: ...

    @overload
    def invoke_llm(
        self,
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, object] | None = None,
        tools: Sequence[PromptMessageTool] | None = None,
        stop: Sequence[str] | None = None,
        stream: bool = True,
        callbacks: list[Callback] | None = None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> LLMResult | Generator[LLMResultChunk | SimpleNamespace]: ...

    @override
    def invoke_llm(
        self,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: dict[str, object] | None = None,
        tools: Sequence[PromptMessageTool] | None = None,
        stop: Sequence[str] | None = None,
        stream: bool = True,
        callbacks: list[Callback] | None = None,
        request_metadata: Mapping[str, object] | None = None,
    ) -> LLMResult | Generator[LLMResultChunk | SimpleNamespace]:
        inspect.signature(ModelInstance.invoke_llm).bind(
            self,
            prompt_messages=prompt_messages,
            model_parameters=model_parameters,
            tools=tools,
            stop=stop,
            stream=stream,
            callbacks=callbacks,
            request_metadata=request_metadata,
        )
        self.invoked_prompt_messages.append(prompt_messages)
        self.invoked_model_parameters.append(parse_model_parameters(model_parameters))
        if self.response is None:
            message = AssistantPromptMessage(content=json.dumps({"stream": stream, "parameters": model_parameters}))
            if stream:
                delta = LLMResultChunkDelta(index=0, message=message)
                return (chunk for chunk in [LLMResultChunk(model="echo", delta=delta)])
            return LLMResult(model="echo", message=message, usage=LLMUsage.empty_usage())
        if isinstance(self.response, LLMResult):
            return self.response
        return (chunk for chunk in self.response)


class TestStructuredOutput:
    def test_remove_additional_properties(self) -> None:
        schema = {
            "type": "object",
            "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
            "required": ["name"],
            "additionalProperties": False,
            "nested": {"type": "object", "additionalProperties": True},
            "items": [{"type": "object", "additionalProperties": False}],
        }
        remove_additional_properties(schema)
        assert schema == {
            "type": "object",
            "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
            "required": ["name"],
            "nested": {"type": "object"},
            "items": [{"type": "object"}],
        }

    def test_remove_additional_properties_ignores_non_mapping(self) -> None:
        schemas = [{"additionalProperties": False}]
        remove_additional_properties(schemas)
        assert schemas == [{"additionalProperties": False}]
        remove_additional_properties(None)  # Should not raise

    @pytest.mark.parametrize("streamed", [False, True], ids=["blocking", "streaming"])
    @pytest.mark.parametrize(
        ("provider", "model", "native"),
        [
            ("openai", "gpt-4.1", True),
            ("google", "gemini-1.5-pro", True),
            ("ollama", "llama3", True),
            ("anthropic", "claude-3", False),
        ],
        ids=["openai-native", "gemini-native", "ollama-native", "prompt-fallback"],
    )
    def test_invoke_preserves_boolean_schema_and_values(
        self, provider: str, model: str, native: bool, streamed: bool
    ) -> None:
        schema = {
            "type": "object",
            "properties": {
                "is_active": {"type": "boolean", "enum": [True, False], "default": False},
                "nested": {
                    "type": "object",
                    "properties": {"visible": {"type": "boolean"}},
                    "required": ["visible"],
                    "additionalProperties": False,
                },
                "tags": {"type": "array", "items": {"type": "boolean"}},
                "optional": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
                "nullable": {"type": ["boolean", "null"]},
            },
            "required": ["is_active", "nested", "tags", "optional", "nullable"],
            "additionalProperties": False,
        }
        original_schema = deepcopy(schema)
        response = {
            "is_active": False,
            "nested": {"visible": True},
            "tags": [True, False],
            "optional": None,
            "nullable": False,
        }
        model_schema = make_model_schema(
            model, native=native, response_formats=[ResponseFormat.JSON_SCHEMA, ResponseFormat.JSON_OBJECT]
        )
        text = json.dumps(response)
        if streamed:
            llm_response = iter(
                [
                    LLMResultChunk(
                        model=model,
                        delta=LLMResultChunkDelta(index=index, message=AssistantPromptMessage(content=part)),
                    )
                    for index, part in enumerate((text[: len(text) // 2], text[len(text) // 2 :]))
                ]
            )
        else:
            llm_response = LLMResult(
                model=model,
                message=AssistantPromptMessage(content=text),
                usage=LLMUsage.empty_usage(),
            )
        model_instance = _ModelInstance(llm_response)

        result = invoke_llm_with_structured_output(
            provider=provider,
            model_schema=model_schema,
            model_instance=model_instance,
            prompt_messages=[UserPromptMessage(content="Return the account state")],
            json_schema=schema,
            stream=streamed,
        )

        output = (
            result.structured_output
            if isinstance(result, LLMResultWithStructuredOutput)
            else list(result)[-1].structured_output
        )
        assert output is not None
        assert output == response
        assert output["is_active"] is False
        Draft7Validator(schema).validate(output)
        assert schema == original_schema
        assert len(model_instance.invoked_model_parameters) == 1
        parameters = model_instance.invoked_model_parameters[0]
        if native:
            prepared = json.loads(parameters["json_schema"])
            expected_schema = deepcopy(schema)
            if provider == "google":
                expected_schema.pop("additionalProperties")
                expected_schema["properties"]["nested"].pop("additionalProperties")
            elif provider == "openai":
                assert prepared["name"] == "llm_response"
                prepared = prepared["schema"]
            assert prepared == expected_schema
            assert parameters["response_format"] == ResponseFormat.JSON_SCHEMA
            Draft7Validator(prepared).validate(output)
        else:
            assert "json_schema" not in parameters
            assert parameters["response_format"] == ResponseFormat.JSON_OBJECT
            prompts = model_instance.invoked_prompt_messages[0]
            assert isinstance(prompts[0], SystemPromptMessage)
            assert isinstance(prompts[0].content, str)
            assert json.dumps(schema) in prompts[0].content
            assert "Use JSON true or false for boolean values, never strings." in prompts[0].content
            assert "Do not output boolean value" not in prompts[0].content

    @pytest.mark.parametrize("value", [False, True, None, "false", "true"])
    def test_parse_structured_output_preserves_value_types(self, value: bool | str | None) -> None:
        result = _parse_structured_output(json.dumps({"value": value}))
        assert result == {"value": value}
        assert type(result["value"]) is type(value)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("{'key': 'value'}", {"key": "value"}, id="single-quotes"),
            pytest.param('{"name": "test"', {"name": "test"}, id="missing-closing-brace"),
            pytest.param('[{"key": "value"}]', {"key": "value"}, id="list-with-object"),
            pytest.param(
                '[{"thought": "reasoning process"}, "other content"]',
                {"thought": "reasoning process"},
                id="list-with-object-and-text",
            ),
            pytest.param("[1, 2, 3]", {}, id="list-without-object"),
        ],
    )
    def test_parse_structured_output_repairs_output(self, text: str, expected: dict[str, str]) -> None:
        assert _parse_structured_output(text) == expected

    @pytest.mark.parametrize("text", ["", "not a json at all"], ids=["empty", "prose"])
    def test_parse_structured_output_rejects_output_without_json(self, text: str) -> None:
        with pytest.raises(OutputParserError) as excinfo:
            _parse_structured_output(text)
        assert str(excinfo.value) == f"Failed to parse structured output: {text}"

    def test_parse_structured_output_ignores_json_in_reasoning_block(self) -> None:
        # Providers concatenate the reasoning block ahead of the answer, so a JSON object inside
        # <think> must not be taken as the structured output.
        text = '<think>\nthinking out loud\n{"think": "start"}\n</think>\n{"type": "user_input", "content": "hi"}'
        assert _parse_structured_output(text) == {"type": "user_input", "content": "hi"}

    def test_parse_structured_output_prefers_answer_over_reasoning_of_same_shape(self) -> None:
        text = '<think>{"type": "draft", "content": "guess"}</think>{"type": "user_input", "content": "final"}'
        assert _parse_structured_output(text) == {"type": "user_input", "content": "final"}

    def test_parse_structured_output_ignores_reasoning_block_with_attributes(self) -> None:
        text = '<Think duration="2s">{"think": "start"}</think>{"type": "user_input"}'
        assert _parse_structured_output(text) == {"type": "user_input"}

    def test_parse_structured_output_keeps_literal_think_tags_inside_answer(self) -> None:
        text = '{"content": "<think>quoted, not reasoning</think>"}'
        assert _parse_structured_output(text) == {"content": "<think>quoted, not reasoning</think>"}

    def test_parse_structured_output_keeps_literal_think_tags_in_fenced_answer(self) -> None:
        # Not strictly valid JSON, so it goes through the repair path, and the tags are still part
        # of the answer rather than reasoning.
        text = '```json\n{"content": "<think>quoted, not reasoning</think>"}\n```'
        assert _parse_structured_output(text) == {"content": "<think>quoted, not reasoning</think>"}

    def test_parse_structured_output_keeps_literal_think_tags_in_repaired_list(self) -> None:
        # Repairs into several candidates, and the first one is already the answer: a response that
        # does not open with a reasoning block keeps its literal tags.
        text = '{"content": "<think>quoted, not reasoning</think>"}\n{"extra": 1}'
        assert _parse_structured_output(text) == {"content": "<think>quoted, not reasoning</think>"}

    def test_parse_structured_output_keeps_literal_think_tags_after_reasoning_block(self) -> None:
        text = '<think>reasoning without json</think>{"content": "<think>x</think>"}\n{"extra": 1}'
        assert _parse_structured_output(text) == {"content": "<think>x</think>"}

    def test_parse_structured_output_keeps_literal_think_tags_after_empty_reasoning_block(self) -> None:
        # The deepseek-r1 '<think>\n\n</think>\n' prefix the repair fallback already knew about.
        text = '<think>\n\n</think>\n{"content": "<think>x</think>"}\n{"extra": 1}'
        assert _parse_structured_output(text) == {"content": "<think>x</think>"}

    @pytest.mark.parametrize("reasoning", ['{"key": "value"}', '{"key": "value"}\n{"other": 1}'])
    def test_parse_structured_output_unclosed_reasoning_block(self, reasoning: str) -> None:
        # A truncated answer keeps whatever the repair fallback made of it before.
        text = f"<think>{reasoning}"
        assert _parse_structured_output(text) == {"key": "value"}

    @pytest.mark.parametrize("reasoning", ['{"key": "value"}', '{"key": "value"}\n{"other": 1}'])
    def test_parse_structured_output_reasoning_only_output(self, reasoning: str) -> None:
        # Nothing but reasoning: there is no answer to prefer, so the old result stands.
        text = f"<think>{reasoning}</think>"
        assert _parse_structured_output(text) == {"key": "value"}

    def test_parse_structured_output_keeps_candidates_when_answer_cannot_be_repaired(self) -> None:
        # Repairing the answer produces a scalar, so retain the original object candidates.
        text = '<think>{"key": "value"}\n{"other": 1}</think>not json'
        assert _parse_structured_output(text) == {"key": "value"}

    def test_parse_structured_output_skips_consecutive_reasoning_blocks(self) -> None:
        text = ' \n<Think>{"draft": 1}</THINK>\n<think>{"draft": 2}</think>\n{"answer": "final"}'
        assert _parse_structured_output(text) == {"answer": "final"}

    @pytest.mark.parametrize("stream", [False, True])
    @pytest.mark.parametrize(
        ("native", "response_formats", "negotiated"),
        [
            pytest.param(
                True,
                ["json_schema"],
                {
                    "json_schema": '{"schema": {"type": "object"}, "name": "llm_response"}',
                    "response_format": "json_schema",
                },
                id="native",
            ),
            pytest.param(
                True,
                None,
                {},
                id="native-without-rule",
            ),
            pytest.param(False, ["JSON"], {"response_format": "JSON"}, id="prompt-json"),
            pytest.param(False, ["json_object"], {"response_format": "json_object"}, id="prompt-json-object"),
            pytest.param(False, None, {}, id="prompt-without-rule"),
        ],
    )
    def test_invoke_forwards_stream_and_negotiated_parameters(
        self, native: bool, response_formats: list[str] | None, negotiated: ModelParameters, stream: bool
    ) -> None:
        result = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=make_model_schema("gpt-4o", native=native, response_formats=response_formats),
            model_instance=_ModelInstance(),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={"type": "object"},
            model_parameters={"temperature": 0.7, "max_tokens": 100},
            stream=stream,
        )

        output = (
            result.structured_output
            if isinstance(result, LLMResultWithStructuredOutput)
            else list(result)[-1].structured_output
        )
        assert output == {"stream": stream, "parameters": {"temperature": 0.7, "max_tokens": 100, **negotiated}}

    @pytest.mark.parametrize(
        ("system_prompts", "suffix"),
        [
            pytest.param(
                [SystemPromptMessage(content="Existing system prompt")], "\n\nExisting system prompt", id="merge"
            ),
            pytest.param([], "", id="create"),
        ],
    )
    def test_handle_prompt_based_schema(self, system_prompts: list[SystemPromptMessage], suffix: str) -> None:
        user_prompt = UserPromptMessage(content="User question")

        result = _handle_prompt_based_schema([*system_prompts, user_prompt], {"type": "object", "title": "名称"})

        instructions = STRUCTURED_OUTPUT_PROMPT.replace("{{schema}}", '{"type": "object", "title": "名称"}')
        assert result == [SystemPromptMessage(content=instructions + suffix), user_prompt]

    @pytest.mark.parametrize(
        ("provider", "model", "native"),
        [("openai", "gpt-4o", True), ("anthropic", "claude-3", False)],
        ids=["native", "prompt-fallback"],
    )
    def test_invoke_blocking_keeps_model_result(self, provider: str, model: str, native: bool) -> None:
        usage = LLMUsage.empty_usage()
        usage.total_tokens = 15
        message = AssistantPromptMessage(content='{"result": "success"}')

        result = invoke_llm_with_structured_output(
            provider=provider,
            model_schema=make_model_schema(model, native=native),
            model_instance=_ModelInstance(
                LLMResult(
                    model=model,
                    message=message,
                    usage=usage,
                    system_fingerprint="fp1",
                    prompt_messages=[UserPromptMessage(content="hi")],
                )
            ),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={"type": "object"},
            stream=False,
        )

        assert isinstance(result, LLMResultWithStructuredOutput)
        assert result.structured_output == {"result": "success"}
        assert result.model == model
        assert result.message == message
        assert result.usage == usage
        assert result.system_fingerprint == "fp1"
        assert result.prompt_messages == [UserPromptMessage(content="hi")]

    def test_invoke_llm_with_structured_output_native_declared_but_plugin_cannot_use(self) -> None:
        """Regression for #40907: a model whose YAML declares
        `structured-output` in `features` but whose parameter rules do not
        list `json_schema` as a `response_format` option must NOT take the
        native path. Pre-fix the native path set `json_schema` in the
        request body without setting `response_format`, so the provider
        plugin (which has no `response_format` concept) silently dropped
        the schema and the prompt-based fallback was excluded. The
        result was unconstrained output despite the user enabling
        structured output in the editor.
        """
        # No `response_format` parameter rule at all — the provider plugin
        # has no `response_format` concept (the `claude-sonnet-4-6` /
        # `langgenius/anthropic` v0.3.26 instance from #40907).
        model_schema = make_model_schema("claude-sonnet-4-6", native=True, response_formats=None)
        model_instance = _ModelInstance(
            LLMResult(
                model="claude-sonnet-4-6",
                message=AssistantPromptMessage(content='{"result": "success"}'),
                usage=LLMUsage.empty_usage(),
                system_fingerprint="fp_prompt_fallback",
                prompt_messages=[UserPromptMessage(content="hi")],
            )
        )

        result = invoke_llm_with_structured_output(
            provider="anthropic",
            model_schema=model_schema,
            model_instance=model_instance,
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={"type": "object"},
            stream=False,
        )

        assert isinstance(result, LLMResultWithStructuredOutput)
        assert result.structured_output == {"result": "success"}
        # The system fingerprint is the prompt-fallback value because the
        # model fell through to the prompt-based branch.
        assert result.system_fingerprint == "fp_prompt_fallback"
        # The native branch would have called _handle_native_json_schema,
        # which is the only path that sets `json_schema` in
        # model_parameters. The prompt-based branch never sets that key.
        assert "json_schema" not in model_instance.invoked_model_parameters[0]
        # The prompt-based branch must inject the schema placeholder into
        # the system prompt. Verify the schema payload made it into
        # prompt_messages.
        injected = model_instance.invoked_prompt_messages[0]
        assert any(
            isinstance(msg, SystemPromptMessage)
            and isinstance(msg.content, str)
            and "{{schema}}" not in msg.content
            and '"type": "object"' in msg.content
            for msg in injected
        )

    def test_invoke_llm_with_structured_output_native_declared_but_response_format_rule_omits_json_schema(
        self,
    ) -> None:
        """Regression for #40907 (variant): the parameter rules contain a
        `response_format` option, but the option list does not include
        `json_schema`. Pre-fix the native path was taken and the schema
        was silently dropped. Post-fix the prompt-based fallback runs.
        """
        # The model has a response_format rule, but it only supports plain
        # `json` — not `json_schema`. The provider plugin therefore
        # cannot consume the structured output schema.
        model_schema = make_model_schema(
            "model-without-json-schema",
            native=True,
            response_formats=[ResponseFormat.JSON],
        )
        model_instance = _ModelInstance(
            LLMResult(
                model="model-without-json-schema",
                message=AssistantPromptMessage(content='{"result": "success"}'),
                usage=LLMUsage.empty_usage(),
                system_fingerprint="fp_prompt_fallback_2",
                prompt_messages=[UserPromptMessage(content="hi")],
            )
        )

        result = invoke_llm_with_structured_output(
            provider="some-provider",
            model_schema=model_schema,
            model_instance=model_instance,
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={"type": "object"},
            stream=False,
        )

        assert isinstance(result, LLMResultWithStructuredOutput)
        assert result.structured_output == {"result": "success"}
        assert result.system_fingerprint == "fp_prompt_fallback_2"
        # Confirm the prompt-based path was used: the schema was injected
        # into a system prompt and `json_schema` was NOT set in the
        # request body.
        assert "json_schema" not in model_instance.invoked_model_parameters[0]
        injected = model_instance.invoked_prompt_messages[0]
        assert any(
            isinstance(msg, SystemPromptMessage)
            and isinstance(msg.content, str)
            and "{{schema}}" not in msg.content
            and '"type": "object"' in msg.content
            for msg in injected
        )

    @pytest.mark.parametrize("native", [True, False], ids=["native", "prompt-fallback"])
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param('{"name": "test"', {"name": "test"}, id="missing-closing-brace"),
            pytest.param(
                '[{"thought": "reasoning process"}, "other content"]',
                {"thought": "reasoning process"},
                id="list-with-object-and-text",
            ),
        ],
    )
    def test_invoke_blocking_repairs_output(self, text: str, expected: dict[str, str], native: bool) -> None:
        result = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=make_model_schema("gpt-4o", native=native),
            model_instance=_ModelInstance(
                LLMResult(model="gpt-4o", message=AssistantPromptMessage(content=text), usage=LLMUsage.empty_usage())
            ),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={"type": "object"},
            stream=False,
        )

        assert isinstance(result, LLMResultWithStructuredOutput)
        assert result.structured_output == expected

    @pytest.mark.parametrize(
        ("native", "message"),
        [
            pytest.param(True, AssistantPromptMessage(content=None), id="native-none"),
            pytest.param(
                False,
                AssistantPromptMessage(content=[TextPromptMessageContent(data="not a string")]),
                id="prompt-fallback-list",
            ),
        ],
    )
    def test_invoke_blocking_rejects_non_string_content(self, native: bool, message: AssistantPromptMessage) -> None:
        with pytest.raises(OutputParserError, match="Failed to parse structured output, LLM result is not a string"):
            invoke_llm_with_structured_output(
                provider="openai",
                model_schema=make_model_schema("gpt-4o", native=native),
                model_instance=_ModelInstance(LLMResult(model="gpt-4o", message=message, usage=LLMUsage.empty_usage())),
                prompt_messages=[],
                json_schema={},
                stream=False,
            )

    @pytest.mark.parametrize("native", [True, False], ids=["native", "prompt-fallback"])
    def test_invoke_llm_with_structured_output_stream(self, native: bool) -> None:
        model_schema = make_model_schema("gpt-4", native=native)

        # String and list contents both carry part of the answer.
        chunk1 = LLMResultChunk(
            model=model_schema.model,
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(content='{"key": '), usage=LLMUsage.empty_usage()
            ),
            prompt_messages=[UserPromptMessage(content="hi")],
            system_fingerprint="fp1",
        )
        chunk2 = LLMResultChunk(
            model=model_schema.model,
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content='"value"')),
            prompt_messages=[UserPromptMessage(content="hi")],
            system_fingerprint="fp1",
        )
        chunk3 = LLMResultChunk(
            model=model_schema.model,
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(
                    content=[TextPromptMessageContent(data=', "extra": '), TextPromptMessageContent(data='"list"}')]
                ),
            ),
            prompt_messages=[UserPromptMessage(content="hi")],
            system_fingerprint="fp1",
        )
        # Preserve coverage for a delta-bearing event that is not an LLMResultChunk.
        event4 = SimpleNamespace(delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="")))

        generator = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=model_schema,
            model_instance=_ModelInstance(iter([chunk1, chunk2, chunk3, event4])),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={},
            stream=True,
        )

        chunks = list(generator)
        assert [chunk.delta for chunk in chunks] == [
            chunk1.delta,
            chunk2.delta,
            chunk3.delta,
            event4.delta,
            LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="")),
        ]
        assert [chunk.structured_output for chunk in chunks] == [
            None,
            None,
            None,
            None,
            {"key": "value", "extra": "list"},
        ]
        for chunk in chunks:
            assert chunk.model == "gpt-4"
            assert chunk.system_fingerprint == "fp1"
            assert chunk.prompt_messages == [UserPromptMessage(content="hi")]

    def test_invoke_llm_with_structured_output_stream_of_only_list_contents(self) -> None:
        model_schema = make_model_schema("gpt-4o")
        chunks_in = [
            LLMResultChunk(
                model=model_schema.model,
                delta=LLMResultChunkDelta(
                    index=0, message=AssistantPromptMessage(content=[TextPromptMessageContent(data=data)])
                ),
                prompt_messages=[UserPromptMessage(content="hi")],
                system_fingerprint="fp1",
            )
            for data in ('{"data":', ' "value"}')
        ]

        generator = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=model_schema,
            model_instance=_ModelInstance(iter(chunks_in)),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={},
            stream=True,
        )

        assert [chunk.structured_output for chunk in generator] == [None, None, {"data": "value"}]

    def test_invoke_llm_with_structured_output_stream_reasoning_block(self) -> None:
        model_schema = make_model_schema("gpt-4")

        # The reasoning block spans several deltas, so the tags only pair up once accumulated.
        deltas = ['<think>{"think": ', '"start"}</think>', '{"type": "user_input",', ' "content": "hi"}']
        chunks_in = [
            LLMResultChunk(
                model=model_schema.model,
                delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=delta)),
                prompt_messages=[UserPromptMessage(content="hi")],
                system_fingerprint="fp1",
            )
            for delta in deltas
        ]

        generator = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=model_schema,
            model_instance=_ModelInstance(iter(chunks_in)),
            prompt_messages=[UserPromptMessage(content="hi")],
            json_schema={},
            stream=True,
        )

        chunks = list(generator)
        assert chunks[-1].structured_output == {"type": "user_input", "content": "hi"}
        # The streamed text itself is untouched, so the reasoning still reaches the UI.
        assert "".join(str(chunk.delta.message.content) for chunk in chunks[:-1]) == "".join(deltas)

    def test_invoke_llm_with_structured_output_stream_no_id_events(self) -> None:
        model_schema = make_model_schema("gpt-4")

        model_instance = _ModelInstance(iter([]))

        generator = invoke_llm_with_structured_output(
            provider="openai",
            model_schema=model_schema,
            model_instance=model_instance,
            prompt_messages=[],
            json_schema={},
            stream=True,
        )

        with pytest.raises(OutputParserError, match="Failed to parse structured output"):
            list(generator)
