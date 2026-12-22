from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Generator, Iterator, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import override
from unittest.mock import MagicMock, Mock, create_autospec, patch, sentinel
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import Engine, Table, event
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope, grant_retriever_segment_access
from core.app.llm.model_access import DifyCredentialsProvider, DifyModelFactory
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.credit_usage import CreditUsageAppType
from core.entities.provider_entities import (
    CustomProviderConfiguration,
    QuotaConfiguration,
    QuotaUnit,
    RestrictModel,
    SystemConfiguration,
)
from core.errors.error import InsufficientHostedCreditsError
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.output_parser.structured_output import _parse_structured_output
from core.model_context import get_credit_usage_metadata
from core.model_manager import HostedCreditFallbackModelInstance, ModelInstance, QuotaManagedModelInstance
from core.plugin.impl.exc import PluginDaemonClientSideError, PluginInvokeError, PluginLLMPollingUnsupportedError
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.plugin.impl.model_runtime_factory import create_plugin_model_runtime
from core.plugin.plugin_service import PluginService
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.builtin_tool.providers.time.tools.current_time import CurrentTimeTool
from core.tools.entities.common_entities import I18nObject as CoreI18nObject
from core.tools.entities.tool_entities import ToolEntity, ToolIdentity, ToolInvokeMessage
from core.tools.entities.tool_entities import ToolProviderType as CoreToolProviderType
from core.tools.errors import ToolInvokeError
from core.tools.tool_engine import ToolEngine
from core.tools.tool_manager import ToolManager
from core.tools.utils.configuration import ToolParameterConfigurationManager
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow import node_runtime
from core.workflow.file_reference import parse_file_reference
from core.workflow.human_input_adapter import (
    BoundRecipient,
    DeliveryMethodType,
    EmailDeliveryConfig,
    EmailDeliveryMethod,
    EmailRecipients,
    WebAppDeliveryMethod,
    _WebAppDeliveryConfig,
)
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import (
    DifyFileReferenceFactory,
    DifyHumanInputNodeRuntime,
    DifyPreparedLLM,
    DifyPreparedPollingLLM,
    DifyPromptMessageSerializer,
    DifyRetrieverAttachmentLoader,
    DifyToolFileManager,
    DifyToolNodeRuntime,
    _WorkflowToolRuntimeBinding,
    apply_dify_debug_email_recipient,
    build_dify_llm_file_saver,
    resolve_dify_run_context,
)
from core.workflow.nodes.human_input.entities import FileInputConfig, FileListInputConfig, HumanInputNodeData
from core.workflow.system_variables import build_system_variables
from enums.provider import ProviderQuotaType
from extensions.ext_database import db
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from graphon.graph import Graph
from graphon.model_runtime.entities import (
    AssistantPromptMessage as _parameter_extractor_execution_behavior_AssistantPromptMessage,
)
from graphon.model_runtime.entities import UserPromptMessage
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import LLMMode, LLMPollingResult, LLMPollingStatus, LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage as _node_runtime_AssistantPromptMessage,
)
from graphon.model_runtime.entities.message_entities import PromptMessage
from graphon.model_runtime.entities.model_entities import AIModelEntity, FetchFrom, ModelFeature, ModelType
from graphon.model_runtime.memory.prompt_message_memory import PromptMessageMemory
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.model_runtime.protocols.llm_runtime import LLMModelRuntime
from graphon.node_events import StreamCompletedEvent
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.llm.node import LLMNode
from graphon.nodes.llm.runtime_protocols import LLMPollingCapableProtocol
from graphon.nodes.parameter_extractor.entities import ParameterExtractorNodeData
from graphon.nodes.parameter_extractor.parameter_extractor_node import ParameterExtractorNode
from graphon.nodes.tool.entities import ToolNodeData, ToolProviderType
from graphon.nodes.tool.exc import ToolRuntimeInvocationError, ToolRuntimeResolutionError
from graphon.nodes.tool.tool_node import ToolNode
from graphon.nodes.tool_runtime_entities import ToolRuntimeHandle, ToolRuntimeMessage
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables.segments import ArrayFileSegment, FileSegment
from models.base import TypeBase
from models.dataset import SegmentAttachmentBinding
from models.enums import CreatorUserRole
from models.model import StorageType, UploadFile
from models.provider import ProviderType
from models.tools import ToolFile
from services.billing_client import transport
from services.credit_pool_service import CreditPoolService
from services.file_service import UploadFileCreator
from services.moderation_invocation_errors import (
    ModerationRejectedInvocationError,
    ModerationUnavailableInvocationError,
)
from services.moderation_service import ModerationPhase
from tests.helpers.unit.core.model_fixtures import make_model_config, make_model_instance
from tests.helpers.unit.core.model_moderation_fixtures import (
    RecordingPollingRuntime,
    RecordingQuotaModelInstance,
    make_failing_moderated_model,
    make_moderated_model,
)
from tests.helpers.unit.core.workflow.nodes.parameter_extractor.fixtures.model import get_mocked_fetch_model_instance
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.workflow_test_utils import build_test_graph_init_params, build_test_run_context, build_test_variable_pool

pytest_plugins = ("tests.helpers.unit.core.workflow.nodes.parameter_extractor.fixtures.plugin_daemon",)

"""Unit coverage for LLM node execution with model boundaries replaced by test doubles."""


"""FOR MOCK FIXTURES, DO NOT REMOVE"""


def _knowledge_index_files() -> UploadFileCreator:
    return create_autospec(UploadFileCreator, instance=True)


def init_llm_node(config: dict[str, object]) -> LLMNode:
    graph_config = {
        "edges": [
            {
                "id": "start-source-next-target",
                "source": "start",
                "target": "llm",
            },
        ],
        "nodes": [{"data": {"type": "start", "title": "Start"}, "id": "start"}, config],
    }

    # Use proper UUIDs for database compatibility
    tenant_id = "9d2074fc-6f86-45a9-b09d-6ecc63b9056b"
    app_id = "9d2074fc-6f86-45a9-b09d-6ecc63b9056c"
    workflow_id = "9d2074fc-6f86-45a9-b09d-6ecc63b9056d"
    user_id = "9d2074fc-6f86-45a9-b09d-6ecc63b9056e"

    init_params = build_test_graph_init_params(
        workflow_id=workflow_id,
        graph_config=graph_config,
        tenant_id=tenant_id,
        app_id=app_id,
        user_id=user_id,
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
    )

    # construct variable pool
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(
            user_id="aaa",
            app_id=app_id,
            workflow_id=workflow_id,
            files=[],
            query="what's the weather today?",
            conversation_id="abababa",
        ),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )
    variable_pool.add(["abc", "output"], "sunny")

    graph_runtime_state = RuntimeState(
        workflow_id=workflow_id, variable_pool=variable_pool, start_at=time.perf_counter()
    )
    run_context = resolve_dify_run_context(init_params.run_context)

    node = LLMNode(
        node_id=str(uuid.uuid4()),
        data=LLMNodeData.model_validate(config["data"]),
        init_params=init_params,
        runtime_state=graph_runtime_state,
        credentials_provider=DifyCredentialsProvider(run_context=run_context),
        model_factory=DifyModelFactory(run_context=run_context),
        model_instance=DifyPreparedLLM(make_model_instance(provider="openai", model="gpt-3.5-turbo")),
        llm_file_saver=build_dify_llm_file_saver(run_context=run_context, http_client=graphon_ssrf_proxy),
        prompt_message_serializer=DifyPromptMessageSerializer(),
        http_client=graphon_ssrf_proxy,
    )

    return node


def _llm_node_execution_behavior_mock_db_session_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db.session, "close", MagicMock())


