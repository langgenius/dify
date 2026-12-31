from collections.abc import Generator
from unittest.mock import Mock, patch

import pytest

from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessageRole,
    PromptMessageTool,
)
from graphon.model_runtime.entities.model_entities import ModelType
from services.knowledge.retrieval.multi_dataset_react_route import ReactMultiDatasetRouter
from services.knowledge.retrieval.routing_model import RoutingModelConfig


def _tool(name: str, description: str = "desc") -> PromptMessageTool:
    return PromptMessageTool(name=name, description=description, parameters={})


class TestReactMultiDatasetRouter:
    def test_invoke_returns_none_when_no_tools(self) -> None:
        router = ReactMultiDatasetRouter()

        dataset_id, usage = router.invoke(
            query="python",
            dataset_tools=[],
            model_config=RoutingModelConfig(mode="chat", parameters={}, stop=[]),
            model_instance=Mock(),
            user_id="u1",
            tenant_id="t1",
        )

        assert dataset_id is None
        assert usage == LLMUsage.empty_usage()

    def test_invoke_returns_single_tool_directly(self) -> None:
        router = ReactMultiDatasetRouter()

        dataset_id, usage = router.invoke(
            query="python",
            dataset_tools=[_tool("dataset-1")],
            model_config=RoutingModelConfig(mode="chat", parameters={}, stop=[]),
            model_instance=Mock(),
            user_id="u1",
            tenant_id="t1",
        )

        assert dataset_id == "dataset-1"
        assert usage == LLMUsage.empty_usage()

    def test_invoke_handles_react_invoke_errors(self) -> None:
        router = ReactMultiDatasetRouter()

        with patch.object(router, "_invoke_llm", side_effect=RuntimeError("boom")):
            dataset_id, usage = router.invoke(
                query="python",
                dataset_tools=[_tool("dataset-1"), _tool("dataset-2")],
                model_config=RoutingModelConfig(mode="chat", parameters={}, stop=[]),
                model_instance=Mock(),
                user_id="u1",
                tenant_id="t1",
            )

        assert dataset_id is None
        assert usage == LLMUsage.empty_usage()

    def test_invoke_selects_action_tool_in_chat_mode(self) -> None:
        router = ReactMultiDatasetRouter()
        model_config = RoutingModelConfig(mode="chat", parameters={"temperature": 0.1}, stop=[])
        usage = LLMUsage.empty_usage()
        llm_output = 'Thought: pick dataset-2\nAction:\n```json\n{"action": "dataset-2", "action_input": "python"}\n```'

        with patch.object(router, "_invoke_llm", return_value=(llm_output, usage)) as mock_invoke:
            dataset_id, returned_usage = router.invoke(
                query="python",
                dataset_tools=[_tool("dataset-1", "d1"), _tool("dataset-2", "d2")],
                model_config=model_config,
                model_instance=Mock(),
                user_id="u1",
                tenant_id="t1",
            )

        assert dataset_id == "dataset-2"
        assert returned_usage == usage
        prompt_messages = mock_invoke.call_args.kwargs["prompt_messages"]
        assert len(prompt_messages) == 2
        assert prompt_messages[0].role == PromptMessageRole.SYSTEM
        assert "dataset-1" in prompt_messages[0].content
        assert "dataset-2" in prompt_messages[0].content
        assert prompt_messages[1].role == PromptMessageRole.USER
        assert prompt_messages[1].content == "python"

    def test_invoke_selects_action_tool_in_completion_mode_with_query_in_prompt(self) -> None:
        router = ReactMultiDatasetRouter()
        model_config = RoutingModelConfig(mode="completion", parameters={"temperature": 0.1}, stop=[])
        usage = LLMUsage.empty_usage()
        llm_output = 'Thought: pick dataset-2\nAction:\n```json\n{"action": "dataset-2", "action_input": "python"}\n```'

        with patch.object(router, "_invoke_llm", return_value=(llm_output, usage)) as mock_invoke:
            dataset_id, returned_usage = router.invoke(
                query="python",
                dataset_tools=[_tool("dataset-1", "d1"), _tool("dataset-2", "d2")],
                model_config=model_config,
                model_instance=Mock(),
                user_id="u1",
                tenant_id="t1",
            )

        assert dataset_id == "dataset-2"
        assert returned_usage == usage
        prompt = mock_invoke.call_args.kwargs["prompt_messages"][0].content
        assert "Question: python" in prompt
        assert "dataset-1: d1" in prompt
        assert "dataset-2: d2" in prompt
        assert "{input}" not in prompt
        assert "{agent_scratchpad}" not in prompt

    def test_completion_mode_prompt_differs_for_different_queries(self) -> None:
        router = ReactMultiDatasetRouter()
        model_config = RoutingModelConfig(mode="completion", parameters={"temperature": 0.1}, stop=[])
        usage = LLMUsage.empty_usage()
        llm_output = 'Thought: pick dataset-1\nAction:\n```json\n{"action": "dataset-1", "action_input": "python"}\n```'
        tools = [_tool("dataset-1", "d1"), _tool("dataset-2", "d2")]

        def completion_prompt_for(query: str) -> str:
            with patch.object(router, "_invoke_llm", return_value=(llm_output, usage)) as mock_invoke:
                dataset_id, _ = router.invoke(
                    query=query,
                    dataset_tools=tools,
                    model_config=model_config,
                    model_instance=Mock(),
                    user_id="u1",
                    tenant_id="t1",
                )
            assert dataset_id == "dataset-1"
            return mock_invoke.call_args.kwargs["prompt_messages"][0].content

        python_prompt = completion_prompt_for("python")
        weather_prompt = completion_prompt_for("weather in Tokyo")

        assert "Question: python" in python_prompt
        assert "Question: weather in Tokyo" in weather_prompt
        assert python_prompt != weather_prompt

    @pytest.mark.parametrize("mode", ["completion", "unknown-mode"])
    def test_react_invoke_returns_none_for_final_answer_in_non_chat_mode(self, mode: str) -> None:
        router = ReactMultiDatasetRouter()
        model_config = RoutingModelConfig(mode=mode, parameters={"temperature": 0.1}, stop=[])
        usage = LLMUsage.empty_usage()
        llm_output = 'Thought: done\nAction:\n```json\n{"action": "Final Answer", "action_input": "done"}\n```'

        with patch.object(router, "_invoke_llm", return_value=(llm_output, usage)) as mock_invoke:
            dataset_id, returned_usage = router._react_invoke(
                query="python",
                model_config=model_config,
                model_instance=Mock(),
                tools=[_tool("dataset-1", "d1"), _tool("dataset-2", "d2")],
                user_id="u1",
                tenant_id="t1",
            )

        assert dataset_id is None
        assert returned_usage == usage
        prompt_messages = mock_invoke.call_args.kwargs["prompt_messages"]
        assert "dataset-1: d1" in prompt_messages[0].content
        assert "dataset-2: d2" in prompt_messages[0].content

    def test_invoke_llm_and_handle_result(self) -> None:
        router = ReactMultiDatasetRouter()
        usage = LLMUsage.empty_usage()
        chunk = LLMResultChunk(
            model="m1",
            prompt_messages=[],
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="part"), usage=usage),
        )
        model_instance = Mock()
        model_instance.invoke_llm.return_value = iter([chunk])

        with patch("services.knowledge.retrieval.multi_dataset_react_route.ModelManager.for_tenant") as mock_manager:
            mock_manager.return_value.get_model_instance.return_value = model_instance
            text, returned_usage = router._invoke_llm(
                completion_param={"temperature": 0.1},
                model_instance=model_instance,
                prompt_messages=[],
                stop=["Observation:"],
                user_id="u1",
                tenant_id="t1",
            )

        assert text == "part"
        assert returned_usage == usage
        mock_manager.assert_called_once_with(tenant_id="t1", user_id="u1")
        mock_manager.return_value.get_model_instance.assert_called_once_with(
            tenant_id="t1",
            provider=model_instance.provider,
            model_type=ModelType.LLM,
            model=model_instance.model_name,
        )

    def test_handle_invoke_result_with_empty_usage(self) -> None:
        router = ReactMultiDatasetRouter()
        chunk = LLMResultChunk(
            model="m1",
            prompt_messages=[],
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="part"), usage=None),
        )

        def stream() -> Generator[LLMResultChunk]:
            yield chunk

        text, usage = router._handle_invoke_result(stream())

        assert text == "part"
        assert usage == LLMUsage.empty_usage()
