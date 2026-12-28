"""
Tests for WorkflowAppRunnerHandler.

Test objectives:
1. Verify handler compatibility with real WorkflowAppRunner structure (fails when structure changes)
2. Verify span attribute mapping correctness
"""

from dataclasses import dataclass
from unittest.mock import MagicMock

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from sqlalchemy import Engine

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from core.logging.context import get_logging_context, task_logging_context
from extensions.otel.decorators.handlers.workflow_app_runner_handler import WorkflowAppRunnerHandler
from extensions.otel.semconv import DifySpanAttributes, GenAIAttributes
from models.model import AppMode
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.config_override import config_overrides_context
from tests.unit_tests.services.test_workflow_run_agg import make_workflow_runner


def test_service_driver_emits_workflow_span(sqlite_engine: Engine) -> None:
    runner, runs, nodes = make_workflow_runner(sqlite_engine)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    try:
        WorkflowAppRunnerHandler().wrapper(provider.get_tracer(__name__), WorkflowRunAgg.run, runner, None, runs, nodes)
        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].status.status_code == StatusCode.OK
        attributes = spans[0].attributes
        assert attributes is not None
        assert attributes[DifySpanAttributes.WORKFLOW_ID] == runner.application_generate_entity.app_config.workflow_id
        assert attributes[DifySpanAttributes.APP_ID] == runner.application_generate_entity.app_config.app_id
        assert attributes[GenAIAttributes.USER_ID] == runner.application_generate_entity.user_id
        assert (
            attributes[DifySpanAttributes.WORKFLOW_RUN_ID] == runner.application_generate_entity.workflow_execution_id
        )
    finally:
        provider.shutdown()


def test_chat_runner_scope_unwinds_on_error(
    tracer_provider_with_memory_exporter: TracerProvider, memory_span_exporter: InMemorySpanExporter
) -> None:
    @dataclass
    class ChatRunner:
        application_generate_entity: AdvancedChatAppGenerateEntity

    runner = ChatRunner(
        AdvancedChatAppGenerateEntity(
            app_config=WorkflowUIBasedAppConfig(
                tenant_id="tenant", app_id="app", app_mode=AppMode.ADVANCED_CHAT, workflow_id="workflow"
            ),
            task_id="task",
            inputs={},
            files=[],
            stream=True,
            query="",
            user_id="user",
            invoke_from=InvokeFrom.WEB_APP,
            workflow_run_id="run",
        )
    )

    def fail(runner: ChatRunner) -> None:
        ctx = get_logging_context()
        assert ctx.attributes() == {"request_id": "request", "app_id": "app", "workflow_run_id": "run"}
        assert ctx.identity.tenant_id == "tenant"
        raise ValueError("workflow failed")

    with task_logging_context("request"):
        tracer = tracer_provider_with_memory_exporter.get_tracer(__name__)
        with pytest.raises(ValueError, match="workflow failed"):
            WorkflowAppRunnerHandler().wrapper(tracer, fail, runner)
        assert get_logging_context().attributes() == {"request_id": "request"}
    (span,) = memory_span_exporter.get_finished_spans()
    assert span.status.status_code == StatusCode.ERROR
    assert span.attributes is not None
    assert span.attributes["dify.request_id"] == "request"
    assert span.attributes["dify.workflow_run_id"] == "run"
    assert span.attributes["dify.app_id"] == "app"
    assert span.attributes["dify.tenant_id"] == "tenant"
    assert "unknown" not in span.attributes.values()


class TestWorkflowAppRunnerHandler:
    """Core tests for WorkflowAppRunnerHandler"""

    def test_handler_structure_dependencies(self) -> None:
        """
        Verify handler dependencies on WorkflowAppRunner structure.

        Handler depends on:
        - runner.application_generate_entity (WorkflowAppGenerateEntity)
        - entity.app_config (WorkflowAppConfig)
        - entity.user_id, entity.stream
        - app_config.app_id, app_config.tenant_id, app_config.workflow_id

        If these attribute paths change in real types, this test will fail,
        prompting developers to update the handler's attribute access logic.
        """
        from core.app.app_config.entities import WorkflowUIBasedAppConfig
        from core.app.entities.app_invoke_entities import WorkflowAppGenerateEntity

        required_entity_fields = ["user_id", "stream", "app_config"]
        entity_fields = WorkflowAppGenerateEntity.model_fields
        for field in required_entity_fields:
            assert field in entity_fields, f"Handler expects WorkflowAppGenerateEntity.{field} but field is missing"

        required_config_fields = ["app_id", "tenant_id", "workflow_id"]
        config_fields = WorkflowUIBasedAppConfig.model_fields
        for field in required_config_fields:
            assert field in config_fields, f"Handler expects app_config.{field} but field is missing"

    @config_overrides_context(ENABLE_OTEL=True)
    def test_all_span_attributes_set_correctly(
        self,
        tracer_provider_with_memory_exporter: TracerProvider,
        memory_span_exporter: InMemorySpanExporter,
        mock_workflow_runner: MagicMock,
    ) -> None:
        """Verify all span attributes are mapped correctly"""
        handler = WorkflowAppRunnerHandler()
        tracer = tracer_provider_with_memory_exporter.get_tracer(__name__)

        test_app_id = "app-999"
        test_tenant_id = "tenant-888"
        test_user_id = "user-777"
        test_workflow_id = "wf-666"

        mock_workflow_runner.application_generate_entity.user_id = test_user_id
        mock_workflow_runner.application_generate_entity.workflow_execution_id = "run-123"
        mock_workflow_runner.application_generate_entity.stream = False
        mock_workflow_runner.application_generate_entity.app_config.app_id = test_app_id
        mock_workflow_runner.application_generate_entity.app_config.tenant_id = test_tenant_id
        mock_workflow_runner.application_generate_entity.app_config.workflow_id = test_workflow_id

        def runner_run(runner: MagicMock) -> str:
            return "result"

        handler.wrapper(tracer, runner_run, mock_workflow_runner)

        spans = memory_span_exporter.get_finished_spans()
        assert len(spans) == 1
        attrs = spans[0].attributes
        assert attrs is not None

        assert attrs[DifySpanAttributes.APP_ID] == test_app_id
        assert attrs[DifySpanAttributes.TENANT_ID] == test_tenant_id
        assert attrs[GenAIAttributes.USER_ID] == test_user_id
        assert attrs[DifySpanAttributes.WORKFLOW_ID] == test_workflow_id
        assert attrs[DifySpanAttributes.STREAMING] is False