class TestLlmNodeExecutionBehaviorCases:
    @staticmethod
    @pytest.mark.parametrize("streamed", [False, True], ids=["blocking", "streaming"])
    @pytest.mark.parametrize("response_kind", ["valid", "schema_echo", "missing_field", "wrong_type"])
    def test_structured_output_validation_crosses_dify_model_boundary(
        monkeypatch: pytest.MonkeyPatch, streamed: bool, response_kind: str
    ) -> None:
        """A parsed JSON object must satisfy the node schema before success (#44722)."""
        from graphon.model_runtime.entities.llm_entities import (
            LLMResult,
            LLMResultChunk,
            LLMResultChunkDelta,
            LLMUsage,
        )
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, UserPromptMessage

        output_schema = {
            "type": "object",
            "properties": {"platform_name": {"type": "string"}, "post_content": {"type": "string"}},
            "required": ["platform_name", "post_content"],
            "additionalProperties": False,
        }
        responses = {
            "valid": {"platform_name": "RED", "post_content": "A short post"},
            "schema_echo": output_schema,
            "missing_field": {"platform_name": "RED"},
            "wrong_type": {"platform_name": "RED", "post_content": 42},
        }
        response = responses[response_kind]
        text = json.dumps(response)
        model_instance = make_model_instance(provider="openai", model="gpt-3.5-turbo")
        model_schema = make_model_config(provider="openai", model="gpt-3.5-turbo", mode="chat").model_schema
        monkeypatch.setattr(
            model_instance.model_type_instance, "get_model_schema", lambda *_args, **_kwargs: model_schema
        )
        usage = LLMUsage.empty_usage()

        def invoke_model(**kwargs: object) -> LLMResult | Generator[LLMResultChunk]:
            assert kwargs["stream"] is True
            if not streamed:
                return LLMResult(
                    model=model_schema.model,
                    prompt_messages=[],
                    message=AssistantPromptMessage(content=text),
                    usage=usage,
                )
            return (
                LLMResultChunk(
                    model=model_schema.model,
                    prompt_messages=[],
                    delta=LLMResultChunkDelta(
                        index=index,
                        message=AssistantPromptMessage(content=part),
                        usage=usage if index == 1 else None,
                        finish_reason="stop" if index == 1 else None,
                    ),
                )
                for index, part in enumerate((text[: len(text) // 2], text[len(text) // 2 :]))
            )

        monkeypatch.setattr(model_instance, "invoke_llm", invoke_model)
        node = init_llm_node(
            config={
                "id": "llm",
                "data": {
                    "title": "Structured post",
                    "type": "llm",
                    "model": {"provider": "openai", "name": "gpt-3.5-turbo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "Write a post"}],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                    "structured_output_enabled": True,
                    "structured_output": {"schema": output_schema},
                },
            }
        )
        node._model_instance = DifyPreparedLLM(model_instance)
        _llm_node_execution_behavior_mock_db_session_close(monkeypatch)
        monkeypatch.setattr(
            "graphon.nodes.llm.llm_utils.fetch_prompt_messages",
            lambda **_: ([UserPromptMessage(content="Write a post")], []),
        )

        completions = [event.node_run_result for event in node._run() if isinstance(event, StreamCompletedEvent)]

        assert len(completions) == 1
        result = completions[0]
        if response_kind == "valid":
            assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
            assert result.outputs is not None
            assert result.outputs["structured_output"] == response
        else:
            assert result.status == WorkflowNodeExecutionStatus.FAILED
            assert result.error_type == "LLMNodeError"
            assert result.error is not None
            assert "Structured output validation failed (stage=result, path=$" in result.error
            assert not result.outputs

    @staticmethod
    def test_execute_llm(monkeypatch: pytest.MonkeyPatch) -> None:
        node = init_llm_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "llm",
                    "model": {
                        "provider": "openai",
                        "name": "gpt-3.5-turbo",
                        "mode": "chat",
                        "completion_params": {},
                    },
                    "prompt_template": [
                        {
                            "role": "system",
                            "text": "you are a helpful assistant.\ntoday's weather is {{#abc.output#}}.",
                        },
                        {"role": "user", "text": "{{#sys.query#}}"},
                    ],
                    "memory": None,
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
        )

        _llm_node_execution_behavior_mock_db_session_close(monkeypatch)

        def build_model_instance() -> DifyPreparedLLM:
            from decimal import Decimal
            from unittest.mock import MagicMock

            from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
            from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

            model_instance = make_model_instance(provider="openai", model="gpt-3.5-turbo")
            schema = make_model_config(provider="openai", model="gpt-3.5-turbo", mode="chat").model_schema
            monkeypatch.setattr(model_instance, "get_model_schema", MagicMock(return_value=schema))
            mock_usage = LLMUsage(
                prompt_tokens=30,
                prompt_unit_price=Decimal("0.001"),
                prompt_price_unit=Decimal(1000),
                prompt_price=Decimal("0.00003"),
                completion_tokens=20,
                completion_unit_price=Decimal("0.002"),
                completion_price_unit=Decimal(1000),
                completion_price=Decimal("0.00004"),
                total_tokens=50,
                total_price=Decimal("0.00007"),
                currency="USD",
                latency=0.5,
            )
            mock_message = AssistantPromptMessage(content="Test response from mock")
            mock_llm_result = LLMResult(
                model="gpt-3.5-turbo",
                prompt_messages=[],
                message=mock_message,
                usage=mock_usage,
            )
            monkeypatch.setattr(model_instance, "invoke_llm", MagicMock(return_value=mock_llm_result))
            return DifyPreparedLLM(model_instance)

        # Mock fetch_prompt_messages to avoid database calls
        def mock_fetch_prompt_messages_1(**_kwargs: object) -> tuple[list[PromptMessage], list[str]]:
            from graphon.model_runtime.entities.message_entities import SystemPromptMessage, UserPromptMessage

            return [
                SystemPromptMessage(content="you are a helpful assistant. today's weather is sunny."),
                UserPromptMessage(content="what's the weather today?"),
            ], []

        node._model_instance = build_model_instance()

        with patch("graphon.nodes.llm.llm_utils.fetch_prompt_messages", mock_fetch_prompt_messages_1):
            # execute node
            result = node._run()
            assert isinstance(result, Generator)

            for item in result:
                if isinstance(item, StreamCompletedEvent):
                    assert item.node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED, (
                        f"{item.node_run_result.error_type}: {item.node_run_result.error}"
                    )
                    assert item.node_run_result.process_data is not None
                    assert item.node_run_result.outputs is not None
                    assert item.node_run_result.outputs.get("text") is not None
                    assert item.node_run_result.outputs.get("usage", {})["total_tokens"] > 0

    @staticmethod
    def test_execute_llm_with_jinja2(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test execute LLM node with jinja2
        """
        node = init_llm_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "llm",
                    "model": {"provider": "openai", "name": "gpt-3.5-turbo", "mode": "chat", "completion_params": {}},
                    "prompt_config": {
                        "jinja2_variables": [
                            {"variable": "sys_query", "value_selector": ["sys", "query"]},
                            {"variable": "output", "value_selector": ["abc", "output"]},
                        ]
                    },
                    "prompt_template": [
                        {
                            "role": "system",
                            "text": "you are a helpful assistant.\ntoday's weather is {{#abc.output#}}",
                            "jinja2_text": "you are a helpful assistant.\ntoday's weather is {{output}}.",
                            "edition_type": "jinja2",
                        },
                        {
                            "role": "user",
                            "text": "{{#sys.query#}}",
                            "jinja2_text": "{{sys_query}}",
                            "edition_type": "basic",
                        },
                    ],
                    "memory": None,
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
        )

        _llm_node_execution_behavior_mock_db_session_close(monkeypatch)

        def build_model_instance() -> DifyPreparedLLM:
            from decimal import Decimal
            from unittest.mock import MagicMock

            from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
            from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

            model_instance = make_model_instance(provider="openai", model="gpt-3.5-turbo")
            schema = make_model_config(provider="openai", model="gpt-3.5-turbo", mode="chat").model_schema
            monkeypatch.setattr(model_instance, "get_model_schema", MagicMock(return_value=schema))
            mock_usage = LLMUsage(
                prompt_tokens=30,
                prompt_unit_price=Decimal("0.001"),
                prompt_price_unit=Decimal(1000),
                prompt_price=Decimal("0.00003"),
                completion_tokens=20,
                completion_unit_price=Decimal("0.002"),
                completion_price_unit=Decimal(1000),
                completion_price=Decimal("0.00004"),
                total_tokens=50,
                total_price=Decimal("0.00007"),
                currency="USD",
                latency=0.5,
            )
            mock_message = AssistantPromptMessage(content="Test response: sunny weather and what's the weather today?")
            mock_llm_result = LLMResult(
                model="gpt-3.5-turbo",
                prompt_messages=[],
                message=mock_message,
                usage=mock_usage,
            )
            monkeypatch.setattr(model_instance, "invoke_llm", MagicMock(return_value=mock_llm_result))
            return DifyPreparedLLM(model_instance)

        # Mock fetch_prompt_messages to avoid database calls
        def mock_fetch_prompt_messages_2(**_kwargs: object) -> tuple[list[PromptMessage], list[str]]:
            from graphon.model_runtime.entities.message_entities import SystemPromptMessage, UserPromptMessage

            return [
                SystemPromptMessage(content="you are a helpful assistant. today's weather is sunny."),
                UserPromptMessage(content="what's the weather today?"),
            ], []

        node._model_instance = build_model_instance()

        with patch("graphon.nodes.llm.llm_utils.fetch_prompt_messages", mock_fetch_prompt_messages_2):
            # execute node
            result = node._run()

            for item in result:
                if isinstance(item, StreamCompletedEvent):
                    assert item.node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED
                    assert item.node_run_result.process_data is not None
                    assert "sunny" in json.dumps(item.node_run_result.process_data)
                    assert "what's the weather today?" in json.dumps(item.node_run_result.process_data)

    @staticmethod
    def test_extract_json() -> None:
        llm_texts = [
            '<think>\n\n</think>{"name": "test", "age": 123',  # resoning model (deepseek-r1)
            '{"name":"test","age":123}',  # json schema model (gpt-4o)
            '{\n    "name": "test",\n    "age": 123\n}',  # small model (llama-3.2-1b)
            '```json\n{"name": "test", "age": 123}\n```',  # json markdown (deepseek-chat)
            '{"name":"test",age:123}',  # without quotes (qwen-2.5-0.5b)
        ]
        result = {"name": "test", "age": 123}
        assert all(_parse_structured_output(item) == result for item in llm_texts)


"""Unit coverage for parameter extraction with the plugin-model boundary replaced."""


def get_mocked_fetch_memory(memory_text: str) -> MagicMock:
    class MemoryMock(PromptMessageMemory):
        @override
        def get_history_prompt_messages(
            self,
            max_token_limit: int = 2000,
            message_limit: int | None = None,
        ) -> list[PromptMessage]:
            return [
                UserPromptMessage(content=memory_text),
                _parameter_extractor_execution_behavior_AssistantPromptMessage(content="mocked answer"),
            ]

    return MagicMock(return_value=MemoryMock())


def init_parameter_extractor_node(
    config: dict[str, object], memory: PromptMessageMemory | None = None
) -> ParameterExtractorNode:
    graph_config = {
        "edges": [
            {
                "id": "start-source-next-target",
                "source": "start",
                "target": "llm",
            },
        ],
        "nodes": [{"data": {"type": "start", "title": "Start"}, "id": "start"}, config],
    }

    init_params = build_test_graph_init_params(
        workflow_id="1",
        graph_config=graph_config,
        tenant_id="1",
        app_id="1",
        user_id="1",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
    )

    # construct variable pool
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(
            user_id="aaa", files=[], query="what's the weather in SF", conversation_id="abababa"
        ),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )
    variable_pool.add(["a", "args1"], 1)
    variable_pool.add(["a", "args2"], 2)

    graph_runtime_state = RuntimeState(
        workflow_id="test-workflow", variable_pool=variable_pool, start_at=time.perf_counter()
    )

    run_context = resolve_dify_run_context(init_params.run_context)
    node = ParameterExtractorNode(
        node_id=str(uuid.uuid4()),
        data=ParameterExtractorNodeData.model_validate(config["data"]),
        init_params=init_params,
        runtime_state=graph_runtime_state,
        credentials_provider=DifyCredentialsProvider(run_context=run_context),
        model_factory=DifyModelFactory(run_context=run_context),
        model_instance=DifyPreparedLLM(make_model_instance(provider="openai", model="gpt-3.5-turbo")),
        memory=memory,
        prompt_message_serializer=DifyPromptMessageSerializer(),
    )
    return node


def _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db.session, "close", MagicMock())


class TestParameterExtractorExecutionBehaviorCases:
    @staticmethod
    @pytest.mark.usefixtures("setup_model_mock")
    def test_function_calling_parameter_extractor(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test function calling for parameter extractor.
        """
        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo",
                        "mode": "chat",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "instruction": "",
                    "reasoning_mode": "function_call",
                    "memory": None,
                },
            }
        )

        node._model_instance = get_mocked_fetch_model_instance(
            provider="langgenius/openai/openai",
            model="gpt-3.5-turbo",
            mode="chat",
            credentials={"openai_api_key": os.environ.get("OPENAI_API_KEY")},
        )()
        _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch)

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs is not None
        assert result.outputs.get("location") == "kawaii"
        assert result.outputs.get("__reason") is None

    @staticmethod
    @pytest.mark.usefixtures("setup_model_mock")
    def test_instructions(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test chat parameter extractor.
        """
        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo",
                        "mode": "chat",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "function_call",
                    "instruction": "{{#sys.query#}}",
                    "memory": None,
                },
            },
        )

        node._model_instance = get_mocked_fetch_model_instance(
            provider="langgenius/openai/openai",
            model="gpt-3.5-turbo",
            mode="chat",
            credentials={"openai_api_key": os.environ.get("OPENAI_API_KEY")},
        )()
        _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch)

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs is not None
        assert result.outputs.get("location") == "kawaii"
        assert result.outputs.get("__reason") is None

        process_data = result.process_data

        assert process_data is not None
        process_data.get("prompts")

        for prompt in process_data.get("prompts", []):
            if prompt.get("role") == "system":
                assert "what's the weather in SF" in prompt.get("text")

    @staticmethod
    @pytest.mark.usefixtures("setup_model_mock")
    def test_chat_parameter_extractor(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test chat parameter extractor.
        """
        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo",
                        "mode": "chat",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "prompt",
                    "instruction": "",
                    "memory": None,
                },
            },
        )

        node._model_instance = get_mocked_fetch_model_instance(
            provider="langgenius/openai/openai",
            model="gpt-3.5-turbo",
            mode="chat",
            credentials={"openai_api_key": os.environ.get("OPENAI_API_KEY")},
        )()
        _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch)

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs is not None
        assert result.outputs.get("location") == ""
        assert (
            result.outputs.get("__reason")
            == "Failed to extract result from function call or text response, using empty result."
        )
        assert result.process_data is not None
        prompts = result.process_data.get("prompts", [])

        for prompt in prompts:
            if prompt.get("role") == "user":
                if "<structure>" in prompt.get("text"):
                    assert '<structure>\n{"type": "object"' in prompt.get("text")

    @staticmethod
    @pytest.mark.usefixtures("setup_model_mock")
    def test_completion_parameter_extractor(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test completion parameter extractor.
        """
        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo-instruct",
                        "mode": "completion",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "prompt",
                    "instruction": "{{#sys.query#}}",
                    "memory": None,
                },
            },
        )

        node._model_instance = get_mocked_fetch_model_instance(
            provider="langgenius/openai/openai",
            model="gpt-3.5-turbo-instruct",
            mode="completion",
            credentials={"openai_api_key": os.environ.get("OPENAI_API_KEY")},
        )()
        _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch)

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs is not None
        assert result.outputs.get("location") == ""
        assert (
            result.outputs.get("__reason")
            == "Failed to extract result from function call or text response, using empty result."
        )
        assert result.process_data is not None
        assert len(result.process_data.get("prompts", [])) == 1
        assert "SF" in result.process_data.get("prompts", [])[0].get("text")

    @staticmethod
    def test_extract_json_response() -> None:
        """
        Test extract json response.
        """

        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo-instruct",
                        "mode": "completion",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "prompt",
                    "instruction": "{{#sys.query#}}",
                    "memory": None,
                },
            },
        )

        result = node._extract_complete_json_response("""
            uwu{ovo}
            {
                "location": "kawaii"
            }
            hello world.
        """)

        assert result is not None
        assert result["location"] == "kawaii"

    @staticmethod
    def test_extract_json_from_tool_call() -> None:
        """
        Test extract json response.
        """

        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo-instruct",
                        "mode": "completion",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "prompt",
                    "instruction": "{{#sys.query#}}",
                    "memory": None,
                },
            },
        )

        result = node._extract_json_from_tool_call(
            _parameter_extractor_execution_behavior_AssistantPromptMessage.ToolCall(
                id="llm",
                type="parameter-extractor",
                function=_parameter_extractor_execution_behavior_AssistantPromptMessage.ToolCall.ToolCallFunction(
                    name="foo", arguments="""{"location":"kawaii"}{"location": 1}"""
                ),
            )
        )

        assert result is not None
        assert result["location"] == "kawaii"

    @staticmethod
    @pytest.mark.usefixtures("setup_model_mock")
    def test_chat_parameter_extractor_with_memory(monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test chat parameter extractor with memory.
        """
        node = init_parameter_extractor_node(
            config={
                "id": "llm",
                "data": {
                    "title": "123",
                    "type": "parameter-extractor",
                    "model": {
                        "provider": "langgenius/openai/openai",
                        "name": "gpt-3.5-turbo",
                        "mode": "chat",
                        "completion_params": {},
                    },
                    "query": ["sys", "query"],
                    "parameters": [{"name": "location", "type": "string", "description": "location", "required": True}],
                    "reasoning_mode": "prompt",
                    "instruction": "",
                    "memory": {"window": {"enabled": True, "size": 50}},
                },
            },
            memory=get_mocked_fetch_memory("customized memory")(),
        )

        node._model_instance = get_mocked_fetch_model_instance(
            provider="langgenius/openai/openai",
            model="gpt-3.5-turbo",
            mode="chat",
            credentials={"openai_api_key": os.environ.get("OPENAI_API_KEY")},
        )()
        _parameter_extractor_execution_behavior_mock_db_session_close(monkeypatch)

        result = node._run()

        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.outputs is not None
        assert result.outputs.get("location") == ""
        assert (
            result.outputs.get("__reason")
            == "Failed to extract result from function call or text response, using empty result."
        )
        assert result.process_data is not None
        prompts = result.process_data.get("prompts", [])

        latest_role = None
        for prompt in prompts:
            if prompt.get("role") == "user":
                if "<structure>" in prompt.get("text"):
                    assert '<structure>\n{"type": "object"' in prompt.get("text")
            elif prompt.get("role") == "system":
                assert "customized memory" in prompt.get("text")

            if latest_role is not None:
                assert latest_role != prompt.get("role")

            if prompt.get("role") in {"user", "assistant"}:
                latest_role = prompt.get("role")


"""Unit coverage for tool-node invocation with the tool boundary patched."""


def init_tool_node(config: dict[str, object]) -> ToolNode:
    graph_config = {
        "edges": [
            {
                "id": "start-source-next-target",
                "source": "start",
                "target": "1",
            },
        ],
        "nodes": [{"data": {"type": "start", "title": "Start"}, "id": "start"}, config],
    }

    init_params = build_test_graph_init_params(
        workflow_id="1",
        graph_config=graph_config,
        tenant_id="1",
        app_id="1",
        user_id="1",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
    )

    # construct variable pool
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(user_id="aaa", files=[]),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )

    graph_runtime_state = RuntimeState(
        workflow_id="test-workflow", variable_pool=variable_pool, start_at=time.perf_counter()
    )

    # Create node factory
    node_factory = DifyNodeFactory(
        init_params=init_params,
        runtime_state=graph_runtime_state,
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=_knowledge_index_files(),
    )

    Graph.init(graph_config=graph_config, node_factory=node_factory, root_node_id="start")

    tool_file_manager = DifyToolFileManager(init_params.run_context)

    node = ToolNode(
        node_id=str(uuid.uuid4()),
        data=ToolNodeData.model_validate(config["data"]),
        init_params=init_params,
        runtime_state=graph_runtime_state,
        tool_file_manager=tool_file_manager,
        runtime=DifyToolNodeRuntime(
            init_params.run_context,
            knowledge_retrieval=make_knowledge_retriever(),
        ),
    )
    node.bind_execution_id(str(uuid.uuid4()))
    return node


class TestToolNodeInvocationBehaviorCases:
    @staticmethod
    def test_tool_variable_invoke() -> None:
        node = init_tool_node(
            config={
                "id": "1",
                "data": {
                    "type": "tool",
                    "title": "a",
                    "desc": "a",
                    "provider_id": "time",
                    "provider_type": "builtin",
                    "provider_name": "time",
                    "tool_name": "current_time",
                    "tool_label": "current_time",
                    "tool_configurations": {},
                    "tool_parameters": {},
                },
            }
        )

        with patch.object(
            ToolParameterConfigurationManager,
            "decrypt_tool_parameters",
            return_value={"format": "%Y-%m-%d %H:%M:%S"},
        ):
            node.runtime_state.variable_pool.add(["1", "args1"], "1+1")

            # execute node
            result = node._run()
            for item in result:
                if isinstance(item, StreamCompletedEvent):
                    assert item.node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED
                    assert item.node_run_result.outputs is not None
                    assert item.node_run_result.outputs.get("text") is not None

    @staticmethod
    def test_tool_mixed_invoke() -> None:
        node = init_tool_node(
            config={
                "id": "1",
                "data": {
                    "type": "tool",
                    "title": "a",
                    "desc": "a",
                    "provider_id": "time",
                    "provider_type": "builtin",
                    "provider_name": "time",
                    "tool_name": "current_time",
                    "tool_label": "current_time",
                    "tool_configurations": {
                        "format": "%Y-%m-%d %H:%M:%S",
                    },
                    "tool_parameters": {},
                },
            }
        )

        with patch.object(
            ToolParameterConfigurationManager,
            "decrypt_tool_parameters",
            return_value={"format": "%Y-%m-%d %H:%M:%S"},
        ):
            # execute node
            result = node._run()
            for item in result:
                if isinstance(item, StreamCompletedEvent):
                    assert item.node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED
                    assert item.node_run_result.outputs is not None
                    assert item.node_run_result.outputs.get("text") is not None


def _build_tool_node_data(*, credential_source: str = "workspace") -> ToolNodeData:
    return ToolNodeData.model_validate(
        {
            "type": "tool",
            "title": "Tool",
            "provider_id": "provider",
            "provider_type": ToolProviderType.BUILT_IN,
            "provider_name": "provider",
            "tool_name": "lookup",
            "tool_label": "Lookup",
            "credential_source": credential_source,
            "tool_configurations": {},
            "tool_parameters": {},
        }
    )


class TestToolNodeRuntimeCases:
    @staticmethod
    @pytest.fixture
    def runtime(sqlite_engine: Engine) -> DifyToolNodeRuntime:
        init_params = build_test_graph_init_params(
            workflow_id="workflow-id",
            graph_config={"nodes": [], "edges": []},
            tenant_id="tenant-id",
            app_id="app-id",
            user_id="user-id",
            user_from="account",
            invoke_from="debugger",
            call_depth=0,
        )
        session_maker = sessionmaker(sqlite_engine, expire_on_commit=False)
        return DifyToolNodeRuntime(
            init_params.run_context,
            knowledge_retrieval=make_knowledge_retriever(),
            session_maker=session_maker,
        )

    @staticmethod
    @pytest.mark.parametrize("failure", [ToolRuntimeResolutionError("unavailable"), ValueError("invalid provider")])
    def test_workspace_runtime_preserves_domain_errors_and_translates_other_failures(
        runtime: DifyToolNodeRuntime, failure: Exception
    ) -> None:
        with patch.object(ToolManager, "get_workflow_tool_runtime", side_effect=failure):
            with pytest.raises(ToolRuntimeResolutionError) as caught:
                runtime.get_runtime(node_id="node-id", node_data=_build_tool_node_data(), variable_pool=None)

        if isinstance(failure, ToolRuntimeResolutionError):
            assert caught.value is failure
        else:
            assert caught.value.__cause__ is failure
            assert str(caught.value) == str(failure)

    @staticmethod
    @pytest.mark.parametrize("source", ["end_user", "reuse_node"])
    def test_non_workspace_runtime_uses_the_bound_graph_and_does_not_fall_back(source: str) -> None:
        from core.tools.__base.tool_runtime import ToolRuntime
        from core.tools.builtin_tool.providers.time.tools.current_time import CurrentTimeTool
        from core.tools.entities.common_entities import I18nObject
        from core.tools.entities.tool_entities import ToolEntity, ToolIdentity
        from extensions.application_services import end_user_connections

        run_context = resolve_dify_run_context(_build_run_context(invoke_from=InvokeFrom.WEB_APP))
        node_data = _build_tool_node_data(credential_source=source)
        edges: list[object] = []
        graph = {"nodes": [{"id": "tool-node", "data": node_data.model_dump()}], "edges": edges}
        runtime = DifyToolNodeRuntime(
            run_context, graph=graph, workflow_id="workflow-id", knowledge_retrieval=make_knowledge_retriever()
        )
        tool = CurrentTimeTool(
            provider=node_data.provider_id,
            entity=ToolEntity(
                identity=ToolIdentity(
                    author="test",
                    name=node_data.tool_name,
                    label=I18nObject(en_US="Lookup"),
                    provider=node_data.provider_id,
                ),
                parameters=[],
                description=None,
                has_runtime_parameters=False,
            ),
            runtime=ToolRuntime(tenant_id=run_context.tenant_id, invoke_from=run_context.invoke_from),
        )

        with (
            patch.object(end_user_connections, "get_tool_runtime", return_value=tool) as resolve,
            patch.object(ToolManager, "get_workflow_tool_runtime") as resolve_workspace,
        ):
            handle = runtime.get_runtime(node_id="tool-node", node_data=node_data, variable_pool=None)

        resolve.assert_called_once()
        supplied = resolve.call_args.kwargs
        assert supplied["workflow_id"] == "workflow-id"
        assert supplied["node_id"] == "tool-node"
        assert supplied["run_context"] is run_context
        assert supplied["graph"] == graph
        assert supplied["spec"].provider_id == node_data.provider_id
        assert supplied["spec"].tool_name == node_data.tool_name
        assert _tool_binding(handle).tool is tool
        assert tool.runtime.dify_run_context is run_context
        resolve_workspace.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize(
        ("source", "graph", "workflow_id"),
        [("end_user", None, "workflow-id"), ("reuse_node", {"nodes": []}, None), ("invalid", {}, "workflow-id")],
    )
    def test_non_workspace_runtime_rejects_missing_graph_or_invalid_source(
        source: str, graph: dict[str, object] | None, workflow_id: str | None
    ) -> None:
        from extensions.application_services import end_user_connections

        runtime = DifyToolNodeRuntime(
            _build_run_context(), graph=graph, workflow_id=workflow_id, knowledge_retrieval=make_knowledge_retriever()
        )
        with (
            patch.object(end_user_connections, "get_tool_runtime") as resolve,
            patch.object(ToolManager, "get_workflow_tool_runtime") as resolve_workspace,
            pytest.raises(ToolRuntimeResolutionError, match="requires its execution graph"),
        ):
            runtime.get_runtime(
                node_id="tool-node", node_data=_build_tool_node_data(credential_source=source), variable_pool=None
            )
        resolve.assert_not_called()
        resolve_workspace.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("app_type", [None, CreditUsageAppType.CHATFLOW, CreditUsageAppType.WORKFLOW])
    def test_invoke_creates_callback_and_converts_messages(
        runtime: DifyToolNodeRuntime, app_type: CreditUsageAppType | None
    ) -> None:
        runtime._run_context.app_type = app_type
        previous_metadata = get_credit_usage_metadata()
        core_message = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.LINK,
            message=ToolInvokeMessage.TextMessage(text="https://dify.ai"),
            meta=None,
        )
        variable_pool: VariablePool = build_test_variable_pool(
            variables=build_system_variables(conversation_id="conversation-id")
        )
        workflow_tool = MagicMock()

        def tool_messages() -> Generator[ToolInvokeMessage]:
            metadata = get_credit_usage_metadata()
            assert metadata is not None
            assert metadata["app_id"] == "app-id"
            assert metadata.get("app_type") == app_type
            yield core_message

        with (
            patch.object(ToolManager, "get_workflow_tool_runtime", return_value=workflow_tool),
            patch.object(ToolEngine, "generic_invoke", return_value=tool_messages()) as generic_invoke_mock,
            patch.object(
                ToolFileMessageTransformer,
                "transform_tool_invoke_messages",
                side_effect=lambda *, messages, **_: messages,
            ) as transform_tool_messages,
        ):
            tool_runtime = runtime.get_runtime(
                node_id="node-id",
                node_data=_build_tool_node_data(),
                variable_pool=variable_pool,
            )
            messages = list(
                runtime.invoke(
                    tool_runtime=tool_runtime,
                    tool_parameters={},
                    workflow_call_depth=0,
                    provider_name="provider",
                )
            )

        assert get_credit_usage_metadata() is previous_metadata
        assert not hasattr(tool_runtime, "conversation_id")
        assert len(messages) == 1
        graph_message = messages[0]
        assert graph_message.type == ToolRuntimeMessage.MessageType.LINK
        assert isinstance(graph_message.message, ToolRuntimeMessage.TextMessage)
        assert graph_message.message.text == "https://dify.ai"

        callback = generic_invoke_mock.call_args.kwargs["workflow_tool_callback"]
        assert isinstance(callback, DifyWorkflowCallbackHandler)
        assert generic_invoke_mock.call_args.kwargs["session"] is not None
        assert generic_invoke_mock.call_args.kwargs["conversation_id"] == "conversation-id"

        transform_kwargs = transform_tool_messages.call_args.kwargs
        assert transform_kwargs["conversation_id"] == "conversation-id"

    @staticmethod
    def test_invoke_maps_plugin_errors_to_graph_errors(runtime: DifyToolNodeRuntime) -> None:
        invoke_error = PluginInvokeError('{"error_type":"RateLimit","message":"too many"}')

        with patch.object(ToolEngine, "generic_invoke", side_effect=invoke_error):
            with pytest.raises(ToolRuntimeInvocationError, match="An error occurred in the provider"):
                list(
                    runtime.invoke(
                        tool_runtime=ToolRuntimeHandle(raw=MagicMock()),
                        tool_parameters={},
                        workflow_call_depth=0,
                        provider_name="provider",
                    )
                )

    @staticmethod
    def test_get_usage_normalizes_dict_payload(runtime: DifyToolNodeRuntime) -> None:
        usage_payload = LLMUsage.empty_usage().model_dump()
        usage_payload["total_tokens"] = 42

        usage = runtime.get_usage(
            tool_runtime=ToolRuntimeHandle(raw=SimpleNamespace(latest_usage=usage_payload)),
        )

        assert usage.total_tokens == 42

    @staticmethod
    def test_get_runtime_converts_graph_provider_type_for_tool_manager(runtime: DifyToolNodeRuntime) -> None:
        node_data = _build_tool_node_data()

        with patch.object(ToolManager, "get_workflow_tool_runtime", return_value=MagicMock()) as runtime_mock:
            tool_runtime = runtime.get_runtime(node_id="node-id", node_data=node_data, variable_pool=None)

        assert not hasattr(tool_runtime, "conversation_id")
        workflow_tool = runtime_mock.call_args.args[3]
        assert workflow_tool.provider_type == CoreToolProviderType.BUILT_IN

    @staticmethod
    def test_get_runtime_stores_parent_trace_context_for_workflow_tools(
        runtime: DifyToolNodeRuntime,
    ) -> None:
        variable_pool: VariablePool = build_test_variable_pool(
            variables=build_system_variables(
                conversation_id="conversation-id",
                workflow_execution_id="workflow-run-id",
            )
        )
        workflow_runtime = _build_tool()
        node_data = ToolNodeData.model_validate(
            {
                "type": "tool",
                "title": "Tool",
                "provider_id": "provider",
                "provider_type": ToolProviderType.WORKFLOW,
                "provider_name": "provider",
                "tool_name": "lookup",
                "tool_label": "Lookup",
                "tool_configurations": {},
                "tool_parameters": {},
            }
        )

        with patch.object(ToolManager, "get_workflow_tool_runtime", return_value=workflow_runtime):
            tool_runtime = runtime.get_runtime(
                node_id="node-id",
                node_data=node_data,
                variable_pool=variable_pool,
                node_execution_id="node-execution-id",
            )

        binding = _tool_binding(tool_runtime)
        assert binding.parent_trace_context is not None
        assert binding.parent_trace_context.model_dump() == {
            "parent_workflow_run_id": "workflow-run-id",
            "parent_node_execution_id": "node-execution-id",
        }
        assert workflow_runtime.runtime.runtime_parameters == {}

    @staticmethod
    def test_get_runtime_stores_trace_session_id_for_workflow_tools(
        runtime: DifyToolNodeRuntime,
    ) -> None:
        variable_pool: VariablePool = build_test_variable_pool(
            variables=build_system_variables(
                conversation_id="conversation-id",
                workflow_execution_id="workflow-run-id",
            )
        )
        workflow_runtime = _build_tool()
        runtime._run_context.trace_session_id = "session-1"
        node_data = ToolNodeData.model_validate(
            {
                "type": "tool",
                "title": "Tool",
                "provider_id": "provider",
                "provider_type": ToolProviderType.WORKFLOW,
                "provider_name": "provider",
                "tool_name": "lookup",
                "tool_label": "Lookup",
                "tool_configurations": {},
                "tool_parameters": {},
            }
        )

        with patch.object(ToolManager, "get_workflow_tool_runtime", return_value=workflow_runtime):
            tool_runtime = runtime.get_runtime(
                node_id="node-id",
                node_data=node_data,
                variable_pool=variable_pool,
                node_execution_id="node-execution-id",
            )

        binding = _tool_binding(tool_runtime)
        assert binding.trace_session_id == "session-1"
        assert workflow_runtime.runtime.runtime_parameters == {}

    @staticmethod
    def test_get_runtime_leaves_non_workflow_tool_runtime_parameters_unchanged(
        runtime: DifyToolNodeRuntime,
    ) -> None:
        variable_pool: VariablePool = build_test_variable_pool(
            variables=build_system_variables(
                conversation_id="conversation-id",
                workflow_execution_id="workflow-run-id",
            )
        )
        builtin_runtime = _build_tool()

        with patch.object(ToolManager, "get_workflow_tool_runtime", return_value=builtin_runtime):
            runtime.get_runtime(
                node_id="node-id",
                node_data=_build_tool_node_data(),
                variable_pool=variable_pool,
                node_execution_id="node-execution-id",
            )

        assert builtin_runtime.runtime.runtime_parameters == {}

    @staticmethod
    def test_get_runtime_parameters_reads_required_flags(runtime: DifyToolNodeRuntime) -> None:
        tool_runtime = ToolRuntimeHandle(
            raw=SimpleNamespace(
                get_merged_runtime_parameters=MagicMock(
                    return_value=[
                        SimpleNamespace(name="city", required=True),
                        SimpleNamespace(name="country", required=False),
                    ]
                )
            )
        )

        parameters = runtime.get_runtime_parameters(tool_runtime=tool_runtime)

        assert [(parameter.name, parameter.required) for parameter in parameters] == [
            ("city", True),
            ("country", False),
        ]

    @staticmethod
    def test_get_usage_returns_empty_usage_when_tool_has_no_usage(runtime: DifyToolNodeRuntime) -> None:
        usage = runtime.get_usage(tool_runtime=ToolRuntimeHandle(raw=SimpleNamespace(latest_usage=None)))

        assert usage == LLMUsage.empty_usage()

    @staticmethod
    @pytest.mark.parametrize(
        ("payload", "expected_type"),
        [
            (
                ToolInvokeMessage.JsonMessage(json_object={"ok": True}, suppress_output=True),
                ToolRuntimeMessage.JsonMessage,
            ),
            (ToolInvokeMessage.BlobMessage(blob=b"bytes"), ToolRuntimeMessage.BlobMessage),
            (
                ToolInvokeMessage.BlobChunkMessage(
                    id="blob-id",
                    sequence=1,
                    total_length=5,
                    blob=b"hello",
                    end=True,
                ),
                ToolRuntimeMessage.BlobChunkMessage,
            ),
            (ToolInvokeMessage.FileMessage(file_marker="marker"), ToolRuntimeMessage.FileMessage),
            (
                ToolInvokeMessage.VariableMessage(variable_name="city", variable_value="Tokyo", stream=True),
                ToolRuntimeMessage.VariableMessage,
            ),
            (
                ToolInvokeMessage.LogMessage(
                    id="log-id",
                    label="lookup",
                    status=ToolInvokeMessage.LogMessage.LogStatus.SUCCESS,
                    data={"count": 1},
                    metadata={"source": "tool"},
                ),
                ToolRuntimeMessage.LogMessage,
            ),
        ],
    )
    def test_convert_message_payload_supports_runtime_message_types(
        runtime: DifyToolNodeRuntime,
        payload: _ToolMessagePayload,
        expected_type: type[object],
    ) -> None:
        message = runtime._convert_message_payload(payload)

        assert isinstance(message, expected_type)

    @staticmethod
    def test_convert_message_payload_passes_through_absent_payload(runtime: DifyToolNodeRuntime) -> None:
        assert runtime._convert_message_payload(None) is None

    @staticmethod
    def test_resolve_provider_icons_prefers_builtin_tool_icons(runtime: DifyToolNodeRuntime) -> None:
        plugin = SimpleNamespace(
            plugin_id="langgenius/tools",
            name="search",
            declaration=SimpleNamespace(icon={"plugin": "icon"}),
        )
        builtin_tool = SimpleNamespace(
            name="langgenius/tools/search",
            icon={"builtin": "icon"},
            icon_dark={"builtin": "dark"},
        )

        with (
            patch("core.workflow.node_runtime.PluginInstaller") as installer_cls,
            patch(
                "core.workflow.node_runtime.BuiltinToolManageService.list_builtin_tools", return_value=[builtin_tool]
            ),
        ):
            installer_cls.return_value.list_plugins.return_value = [plugin]

            icon, icon_dark = runtime.resolve_provider_icons(provider_name="langgenius/tools/search")

        assert icon == {"builtin": "icon"}
        assert icon_dark == {"builtin": "dark"}

    @staticmethod
    def test_resolve_provider_icons_returns_default_when_provider_is_unknown(runtime: DifyToolNodeRuntime) -> None:
        with (
            patch("core.workflow.node_runtime.PluginInstaller") as installer_cls,
            patch("core.workflow.node_runtime.BuiltinToolManageService.list_builtin_tools", return_value=[]),
        ):
            installer_cls.return_value.list_plugins.return_value = list[object]()

            icon, icon_dark = runtime.resolve_provider_icons(provider_name="unknown", default_icon="fallback")

        assert icon == "fallback"
        assert icon_dark is None

    @staticmethod
    @pytest.mark.parametrize(
        ("exc", "message"),
        [
            (PluginDaemonClientSideError("bad request"), "Failed to invoke tool, error: bad request"),
            (ToolInvokeError("broken"), "Failed to invoke tool provider: broken"),
            (RuntimeError("unexpected"), "unexpected"),
        ],
    )
    def test_map_invocation_exception_normalizes_runtime_errors(
        runtime: DifyToolNodeRuntime,
        exc: Exception,
        message: str,
    ) -> None:
        error = runtime._map_invocation_exception(exc, provider_name="provider")

        assert isinstance(error, ToolRuntimeInvocationError)
        assert str(error) == message


def _persist_attachment(
    session: Session,
    *,
    segment_id: str,
    upload_file_id: str,
    upload_file_tenant_id: str = "tenant-id",
) -> UploadFile:
    """Persist an attachment binding for the test tenant and its referenced upload file."""

    upload_file = UploadFile(
        tenant_id=upload_file_tenant_id,
        storage_type=StorageType.LOCAL,
        key="storage-key",
        name="diagram.png",
        size=128,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user-id",
        created_at=datetime.now(UTC).replace(tzinfo=None),
        used=False,
        source_url="https://example.com/diagram.png",
    )
    upload_file.id = upload_file_id
    session.add_all(
        [
            upload_file,
            SegmentAttachmentBinding(
                tenant_id="tenant-id",
                dataset_id="dataset-id",
                document_id="document-id",
                segment_id=segment_id,
                attachment_id=upload_file_id,
            ),
        ]
    )
    session.commit()
    return upload_file


def _build_model_schema(*, features: list[ModelFeature] | None = None) -> AIModelEntity:
    return AIModelEntity(
        model="gpt-4o-mini",
        label=I18nObject(en_US="GPT-4o mini"),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
        features=features,
    )


type _ToolMessagePayload = (
    ToolInvokeMessage.BlobChunkMessage
    | ToolInvokeMessage.BlobMessage
    | ToolInvokeMessage.FileMessage
    | ToolInvokeMessage.JsonMessage
    | ToolInvokeMessage.LogMessage
    | ToolInvokeMessage.RetrieverResourceMessage
    | ToolInvokeMessage.TextMessage
    | ToolInvokeMessage.VariableMessage
    | None
)


class _ModelTypeInstanceStub(LargeLanguageModel):
    """Real ``LargeLanguageModel`` carrying a mock schema lookup.

    ``AIModel.model_runtime`` is declared as ``RuntimeT`` (never optional), so the stub has to
    supply a real ``LLMModelRuntime`` implementation when the test does not inject a fake one.
    """

    get_model_schema: Mock

    def __init__(
        self,
        *,
        model_schema: AIModelEntity | None,
        model_runtime: LLMModelRuntime | None = None,
    ) -> None:
        self.model_runtime = (
            model_runtime if model_runtime is not None else create_plugin_model_runtime(tenant_id="test-tenant-id")
        )
        self.get_model_schema = Mock(return_value=model_schema)


class _ModelInstanceStub(ModelInstance):
    """Real ``ModelInstance`` whose provider calls are replaced by mocks.

    Production code type-checks ``model_instance`` as ``ModelInstance`` and ``DifyPreparedPollingLLM``
    inspects it for quota support, so the stub is a genuine instance rather than a look-alike object.
    """

    get_llm_num_tokens: Mock
    invoke_llm: Mock

    @property
    @override
    def moderation(self) -> None:
        return None

    def __init__(
        self,
        *,
        model_schema: AIModelEntity | None,
        model_runtime: LLMModelRuntime | None = None,
        invoke_llm_result: LLMResult = sentinel.result,
        get_llm_num_tokens_result: int = 32,
    ) -> None:
        config = make_model_config(provider="langgenius/openai/openai", model="gpt-4o-mini", mode="chat")
        super().__init__(
            provider_model_bundle=config.provider_model_bundle,
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
        )
        self.parameters = {"temperature": 0.2}
        self.stop = ("stop",)
        self.model_type_instance = _ModelTypeInstanceStub(
            model_schema=model_schema,
            model_runtime=model_runtime,
        )
        self.get_llm_num_tokens = Mock(return_value=get_llm_num_tokens_result)
        self.invoke_llm = Mock(return_value=invoke_llm_result)


class _QuotaManagedModelInstanceStub(_ModelInstanceStub, QuotaManagedModelInstance):
    reserve_quota: Mock

    def __init__(
        self,
        *,
        model_schema: AIModelEntity | None,
        model_runtime: LLMModelRuntime | None = None,
        invoke_llm_result: LLMResult = sentinel.result,
        get_llm_num_tokens_result: int = 32,
    ) -> None:
        super().__init__(
            model_schema=model_schema,
            model_runtime=model_runtime,
            invoke_llm_result=invoke_llm_result,
            get_llm_num_tokens_result=get_llm_num_tokens_result,
        )
        self.reserve_quota = Mock()


def _tool_binding(handle: ToolRuntimeHandle) -> _WorkflowToolRuntimeBinding:
    """Narrow the opaque graph handle to the workflow-private binding it carries."""
    binding = handle.raw
    assert isinstance(binding, _WorkflowToolRuntimeBinding)
    return binding


def _build_tool() -> Tool:
    """Build the real ``CurrentTimeTool`` production code resolves for a built-in tool node."""
    entity = ToolEntity(
        identity=ToolIdentity(
            author="author",
            name="tool",
            label=CoreI18nObject(en_US="Tool"),
            provider="provider",
        )
    )
    runtime = ToolRuntime(tenant_id="tenant-id")
    return CurrentTimeTool(provider="time", entity=entity, runtime=runtime)


def _build_run_context(*, invoke_from: InvokeFrom | str = InvokeFrom.DEBUGGER) -> dict[str, object]:
    return build_test_run_context(
        tenant_id="tenant-id",
        app_id="app-id",
        user_id="user-id",
        user_from=UserFrom.ACCOUNT,
        invoke_from=invoke_from,
    )


def _build_email_method(*, debug_mode: bool = False) -> EmailDeliveryMethod:
    return EmailDeliveryMethod(
        enabled=True,
        config=EmailDeliveryConfig(
            recipients=EmailRecipients(include_bound_group=True, items=[]),
            subject="Subject",
            body="Visit {{#url#}}",
            debug_mode=debug_mode,
        ),
    )


class TestNodeRuntimeCases:
    @staticmethod
    @pytest.fixture
    def attachment_session(sqlite_engine: Engine) -> Iterator[Session]:
        """Provide real attachment and upload-file persistence to node runtime tests."""

        attachment_table = SegmentAttachmentBinding.__table__
        upload_file_table = UploadFile.__table__
        assert isinstance(attachment_table, Table)
        assert isinstance(upload_file_table, Table)
        TypeBase.metadata.create_all(sqlite_engine, tables=[attachment_table, upload_file_table])
        with Session(sqlite_engine, expire_on_commit=False) as session:
            yield session

    @staticmethod
    def test_resolve_dify_run_context_accepts_mapping_payload() -> None:
        run_context = resolve_dify_run_context(_build_run_context())

        assert run_context.tenant_id == "tenant-id"
        assert run_context.invoke_from == InvokeFrom.DEBUGGER

    @staticmethod
    def test_resolve_dify_run_context_requires_reserved_key() -> None:
        with pytest.raises(ValueError, match=DIFY_RUN_CONTEXT_KEY):
            resolve_dify_run_context({})

    @staticmethod
    def test_apply_dify_debug_email_recipient_rewrites_debug_target() -> None:
        method = _build_email_method(debug_mode=True)

        updated = apply_dify_debug_email_recipient(method, enabled=True, actor_id="actor-id")

        assert isinstance(updated, EmailDeliveryMethod)
        assert updated.config.recipients.include_bound_group is False
        assert len(updated.config.recipients.items) == 1
        recipient = updated.config.recipients.items[0]
        assert isinstance(recipient, BoundRecipient)
        assert recipient.reference_id == "actor-id"

    @staticmethod
    @pytest.mark.parametrize(
        ("enabled", "method"),
        [
            (False, _build_email_method(debug_mode=True)),
            (True, _build_email_method(debug_mode=False)),
            (True, WebAppDeliveryMethod(enabled=True, config=_WebAppDeliveryConfig())),
        ],
    )
    def test_apply_dify_debug_email_recipient_noops_when_override_is_not_needed(
        enabled: bool,
        method: EmailDeliveryMethod | WebAppDeliveryMethod,
    ) -> None:
        assert apply_dify_debug_email_recipient(method, enabled=enabled, actor_id="actor-id") is method

    @staticmethod
    def test_dify_file_reference_factory_passes_tenant_id(monkeypatch: pytest.MonkeyPatch) -> None:
        build_from_mapping = MagicMock(return_value=sentinel.file)
        monkeypatch.setattr(node_runtime.file_factory, "build_from_mapping", build_from_mapping)

        factory = DifyFileReferenceFactory(_build_run_context())

        result = factory.build_from_mapping(mapping={"id": "upload-file"})

        assert result is sentinel.file
        build_from_mapping.assert_called_once_with(
            mapping={"id": "upload-file"},
            tenant_id="tenant-id",
            access_controller=node_runtime._file_access_controller,
        )

    @staticmethod
    def test_dify_prepared_llm_wraps_model_instance_calls() -> None:
        model_schema = _build_model_schema()
        model_instance = _ModelInstanceStub(model_schema=model_schema)
        model_type_instance = model_instance.model_type_instance
        prepared = DifyPreparedLLM(model_instance, request_metadata={"app_id": "app-id"})

        assert prepared.provider == "langgenius/openai/openai"
        assert prepared.model_name == "gpt-4o-mini"
        assert prepared.parameters == {"temperature": 0.2}
        assert prepared.stop == ("stop",)
        assert prepared.get_model_schema() == model_schema
        assert prepared.get_llm_num_tokens([]) == 32
        assert (
            prepared.invoke_llm(
                prompt_messages=[],
                model_parameters={"temperature": 0.1},
                tools=None,
                stop=None,
                stream=False,
            )
            is sentinel.result
        )

        assert isinstance(model_type_instance.get_model_schema, Mock)
        model_type_instance.get_model_schema.assert_called_once_with("gpt-4o-mini", {"api_key": "secret"})
        model_instance.invoke_llm.assert_called_once_with(
            prompt_messages=[],
            model_parameters={"temperature": 0.1},
            tools=[],
            stop=[],
            stream=False,
            request_metadata={"app_id": "app-id"},
        )

    @staticmethod
    def test_dify_prepared_llm_requires_model_schema() -> None:
        model_instance = _ModelInstanceStub(model_schema=None)
        model_instance.credentials = {}
        prepared = DifyPreparedLLM(model_instance)

        with pytest.raises(ValueError, match="Model schema not found"):
            prepared.get_model_schema()

    @staticmethod
    def test_dify_prepared_llm_delegates_structured_output_helper(monkeypatch: pytest.MonkeyPatch) -> None:
        model_instance = _ModelInstanceStub(model_schema=_build_model_schema())
        prepared = DifyPreparedLLM(model_instance, request_metadata={"created_by": "workflow"})
        invoke_structured = MagicMock(return_value=sentinel.structured)
        monkeypatch.setattr(node_runtime, "invoke_llm_with_structured_output", invoke_structured)

        result = prepared.invoke_llm_with_structured_output(
            prompt_messages=[],
            json_schema={"type": "object"},
            model_parameters={"temperature": 0.2},
            stop=("done",),
            stream=True,
        )

        assert result is sentinel.structured
        invoke_structured.assert_called_once_with(
            provider="langgenius/openai/openai",
            model_schema=prepared.get_model_schema(),
            model_instance=model_instance,
            prompt_messages=[],
            json_schema={"type": "object"},
            model_parameters={"temperature": 0.2},
            stop=["done"],
            stream=True,
            request_metadata={"created_by": "workflow"},
        )

    @staticmethod
    def test_dify_prepared_llm_identifies_structured_output_errors() -> None:
        prepared = DifyPreparedLLM(make_model_instance(provider="langgenius/openai/openai", model="gpt-4o-mini"))

        assert prepared.is_structured_output_parse_error(OutputParserError("bad json")) is True
        assert prepared.is_structured_output_parse_error(ValueError("other")) is False

    @staticmethod
    def test_dify_prepared_polling_llm_delegates_to_plugin_runtime(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        polling_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
            next_check_after_seconds=2,
        )
        plugin_runtime = PluginModelRuntime(
            tenant_id="tenant-id",
            user_id="user-id",
            client=PluginModelClient(),
            plugin_service=PluginService,
        )
        monkeypatch.setattr(plugin_runtime, "start_llm_polling", Mock(return_value=polling_result))
        monkeypatch.setattr(plugin_runtime, "check_llm_polling", Mock(return_value=polling_result))
        model_instance = _ModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=plugin_runtime,
        )

        prepared = DifyPreparedPollingLLM(model_instance)

        assert isinstance(prepared, LLMPollingCapableProtocol)
        assert (
            prepared.start_llm_polling(
                prompt_messages=[],
                model_parameters={"temperature": 0.1},
                tools=[],
                stop=("END",),
                json_schema={"type": "object"},
            )
            == polling_result
        )
        assert (
            prepared.check_llm_polling(
                plugin_state={"task_id": "poll-1"},
            )
            == polling_result
        )
        assert isinstance(plugin_runtime.start_llm_polling, Mock)
        plugin_runtime.start_llm_polling.assert_called_once_with(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            prompt_messages=[],
            model_parameters={"temperature": 0.1},
            tools=[],
            stop=("END",),
            json_schema={"type": "object"},
        )
        assert isinstance(plugin_runtime.check_llm_polling, Mock)
        plugin_runtime.check_llm_polling.assert_called_once_with(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            plugin_state={"task_id": "poll-1"},
        )

    @staticmethod
    def test_dify_prepared_polling_llm_commits_successful_reservation(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        running_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
        )
        usage = node_runtime.LLMUsage.empty_usage().model_copy(update={"total_tokens": 5})
        succeeded_result = LLMPollingResult(
            status=LLMPollingStatus.SUCCEEDED,
            result=node_runtime.LLMResult(
                model="gpt-4o-mini",
                prompt_messages=[],
                message=_node_runtime_AssistantPromptMessage(content="done"),
                usage=usage,
            ),
        )
        plugin_runtime = PluginModelRuntime(
            tenant_id="tenant-id",
            user_id="user-id",
            client=PluginModelClient(),
            plugin_service=PluginService,
        )
        monkeypatch.setattr(plugin_runtime, "start_llm_polling", Mock(return_value=running_result))
        monkeypatch.setattr(plugin_runtime, "check_llm_polling", Mock(return_value=succeeded_result))
        reservation = MagicMock()
        model_instance = _QuotaManagedModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=plugin_runtime,
        )
        model_instance.reserve_quota.return_value = reservation
        prepared = DifyPreparedPollingLLM(model_instance)

        prepared.start_llm_polling(
            prompt_messages=[],
            model_parameters={},
            tools=None,
            stop=None,
            json_schema=None,
        )
        prepared.check_llm_polling(plugin_state={"task_id": "poll-1"})

        reservation.commit.assert_called_once_with(usage)
        reservation.release.assert_not_called()

    @staticmethod
    def test_dify_prepared_polling_llm_releases_reservation_when_success_has_no_result(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        succeeded_result = LLMPollingResult.model_construct(status=LLMPollingStatus.SUCCEEDED, result=None)
        polling_runtime = PluginModelRuntime(
            tenant_id="tenant-id",
            user_id="user-id",
            client=PluginModelClient(),
            plugin_service=PluginService,
        )
        started_pollings: list[dict[str, object]] = []

        def start_llm_polling(**kwargs: object) -> LLMPollingResult:
            started_pollings.append(kwargs)
            return succeeded_result

        monkeypatch.setattr(polling_runtime, "start_llm_polling", start_llm_polling)
        reservation = sentinel.quota_reservation
        model_instance = _QuotaManagedModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=polling_runtime,
        )
        model_instance.reserve_quota.return_value = reservation
        prepared = DifyPreparedPollingLLM(model_instance)

        with (
            patch.object(node_runtime.QuotaManagedModelInstance, "release_quota_safely") as release_quota_safely,
            pytest.raises(ValueError, match="must include a model result"),
        ):
            prepared.start_llm_polling(
                prompt_messages=[],
                model_parameters={},
                tools=None,
                stop=None,
                json_schema=None,
            )

        release_quota_safely.assert_called_once_with(reservation)
        assert len(started_pollings) == 1

    @staticmethod
    def test_dify_prepared_polling_llm_releases_previous_reservation_on_restart(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        running_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
        )
        plugin_runtime = PluginModelRuntime(
            tenant_id="tenant-id",
            user_id="user-id",
            client=PluginModelClient(),
            plugin_service=PluginService,
        )
        monkeypatch.setattr(plugin_runtime, "start_llm_polling", Mock(return_value=running_result))
        first_reservation = MagicMock()
        second_reservation = MagicMock()
        model_instance = _QuotaManagedModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=plugin_runtime,
        )
        model_instance.reserve_quota.side_effect = [first_reservation, second_reservation]
        prepared = DifyPreparedPollingLLM(model_instance)

        for _ in range(2):
            prepared.start_llm_polling(
                prompt_messages=[],
                model_parameters={},
                tools=None,
                stop=None,
                json_schema=None,
            )

        first_reservation.release.assert_called_once_with()
        second_reservation.release.assert_not_called()
        assert model_instance.reserve_quota.call_count == 2

    @staticmethod
    def test_dify_prepared_polling_llm_releases_reservation_when_finalized() -> None:
        running_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
        )
        polling_runtime = SimpleNamespace(
            start_llm_polling=Mock(return_value=running_result),
            check_llm_polling=Mock(),
        )
        reservation = MagicMock()
        model_instance = _QuotaManagedModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=polling_runtime,
        )
        model_instance.reserve_quota.return_value = reservation
        prepared = DifyPreparedPollingLLM(model_instance)

        prepared.start_llm_polling(
            prompt_messages=[],
            model_parameters={},
            tools=None,
            stop=None,
            json_schema=None,
        )
        prepared.finalize_llm_polling()
        prepared.finalize_llm_polling()

        reservation.release.assert_called_once_with()

    @staticmethod
    def test_dify_prepared_polling_llm_releases_reservation_when_check_fails() -> None:
        running_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
        )
        polling_runtime = SimpleNamespace(
            start_llm_polling=Mock(return_value=running_result),
            check_llm_polling=Mock(side_effect=RuntimeError("polling failed")),
        )
        reservation = MagicMock()
        model_instance = _QuotaManagedModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=polling_runtime,
        )
        model_instance.reserve_quota.return_value = reservation
        prepared = DifyPreparedPollingLLM(model_instance)

        prepared.start_llm_polling(
            prompt_messages=[],
            model_parameters={},
            tools=None,
            stop=None,
            json_schema=None,
        )

        with pytest.raises(RuntimeError, match="polling failed"):
            prepared.check_llm_polling(plugin_state={"task_id": "poll-1"})

        reservation.release.assert_called_once_with()

    @staticmethod
    def test_dify_prepared_polling_llm_raise_exception_when_polling_is_unsupported(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        llm_result = node_runtime.LLMResult(
            model="gpt-4o-mini",
            prompt_messages=[],
            message=_node_runtime_AssistantPromptMessage(content="sync-result"),
            usage=node_runtime.LLMUsage.empty_usage(),
        )
        plugin_runtime = PluginModelRuntime(
            tenant_id="tenant-id",
            user_id="user-id",
            client=Mock(),
            plugin_service=Mock(),
        )
        monkeypatch.setattr(
            plugin_runtime,
            "start_llm_polling",
            Mock(side_effect=PluginLLMPollingUnsupportedError("Polling unsupported")),
        )
        model_instance = _ModelInstanceStub(
            model_schema=_build_model_schema(features=[ModelFeature.POLLING]),
            model_runtime=plugin_runtime,
            invoke_llm_result=llm_result,
        )

        prepared = DifyPreparedPollingLLM(model_instance)

        with pytest.raises(PluginLLMPollingUnsupportedError):
            prepared.start_llm_polling(
                prompt_messages=[],
                model_parameters={"temperature": 0.1},
                tools=None,
                stop=None,
                json_schema=None,
            )

    @staticmethod
    def test_dify_prompt_message_serializer_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
        serialize = MagicMock(return_value={"prompt": "value"})
        monkeypatch.setattr(node_runtime.PromptMessageUtil, "prompt_messages_to_prompt_for_saving", serialize)

        result = DifyPromptMessageSerializer().serialize(
            model_mode=LLMMode.CHAT,
            prompt_messages=[],
        )

        assert result == {"prompt": "value"}
        serialize.assert_called_once_with(
            model_mode=LLMMode.CHAT,
            prompt_messages=[],
        )

    @staticmethod
    def test_dify_retriever_attachment_loader_builds_graph_files(
        monkeypatch: pytest.MonkeyPatch, attachment_session: Session
    ) -> None:
        _persist_attachment(attachment_session, segment_id="segment-id", upload_file_id="upload-file-id")
        build_from_mapping = MagicMock(return_value=sentinel.file)
        monkeypatch.setattr(node_runtime, "db", SimpleNamespace(engine=attachment_session.get_bind()))
        loader = DifyRetrieverAttachmentLoader(
            file_reference_factory=SimpleNamespace(build_from_mapping=build_from_mapping)
        )

        files = loader.load(segment_id="segment-id")

        assert files == [sentinel.file]
        build_from_mapping.assert_called_once()
        mapping = build_from_mapping.call_args.kwargs["mapping"]
        assert mapping["id"] == "upload-file-id"
        assert mapping["transfer_method"] == FileTransferMethod.LOCAL_FILE
        assert mapping["type"] == FileType.IMAGE
        parsed = parse_file_reference(mapping["reference"])
        assert parsed is not None
        assert parsed.storage_key is None

    @staticmethod
    def test_dify_retriever_attachment_loader_grants_upload_files_for_allowed_segment(
        monkeypatch: pytest.MonkeyPatch,
        attachment_session: Session,
    ) -> None:
        from factories.file_factory import builders as file_builders

        upload_file_id = str(uuid4())
        segment_id = str(uuid4())
        _persist_attachment(attachment_session, segment_id=segment_id, upload_file_id=upload_file_id)
        engine = attachment_session.get_bind()
        assert engine is not None
        monkeypatch.setattr(node_runtime, "db", SimpleNamespace(engine=engine))
        session_maker = sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(file_builders.session_factory, "create_session", session_maker)

        loader = DifyRetrieverAttachmentLoader(file_reference_factory=DifyFileReferenceFactory(_build_run_context()))
        scope = FileAccessScope(
            tenant_id="tenant-id",
            user_id="end-user-id",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
        )

        with bind_file_access_scope(scope):
            grant_retriever_segment_access([segment_id])
            files = loader.load(segment_id=segment_id)

        assert files[0].related_id == upload_file_id
        assert files[0].filename == "diagram.png"

    @staticmethod
    def test_dify_retriever_attachment_loader_rejects_granted_upload_file_from_another_tenant(
        monkeypatch: pytest.MonkeyPatch,
        attachment_session: Session,
    ) -> None:
        from factories.file_factory import builders as file_builders

        upload_file_id = str(uuid4())
        segment_id = str(uuid4())
        _persist_attachment(
            attachment_session,
            segment_id=segment_id,
            upload_file_id=upload_file_id,
            upload_file_tenant_id="other-tenant-id",
        )
        engine = attachment_session.get_bind()
        assert engine is not None
        monkeypatch.setattr(node_runtime, "db", SimpleNamespace(engine=engine))
        monkeypatch.setattr(
            file_builders.session_factory, "create_session", sessionmaker(engine, expire_on_commit=False)
        )

        loader = DifyRetrieverAttachmentLoader(file_reference_factory=DifyFileReferenceFactory(_build_run_context()))
        scope = FileAccessScope(
            tenant_id="tenant-id",
            user_id="end-user-id",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
        )

        with bind_file_access_scope(scope):
            grant_retriever_segment_access([segment_id])
            with pytest.raises(ValueError, match="Invalid upload file"):
                loader.load(segment_id=segment_id)

    @staticmethod
    def test_dify_retriever_attachment_loader_skips_ungranted_segment_for_end_user(
        monkeypatch: pytest.MonkeyPatch,
        attachment_session: Session,
    ) -> None:
        build_from_mapping = MagicMock()
        engine = attachment_session.get_bind()
        assert engine is not None
        monkeypatch.setattr(node_runtime, "db", SimpleNamespace(engine=engine))
        statement_count = 0

        def count_statements(*_args, **_kwargs) -> None:
            nonlocal statement_count
            statement_count += 1

        event.listen(engine, "before_cursor_execute", count_statements)
        loader = DifyRetrieverAttachmentLoader(
            file_reference_factory=SimpleNamespace(build_from_mapping=build_from_mapping)
        )
        scope = FileAccessScope(
            tenant_id="tenant-id",
            user_id="end-user-id",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
        )

        with bind_file_access_scope(scope):
            files = loader.load(segment_id=str(uuid4()))

        try:
            assert files == []
            assert statement_count == 0
            build_from_mapping.assert_not_called()
        finally:
            event.remove(engine, "before_cursor_execute", count_statements)

    @staticmethod
    def test_dify_retriever_attachment_loader_skips_segment_rejected_by_checker(
        monkeypatch: pytest.MonkeyPatch,
        attachment_session: Session,
    ) -> None:
        segment_id = str(uuid4())
        build_from_mapping = MagicMock()
        segment_access_checker = MagicMock(return_value=False)
        engine = attachment_session.get_bind()
        assert engine is not None
        monkeypatch.setattr(node_runtime, "db", SimpleNamespace(engine=engine))
        statement_count = 0

        def count_statements(*_args, **_kwargs) -> None:
            nonlocal statement_count
            statement_count += 1

        event.listen(engine, "before_cursor_execute", count_statements)
        loader = DifyRetrieverAttachmentLoader(
            file_reference_factory=SimpleNamespace(build_from_mapping=build_from_mapping),
            segment_access_checker=segment_access_checker,
        )
        scope = FileAccessScope(
            tenant_id="tenant-id",
            user_id="end-user-id",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
        )

        with bind_file_access_scope(scope):
            grant_retriever_segment_access([segment_id])
            files = loader.load(segment_id=segment_id)

        try:
            assert files == []
            segment_access_checker.assert_called_once_with(segment_id)
            assert statement_count == 0
            build_from_mapping.assert_not_called()
        finally:
            event.remove(engine, "before_cursor_execute", count_statements)

    @staticmethod
    def test_dify_tool_file_manager_resolves_conversation_id_for_tool_files(monkeypatch: pytest.MonkeyPatch) -> None:
        tool_file = ToolFile(
            user_id="user-id",
            tenant_id="tenant-id",
            conversation_id="conversation-id",
            file_key="tools/tenant-id/tool-file-id.png",
            mimetype="image/png",
            name="diagram.png",
            size=len(b"file-bytes"),
        )
        tool_file.id = "tool-file-id"
        create_file_by_raw = MagicMock(return_value=tool_file)
        manager_instance = SimpleNamespace(create_file_by_raw=create_file_by_raw)
        monkeypatch.setattr(node_runtime, "ToolFileManager", MagicMock(return_value=manager_instance))
        conversation_id_getter = MagicMock(return_value="conversation-id")

        manager = DifyToolFileManager(
            DifyRunContext(
                tenant_id="tenant-id",
                app_id="app-id",
                user_id="user-id",
                user_from=UserFrom.ACCOUNT,
                invoke_from=InvokeFrom.DEBUGGER,
            ),
            conversation_id_getter=conversation_id_getter,
        )

        tool_file = manager.create_file_by_raw(
            file_binary=b"file-bytes",
            mimetype="image/png",
            filename="diagram",
        )

        assert tool_file.id == "tool-file-id"
        conversation_id_getter.assert_called_once_with()
        create_file_by_raw.assert_called_once_with(
            user_id="user-id",
            tenant_id="tenant-id",
            conversation_id="conversation-id",
            file_binary=b"file-bytes",
            mimetype="image/png",
            filename="diagram",
        )

    @staticmethod
    def test_dify_tool_file_manager_delegates_file_generator_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
        get_file_generator = MagicMock(return_value=sentinel.generator)
        monkeypatch.setattr(
            node_runtime,
            "ToolFileManager",
            MagicMock(return_value=SimpleNamespace(get_file_generator_by_tool_file_id=get_file_generator)),
        )
        manager = DifyToolFileManager(_build_run_context())

        assert manager.get_file_generator_by_tool_file_id("tool-file-id") is sentinel.generator
        get_file_generator.assert_called_once_with("tool-file-id")

    @staticmethod
    def test_dify_tool_node_runtime_injects_outer_workflow_run_id_for_workflow_tools(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        runtime_tool = SimpleNamespace(runtime=SimpleNamespace(runtime_parameters={}))
        get_runtime = MagicMock(return_value=runtime_tool)
        monkeypatch.setattr(node_runtime.ToolManager, "get_workflow_tool_runtime", get_runtime)
        monkeypatch.setattr(
            node_runtime,
            "get_system_text",
            lambda _pool, key: (
                "outer-workflow-run-id" if key == node_runtime.SystemVariableKey.WORKFLOW_EXECUTION_ID else None
            ),
        )

        runtime = node_runtime.DifyToolNodeRuntime(
            _build_run_context(),
            knowledge_retrieval=make_knowledge_retriever(),
        )
        node_data = ToolNodeData(
            title="Workflow Tool Node",
            desc=None,
            provider_id="workflow-provider-id",
            provider_type=ToolProviderType.WORKFLOW,
            provider_name="workflow-provider",
            tool_name="workflow-tool",
            tool_label="Workflow Tool",
            tool_configurations={},
            tool_parameters={},
        )

        handle = runtime.get_runtime(
            node_id="tool-node",
            node_data=node_data,
            variable_pool=build_test_variable_pool(),
            node_execution_id="node-execution-id",
        )

        binding = _tool_binding(handle)
        assert binding.tool is runtime_tool
        assert binding.parent_trace_context is not None
        assert binding.parent_trace_context.model_dump() == {
            "parent_workflow_run_id": "outer-workflow-run-id",
            "parent_node_execution_id": "node-execution-id",
        }
        assert runtime_tool.runtime.runtime_parameters == {}
        get_runtime.assert_called_once()

    @staticmethod
    def test_dify_tool_node_runtime_stores_trace_session_id_for_workflow_tools(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        runtime_tool = SimpleNamespace(runtime=SimpleNamespace(runtime_parameters={}))
        get_runtime = MagicMock(return_value=runtime_tool)
        monkeypatch.setattr(node_runtime.ToolManager, "get_workflow_tool_runtime", get_runtime)
        monkeypatch.setattr(
            node_runtime,
            "get_system_text",
            lambda _pool, key: (
                "outer-workflow-run-id" if key == node_runtime.SystemVariableKey.WORKFLOW_EXECUTION_ID else None
            ),
        )

        run_context = _build_run_context()
        dify_run_context = run_context[DIFY_RUN_CONTEXT_KEY]
        assert isinstance(dify_run_context, DifyRunContext)
        dify_run_context.trace_session_id = "session-1"
        runtime = node_runtime.DifyToolNodeRuntime(
            run_context,
            knowledge_retrieval=make_knowledge_retriever(),
        )
        node_data = ToolNodeData(
            title="Workflow Tool Node",
            desc=None,
            provider_id="workflow-provider-id",
            provider_type=ToolProviderType.WORKFLOW,
            provider_name="workflow-provider",
            tool_name="workflow-tool",
            tool_label="Workflow Tool",
            tool_configurations={},
            tool_parameters={},
        )

        handle = runtime.get_runtime(
            node_id="tool-node",
            node_data=node_data,
            variable_pool=build_test_variable_pool(),
            node_execution_id="node-execution-id",
        )

        assert _tool_binding(handle).trace_session_id == "session-1"
        assert runtime_tool.runtime.runtime_parameters == {}

    @staticmethod
    def test_dify_tool_node_runtime_does_not_inject_outer_workflow_run_id_for_non_workflow_tools(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        runtime_tool = SimpleNamespace(runtime=SimpleNamespace(runtime_parameters={}))
        get_runtime = MagicMock(return_value=runtime_tool)
        monkeypatch.setattr(node_runtime.ToolManager, "get_workflow_tool_runtime", get_runtime)
        monkeypatch.setattr(node_runtime, "get_system_text", lambda _pool, _key: None)

        runtime = node_runtime.DifyToolNodeRuntime(
            _build_run_context(),
            knowledge_retrieval=make_knowledge_retriever(),
        )
        node_data = ToolNodeData(
            title="Builtin Tool Node",
            desc=None,
            provider_id="builtin-provider-id",
            provider_type=ToolProviderType.BUILT_IN,
            provider_name="builtin-provider",
            tool_name="builtin-tool",
            tool_label="Builtin Tool",
            tool_configurations={},
            tool_parameters={},
        )

        handle = runtime.get_runtime(
            node_id="tool-node",
            node_data=node_data,
            variable_pool=build_test_variable_pool(),
        )

        assert _tool_binding(handle).tool is runtime_tool
        assert runtime_tool.runtime.dify_run_context.tenant_id == "tenant-id"
        assert runtime_tool.runtime.dify_run_context.app_id == "app-id"
        assert "outer_workflow_run_id" not in runtime_tool.runtime.runtime_parameters
        get_runtime.assert_called_once()

    @staticmethod
    def test_dify_tool_node_runtime_builds_workflow_tool_container_payload(monkeypatch: pytest.MonkeyPatch) -> None:
        from core.tools.__base.tool_runtime import ToolRuntime
        from core.tools.entities.common_entities import I18nObject
        from core.tools.entities.tool_entities import ToolEntity, ToolIdentity
        from core.tools.workflow_as_tool.tool import WorkflowTool

        tool = WorkflowTool(
            workflow_app_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_as_tool_id="workflow-tool-id",
            version="published-version",
            workflow_call_depth=2,
            entity=ToolEntity(
                identity=ToolIdentity(
                    author="test",
                    name="workflow-tool",
                    label=I18nObject(en_US="Workflow Tool"),
                    provider="workflow-provider",
                ),
                parameters=[],
                description=None,
                has_runtime_parameters=False,
            ),
            runtime=ToolRuntime(tenant_id="tenant-id", invoke_from=InvokeFrom.DEBUGGER),
        )
        prepared_parameters: list[Mapping[str, object]] = []

        def prepare_container_inputs(
            parameters: Mapping[str, object],
        ) -> tuple[dict[str, object], list[dict[str, str]]]:
            prepared_parameters.append(parameters)
            return {"amount": Decimal("1.25")}, [{"id": "file-id", "name": "input.txt"}]

        monkeypatch.setattr(tool, "prepare_container_inputs", prepare_container_inputs)
        runtime = DifyToolNodeRuntime(
            _build_run_context(),
            knowledge_retrieval=make_knowledge_retriever(),
        )

        payload = runtime.build_workflow_tool_container_payload(
            tool_runtime=ToolRuntimeHandle(raw=tool),
            tool_parameters={"amount": "1.25"},
            inputs_for_log={"amount": Decimal("1.25")},
            workflow_call_depth=2,
        )

        assert payload.model_dump() == {
            "version": "1",
            "source_app_id": tool.workflow_app_id,
            "source_workflow_id": tool.workflow_id,
            "source_workflow_version": "published-version",
            "inputs": {"amount": 1.25},
            "system_files": [{"id": "file-id", "name": "input.txt"}],
            "inputs_for_log": {"amount": 1.25},
            "call_depth": 3,
        }
        assert prepared_parameters == [{"amount": "1.25"}]

    @staticmethod
    def test_dify_tool_node_runtime_rejects_non_workflow_tool_container_payload() -> None:
        runtime = DifyToolNodeRuntime(
            _build_run_context(),
            knowledge_retrieval=make_knowledge_retriever(),
        )
        with pytest.raises(ToolRuntimeResolutionError, match="resolved tool is not a Workflow Tool"):
            runtime.build_workflow_tool_container_payload(
                tool_runtime=ToolRuntimeHandle(raw=object()),
                tool_parameters={},
                inputs_for_log={},
                workflow_call_depth=0,
            )

    @staticmethod
    def test_dify_human_input_runtime_builds_debug_repository(monkeypatch: pytest.MonkeyPatch) -> None:
        repository = MagicMock()
        repository_cls = MagicMock(return_value=repository)
        monkeypatch.setattr(node_runtime, "HumanInputFormRepositoryImpl", repository_cls)

        runtime = DifyHumanInputNodeRuntime(
            _build_run_context(),
            workflow_execution_id_getter=lambda: "workflow-execution-id",
        )

        assert runtime.build_form_repository() is repository
        repository_cls.assert_called_once_with(
            tenant_id="tenant-id",
            app_id="app-id",
            workflow_execution_id="workflow-execution-id",
            invoke_source="debugger",
            submission_actor_id="user-id",
        )

    @staticmethod
    def test_dify_tool_runtime_spec_prefers_tool_parameters_for_runtime_form_values() -> None:
        node_data = ToolNodeData(
            provider_id="video-mixcut-agent",
            provider_type=ToolProviderType.PLUGIN,
            provider_name="sawyer-shi/video-mixcut-agent",
            tool_name="mixcut",
            tool_label="MixCut",
            tool_configurations={"count": 2},
            tool_parameters={
                "vision_llm_model": {
                    "type": "constant",
                    "value": {
                        "provider": "langgenius/tongyi/tongyi",
                        "model": "qwen3-vl-plus",
                        "model_type": "llm",
                    },
                }
            },
        )

        spec = DifyToolNodeRuntime._build_tool_runtime_spec(node_data)

        assert spec.tool_configurations == {
            "count": 2,
            "vision_llm_model": {
                "type": "constant",
                "value": {
                    "provider": "langgenius/tongyi/tongyi",
                    "model": "qwen3-vl-plus",
                    "model_type": "llm",
                },
            },
        }

    @staticmethod
    def test_dify_human_input_runtime_create_form_filters_debugger_delivery_methods() -> None:
        repository = MagicMock()
        repository.create_form.return_value = sentinel.form
        node_data = HumanInputNodeData(
            title="Human Input",
            delivery_methods=[
                WebAppDeliveryMethod(enabled=True, config=_WebAppDeliveryConfig()),
                _build_email_method(debug_mode=True),
            ],
        )
        runtime = DifyHumanInputNodeRuntime(
            _build_run_context(),
            workflow_execution_id_getter=lambda: "workflow-execution-id",
            form_repository=repository,
        )

        result = runtime.create_form(
            node_id="human-input-node",
            node_data=node_data,
            rendered_content="<p>Rendered</p>",
            resolved_default_values={"answer": "default"},
        )

        assert result is sentinel.form
        repository.create_form.assert_called_once()
        params = repository.create_form.call_args.args[0]
        assert params.node_id == "human-input-node"
        assert params.workflow_execution_id == "workflow-execution-id"
        # No conversation_id_getter wired -> a pure workflow run leaves it None.
        assert params.conversation_id is None
        assert params.display_in_ui is True
        assert len(params.delivery_methods) == 1
        assert params.delivery_methods[0].type == DeliveryMethodType.EMAIL
        assert params.delivery_methods[0].config.recipients.items[0].reference_id == "user-id"

    @staticmethod
    def test_dify_human_input_runtime_create_form_tags_conversation_id_for_chatflow() -> None:
        # ENG-635 (review): a chatflow (advanced-chat) run carries a conversation, so its
        # Human Input form is tagged with BOTH its workflow run and its conversation —
        # making the form queryable per conversation without changing resume routing.
        repository = MagicMock()
        repository.create_form.return_value = sentinel.form
        node_data = HumanInputNodeData(
            title="Human Input",
            delivery_methods=[WebAppDeliveryMethod(enabled=True, config=_WebAppDeliveryConfig())],
        )
        runtime = DifyHumanInputNodeRuntime(
            _build_run_context(),
            workflow_execution_id_getter=lambda: "workflow-execution-id",
            conversation_id_getter=lambda: "conversation-id",
            form_repository=repository,
        )

        runtime.create_form(
            node_id="human-input-node",
            node_data=node_data,
            rendered_content="<p>Rendered</p>",
            resolved_default_values={},
        )

        params = repository.create_form.call_args.args[0]
        assert params.workflow_execution_id == "workflow-execution-id"
        assert params.conversation_id == "conversation-id"

    @staticmethod
    def test_dify_human_input_runtime_preserves_webapp_delivery_for_web_invocations() -> None:
        repository = MagicMock()
        repository.create_form.return_value = sentinel.form
        node_data = HumanInputNodeData(
            title="Human Input",
            delivery_methods=[
                WebAppDeliveryMethod(enabled=True, config=_WebAppDeliveryConfig()),
                _build_email_method(debug_mode=True),
            ],
        )
        runtime = DifyHumanInputNodeRuntime(
            _build_run_context(invoke_from=InvokeFrom.WEB_APP),
            form_repository=repository,
        )

        runtime.create_form(
            node_id="human-input-node",
            node_data=node_data,
            rendered_content="<p>Rendered</p>",
            resolved_default_values={},
        )

        params = repository.create_form.call_args.args[0]
        assert params.display_in_ui is True
        assert [method.type for method in params.delivery_methods] == [
            DeliveryMethodType.WEBAPP,
            DeliveryMethodType.EMAIL,
        ]
        assert params.delivery_methods[1].config.recipients.include_bound_group is True

    @staticmethod
    def test_dify_human_input_runtime_restore_submitted_data_rehydrates_files(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        runtime = DifyHumanInputNodeRuntime(_build_run_context())
        file_value = File(
            file_id="file-1",
            file_type=FileType.DOCUMENT,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            related_id="upload-1",
            filename="resume.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            size=128,
        )
        file_list_value = [
            File(
                file_id="file-2",
                file_type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                related_id="upload-2",
                filename="first.pdf",
                extension=".pdf",
                mime_type="application/pdf",
                size=64,
            ),
            File(
                file_id="file-3",
                file_type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.REMOTE_URL,
                remote_url="https://example.com/second.pdf",
                filename="second.pdf",
                extension=".pdf",
                mime_type="application/pdf",
                size=96,
            ),
        ]
        monkeypatch.setattr(
            runtime._file_reference_factory,
            "build_from_mapping",
            MagicMock(side_effect=[file_value, *file_list_value]),
        )

        restored = runtime.restore_submitted_data(
            inputs=[
                FileInputConfig(output_variable_name="attachment"),
                FileListInputConfig(output_variable_name="attachments", number_limits=2),
            ],
            submitted_data={
                "attachment": {"upload_file_id": "upload-1", "type": "document", "transfer_method": "local_file"},
                "attachments": [
                    {"upload_file_id": "upload-2", "type": "document", "transfer_method": "local_file"},
                    {
                        "url": "https://example.com/second.pdf",
                        "type": "document",
                        "transfer_method": "remote_url",
                    },
                ],
            },
        )

        assert restored["attachment"] is file_value
        assert restored["attachments"] == file_list_value
        assert isinstance(FileSegment(value=restored["attachment"]), FileSegment)
        assert isinstance(ArrayFileSegment(value=restored["attachments"]), ArrayFileSegment)

    @staticmethod
    def test_build_dify_llm_file_saver_wires_runtime_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
        file_saver_cls = MagicMock(return_value=sentinel.file_saver)
        monkeypatch.setattr("graphon.nodes.llm.file_saver.FileSaverImpl", file_saver_cls)
        http_client = MagicMock()

        saver = build_dify_llm_file_saver(
            run_context=_build_run_context(),
            http_client=http_client,
            conversation_id_getter=lambda: "conversation-id",
        )

        assert saver is sentinel.file_saver
        tool_file_manager = file_saver_cls.call_args.kwargs["tool_file_manager"]
        file_reference_factory = file_saver_cls.call_args.kwargs["file_reference_factory"]
        assert isinstance(tool_file_manager, DifyToolFileManager)
        assert isinstance(file_reference_factory, DifyFileReferenceFactory)
        assert file_saver_cls.call_args.kwargs["http_client"] is http_client


@pytest.fixture
def hosted_polling_model(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> HostedCreditFallbackModelInstance:
    config = make_model_config(provider="langgenius/openai/openai", model="gpt-4o-mini", mode="chat")
    bundle = config.provider_model_bundle
    configuration = bundle.configuration
    config_overrides(
        HOSTED_CREDITS_METERED_TENANT_IDS=configuration.tenant_id,
        HOSTED_CREDITS_METERED_MODELS=f"{config.provider}:{config.model}",
    )
    schema = AIModelEntity.model_validate(
        {
            "model": config.model,
            "label": {"en_US": "GPT-4o mini"},
            "model_type": "llm",
            "fetch_from": "predefined-model",
            "features": [ModelFeature.POLLING],
            "model_properties": {"mode": "chat"},
            "parameter_rules": [{"name": "max_tokens", "label": {"en_US": "Output"}, "type": "int", "max": 32}],
        }
    )
    configuration.provider.models = [schema]
    configuration.using_provider_type = ProviderType.SYSTEM
    configuration.system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.PAID,
        credentials={"api_key": "hosted"},
        quota_configurations=[
            QuotaConfiguration(
                quota_type=ProviderQuotaType.PAID,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=100,
                quota_used=0,
                is_valid=True,
            )
        ],
    )
    model = bundle.model_type_instance
    assert isinstance(model, LargeLanguageModel)
    runtime = model.model_runtime
    assert isinstance(runtime, PluginModelRuntime)
    configuration.bind_model_runtime(runtime)
    monkeypatch.setattr(runtime, "get_model_schema", lambda **_: schema)
    return HostedCreditFallbackModelInstance(bundle, config.model, credentials={"api_key": "hosted"})


@pytest.mark.parametrize(
    "status", [LLMPollingStatus.SUCCEEDED, LLMPollingStatus.FAILED, None], ids=["success", "failure", "cancel"]
)
def test_hosted_polling_settles_raw_usage_once(
    hosted_polling_model: HostedCreditFallbackModelInstance,
    monkeypatch: pytest.MonkeyPatch,
    status: LLMPollingStatus | None,
) -> None:
    model = hosted_polling_model.model_type_instance
    assert isinstance(model, LargeLanguageModel)
    invocation_id = str(uuid4())
    app_id = str(uuid4())
    admissions: list[dict[str, object]] = []
    settlements: list[dict[str, object]] = []
    monkeypatch.setattr(
        CreditPoolService, "prepare_hosted_model_invocation", lambda **kwargs: admissions.append(kwargs)
    )
    monkeypatch.setattr(
        CreditPoolService, "finish_hosted_model_invocation", lambda **kwargs: settlements.append(kwargs)
    )

    usage = LLMUsage.from_metadata({"prompt_tokens": 7, "completion_tokens": 2})
    result = LLMResult(
        model=hosted_polling_model.model_name,
        message=_node_runtime_AssistantPromptMessage(content="output"),
        usage=usage,
    )
    running = LLMPollingResult(status=LLMPollingStatus.RUNNING, plugin_state={"task_id": "task-1"}, result=result)
    terminal = (
        LLMPollingResult(status=LLMPollingStatus.SUCCEEDED, result=result)
        if status == LLMPollingStatus.SUCCEEDED
        else LLMPollingResult(status=LLMPollingStatus.FAILED, error="provider failed")
    )

    def start(*, credentials: dict[str, object], model_parameters: dict[str, object], **_: object) -> LLMPollingResult:
        assert len(admissions) == 1
        assert admissions[0]["output_token_cap"] == 32
        meta = admissions[0]["meta"]
        assert isinstance(meta, dict)
        assert meta["app_id"] == app_id
        assert model_parameters == {"max_tokens": 32}
        assert credentials == {"api_key": "hosted", "__dify_strict_actual_usage__": True}
        return running

    def check(*, credentials: dict[str, object], **_: object) -> LLMPollingResult:
        assert credentials == {"api_key": "hosted", "__dify_strict_actual_usage__": True}
        return terminal

    monkeypatch.setattr(model.model_runtime, "start_llm_polling", start)
    monkeypatch.setattr(model.model_runtime, "check_llm_polling", check)
    bound_model = HostedCreditFallbackModelInstance(
        hosted_polling_model.provider_model_bundle,
        hosted_polling_model.model_name,
        credentials=hosted_polling_model.credentials,
        request_metadata={"app_id": app_id.upper()},
    )
    prepared = DifyPreparedPollingLLM(bound_model, request_metadata={"invocation_id": invocation_id})
    assert (
        prepared.start_llm_polling(
            prompt_messages=[], model_parameters={"max_tokens": 64}, tools=None, stop=None, json_schema=None
        )
        == running
    )
    assert not settlements

    if status is None:
        usage.prompt_tokens = 99  # Later mutation must not affect the usage captured during polling.
    else:
        assert prepared.check_llm_polling(plugin_state={"task_id": "task-1"}) == terminal
        assert len(settlements) == 1

    prepared.finalize_llm_polling()
    prepared.finalize_llm_polling()

    (settlement,) = settlements
    assert admissions[0]["invocation_id"] == settlement["invocation_id"] == invocation_id
    assert settlement["usage_missing"] is False
    assert settlement["actual_input_tokens"] == 7
    assert settlement["actual_output_tokens"] == 2
    assert hosted_polling_model.credentials == {"api_key": "hosted"}


def test_hosted_polling_credit_denial_uses_custom_credentials_for_the_task(
    hosted_polling_model: HostedCreditFallbackModelInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    configuration = hosted_polling_model.provider_model_bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    model = hosted_polling_model.model_type_instance
    assert isinstance(model, LargeLanguageModel)

    def deny(**_: object) -> None:
        raise InsufficientHostedCreditsError("hosted credits exhausted")

    def finish(**_: object) -> None:
        pytest.fail("A task running on custom credentials must not settle hosted quota")

    def start(*, credentials: dict[str, object], model_parameters: dict[str, object], **_: object) -> LLMPollingResult:
        assert credentials == {"api_key": "custom"}
        assert model_parameters == {"max_tokens": 64}
        return LLMPollingResult(status=LLMPollingStatus.RUNNING, plugin_state={"task_id": "task-1"})

    def check(*, credentials: dict[str, object], **_: object) -> LLMPollingResult:
        assert credentials == {"api_key": "custom"}
        return LLMPollingResult(status=LLMPollingStatus.FAILED, error="provider failed")

    monkeypatch.setattr(CreditPoolService, "prepare_hosted_model_invocation", deny)
    monkeypatch.setattr(CreditPoolService, "finish_hosted_model_invocation", finish)
    monkeypatch.setattr(model.model_runtime, "start_llm_polling", start)
    monkeypatch.setattr(model.model_runtime, "check_llm_polling", check)
    prepared = DifyPreparedPollingLLM(hosted_polling_model)
    assert (
        prepared.start_llm_polling(
            prompt_messages=[], model_parameters={"max_tokens": 64}, tools=None, stop=None, json_schema=None
        ).status
        == LLMPollingStatus.RUNNING
    )
    assert prepared.check_llm_polling(plugin_state={"task_id": "task-1"}).status == LLMPollingStatus.FAILED
    prepared.finalize_llm_polling()
    assert hosted_polling_model.credentials == {"api_key": "hosted"}


@pytest.mark.parametrize("missing_rule", [False, True])
@pytest.mark.parametrize("admission", ["available", "cached_exhaustion", "reserve_denied"])
@pytest.mark.parametrize("cancel", [False, True])
def test_unpriced_polling_uses_byok_only_after_fixed_credit_denial(
    hosted_polling_model: HostedCreditFallbackModelInstance,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    missing_rule: bool,
    admission: str,
    cancel: bool,
) -> None:
    config_overrides(
        HOSTED_CREDITS_METERED_TENANT_IDS="*",
        HOSTED_CREDITS_METERED_MODELS="*",
        HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY=True,
        HOSTED_MODEL_CREDIT_CONFIG="gpt-4o-mini:3",
        BILLING_QUOTA_API_URL="http://quota.test/v1",
    )
    configuration = hosted_polling_model.provider_model_bundle.configuration
    configuration.preferred_provider_type = ProviderType.SYSTEM
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    quota = configuration.system_configuration.quota_configurations[0]
    quota.restrict_models = [RestrictModel(model=hosted_polling_model.model_name, model_type=ModelType.LLM)]
    if admission == "cached_exhaustion":
        quota.is_valid = False
        quota.quota_used = quota.quota_limit
    expected_key = "hosted" if admission == "available" else "custom"
    model = hosted_polling_model.model_type_instance
    assert isinstance(model, LargeLanguageModel)
    if missing_rule:
        hosted_polling_model.get_model_schema().parameter_rules.clear()
    paths: list[str] = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        body = json.loads(request.content)
        if request.url.path == "/v1/hosted-credits/prepare":
            return httpx.Response(404, json={"reason": "HOSTED_CREDITS_PRICE_NOT_FOUND"})
        if request.url.path == "/v1/quota/reserve":
            assert body["amount"] == 3
            if admission == "reserve_denied":
                return httpx.Response(200, json={"reservation_id": "", "available": 0, "reserved": 0})
            return httpx.Response(200, json={"reservation_id": "fixed", "available": 97, "reserved": 3})
        assert body["reservation_id"] == "fixed"
        if request.url.path == "/v1/quota/commit":
            assert body["actual_amount"] == 3
            return httpx.Response(200, json={"available": 97, "reserved": 0, "refunded": 0})
        assert request.url.path == "/v1/quota/release"
        return httpx.Response(200, json={"available": 100, "reserved": 0, "released": 3})

    def start(*, credentials: dict[str, object], model_parameters: dict[str, object], **_: object) -> LLMPollingResult:
        assert credentials == {"api_key": expected_key}
        assert model_parameters == {"max_tokens": 64}
        return LLMPollingResult(status=LLMPollingStatus.RUNNING, plugin_state={"task_id": "task-1"})

    def check(*, credentials: dict[str, object], **_: object) -> LLMPollingResult:
        assert credentials == {"api_key": expected_key}
        result = LLMResult(
            model=hosted_polling_model.model_name,
            message=_node_runtime_AssistantPromptMessage(content="done"),
            usage=LLMUsage.empty_usage(),
        )
        return LLMPollingResult(status=LLMPollingStatus.SUCCEEDED, result=result)

    monkeypatch.setattr(model.model_runtime, "start_llm_polling", start)
    monkeypatch.setattr(model.model_runtime, "check_llm_polling", check)
    prepared = DifyPreparedPollingLLM(hosted_polling_model)
    with httpx.Client(transport=httpx.MockTransport(dispatch)) as client:
        monkeypatch.setattr(transport, "_http_client", client)
        running = prepared.start_llm_polling(
            prompt_messages=[], model_parameters={"max_tokens": 64}, tools=None, stop=None, json_schema=None
        )
        assert running.status == LLMPollingStatus.RUNNING
        expected = [] if missing_rule else ["/v1/hosted-credits/prepare"]
        if admission != "cached_exhaustion":
            expected.append("/v1/quota/reserve")
        assert paths == expected
        if not cancel:
            assert prepared.check_llm_polling(plugin_state={"task_id": "task-1"}).status == LLMPollingStatus.SUCCEEDED
        prepared.finalize_llm_polling()
        prepared.finalize_llm_polling()
        if admission == "available":
            expected.append("/v1/quota/release" if cancel else "/v1/quota/commit")
        assert paths == expected
        assert hosted_polling_model.credentials == {"api_key": "hosted"}


def test_failed_polling_releases_legacy_reservation() -> None:
    instance, model = make_moderated_model(quota=True, parts=[])
    assert isinstance(instance, RecordingQuotaModelInstance)
    failed = LLMPollingResult(status=LLMPollingStatus.FAILED, error="provider failed")
    model.model_runtime = RecordingPollingRuntime(initial=failed, terminal=failed)

    prepared = DifyPreparedPollingLLM(instance)
    assert (
        prepared.start_llm_polling(prompt_messages=[], model_parameters={}, tools=None, stop=None, json_schema=None)
        == failed
    )

    (reservation,) = instance.reservations
    assert reservation.released
    assert not reservation.commits


@pytest.mark.parametrize("phase", ["input", "output"])
@pytest.mark.parametrize("unavailable", [False, True])
@pytest.mark.parametrize("immediate", [False, True])
def test_polling_moderation_stops_delivery_without_refunding_consumed_usage(
    phase: ModerationPhase, unavailable: bool, immediate: bool
) -> None:
    instance, provider = make_failing_moderated_model(phase=phase, unavailable=unavailable)
    usage = LLMUsage.empty_usage().model_copy(update={"total_tokens": 7})
    running = LLMPollingResult(status=LLMPollingStatus.RUNNING, plugin_state={"task_id": "task-1"})
    terminal = LLMPollingResult(
        status=LLMPollingStatus.SUCCEEDED,
        result=node_runtime.LLMResult(
            model="test-model", message=_node_runtime_AssistantPromptMessage(content="output"), usage=usage
        ),
    )
    runtime = RecordingPollingRuntime(initial=terminal if immediate else running, terminal=terminal)
    provider.model_runtime = runtime
    prepared = DifyPreparedPollingLLM(instance)
    expected_error = ModerationUnavailableInvocationError if unavailable else ModerationRejectedInvocationError

    def start() -> LLMPollingResult:
        return prepared.start_llm_polling(
            prompt_messages=[UserPromptMessage(content="input")],
            model_parameters={},
            tools=None,
            stop=None,
            json_schema=None,
        )

    if phase == "input" or immediate:
        with pytest.raises(expected_error):
            start()
    else:
        assert start() == running
        with pytest.raises(expected_error):
            prepared.check_llm_polling(plugin_state={"task_id": "task-1"})

    assert provider.invocations == 0
    if phase == "input":
        assert runtime.starts == 0
        assert not instance.reservations
    else:
        assert runtime.starts == 1
        assert runtime.checks == (0 if immediate else 1)
        assert len(instance.reservations) == 1
        assert instance.reservations[0].commits == [usage]
        assert instance.reservations[0].released
