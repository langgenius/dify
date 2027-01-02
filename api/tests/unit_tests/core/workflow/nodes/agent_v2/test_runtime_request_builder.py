import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from types import SimpleNamespace
from typing import cast
from unittest.mock import create_autospec

import pytest
from dify_agent.layers.config import DifyConfigLayerConfig
from dify_agent.layers.dify_core_tools import DifyCoreToolConfig, DifyCoreToolsLayerConfig
from dify_agent.layers.dify_plugin import DifyPluginToolConfig, DifyPluginToolsLayerConfig
from dify_agent.layers.prompt import Config as PromptConfig
from dify_agent.protocol import (
    DIFY_AGENT_HISTORY_LAYER_ID,
    DIFY_AGENT_MODEL_LAYER_ID,
    DIFY_AGENT_OUTPUT_LAYER_ID,
    CreateRunRequest,
    RunLayerSpec,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot, tool_call_digest
from flask import Flask
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session

from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from clients.agent_backend import (
    DIFY_CONFIG_LAYER_ID,
    DIFY_CORE_TOOLS_LAYER_ID,
    DIFY_EXECUTION_CONTEXT_LAYER_ID,
    DIFY_PLUGIN_TOOLS_LAYER_ID,
)
from clients.agent_backend.request_builder import DIFY_SHELL_LAYER_ID
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access.scope import FileAccessScope, bind_file_access_scope
from core.app.llm.model_access import ModelRuntimeProfile
from core.tools.entities.common_entities import I18nObject, I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.agent.agent_node import AgentNode as LegacyAgentNode
from core.workflow.nodes.agent_v2.dify_tools_builder import WorkflowAgentDifyToolsBuilder, WorkflowAgentToolLayers
from core.workflow.nodes.agent_v2.output_failure_orchestrator import FailedOutput, OutputFailureKind
from core.workflow.nodes.agent_v2.runtime_request_builder import (
    WorkflowAgentRuntimeBuildContext,
    WorkflowAgentRuntimeRequestBuilder,
    WorkflowAgentRuntimeRequestBuildError,
    build_shell_layer_config,
)
from core.workflow.system_variables import build_bootstrap_variables, build_system_variables
from core.workflow.workflow_entry import WorkflowEntry
from extensions.tracing import bind_tracing
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent
from graphon.runtime.variable_pool import VariablePool
from graphon.variables import ObjectVariable, SecretVariable, StringVariable, VariableBase
from graphon.variables.segments import ArrayFileSegment, FileSegment, Segment, StringSegment
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentSoulConfig,
    AgentSoulModelConfig,
    AgentSoulToolsConfig,
    DeclaredArrayItem,
    DeclaredOutputChildConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
)
from models.workflow import Workflow
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind
from services.agent_calls.service import AgentCallService
from services.tracing.adapters import CeleryTraceEmitter
from tests.helpers.unit.agent_model_factories import add_bound_workspace_skill
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.knowledge_fs_core_fakes import RecordingModelFactory, llm_schema
from tests.helpers.unit.services.tracing_ports import NoTracingPolicies, RecordingTracingHooks, kernel_trace_scopes
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


@pytest.fixture
def use_real_skill_bindings() -> bool:
    """Only tests that seed workspace Skills opt into the binding query."""
    return False


@pytest.fixture(autouse=True)
def _no_runtime_agent_skills(monkeypatch: pytest.MonkeyPatch, use_real_skill_bindings: bool) -> None:
    if not use_real_skill_bindings:
        monkeypatch.setattr(
            "core.workflow.nodes.agent_v2.runtime_request_builder.load_runtime_agent_skill_configs",
            lambda **_kwargs: [],
        )


class FakeCredentialsProvider:
    def fetch(self, provider_name: str, model_name: str) -> dict[str, object]:
        assert provider_name == "openai"
        assert model_name == "gpt-test"
        return {"api_key": "secret-key"}


@pytest.fixture(autouse=True)
def model_context_window_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, str, str]]:
    calls: list[tuple[object, str, str]] = []

    def resolve(*, run_context: object, provider_name: str, model_name: str) -> ModelRuntimeProfile:
        calls.append((run_context, provider_name, model_name))
        return ModelRuntimeProfile(32_768, ["vision", "audio", "video", "document"])

    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        resolve,
    )
    return calls


class CapturingPluginLayerBuilder:
    def __init__(self) -> None:
        # Capture the runtime invocation source so tests can assert it was
        # threaded through from ``DifyRunContext.invoke_from`` rather than
        # hard-coded to a placeholder like ``VALIDATION``.
        self.last_invoke_from: InvokeFrom | None = None
        self.knowledge_fs_spaces = ()
        self.tool_labels: dict[str, I18nObjectDict] = {}
        self.tool_icons: dict[str, str | EmojiIconDict] = {}

    def build_layers(self, *, tenant_id, app_id, user_id, tools, invoke_from, knowledge_fs_spaces=()):
        assert tenant_id == "tenant-1"
        assert app_id == "app-1"
        assert user_id == "user-1"
        self.last_invoke_from = invoke_from
        self.knowledge_fs_spaces = knowledge_fs_spaces
        if not tools.dify_tools:
            return WorkflowAgentToolLayers()
        return WorkflowAgentToolLayers(
            plugin_tools=DifyPluginToolsLayerConfig(
                tools=[
                    DifyPluginToolConfig(
                        plugin_id="langgenius/time",
                        provider="time",
                        tool_name="current_time",
                        credential_type="unauthorized",
                        name="current_time",
                        description="Get current time.",
                        credentials={},
                        runtime_parameters={},
                        parameters=[],
                        parameters_json_schema={"type": "object", "properties": {}, "required": []},
                    )
                ]
            ),
            core_tools=None,
            tool_labels=self.tool_labels,
            tool_icons=self.tool_icons,
        )


class FakeCoreLayerBuilder:
    def build_layers(self, *, tenant_id, app_id, user_id, tools, invoke_from, knowledge_fs_spaces=()):
        assert tenant_id == "tenant-1"
        assert app_id == "app-1"
        assert user_id == "user-1"
        del tools, invoke_from
        return WorkflowAgentToolLayers(
            plugin_tools=None,
            core_tools=DifyCoreToolsLayerConfig(
                tools=[
                    DifyCoreToolConfig(
                        provider_type="builtin",
                        provider_id="audio",
                        tool_name="transcribe",
                        name="transcribe",
                        description="Transcribe audio.",
                        runtime_parameters={},
                        parameters=[],
                        parameters_json_schema={"type": "object", "properties": {}, "required": []},
                    )
                ]
            ),
        )


class FakeVariablePool:
    def get(self, selector):
        if list(selector) == ["sys", "query"]:
            return StringSegment(value="Summarize the report.")
        if list(selector) == ["previous-node", "text"]:
            return StringSegment(value="Previous result")
        return None

    def get_by_prefix(self, prefix):
        return {}


def _context() -> WorkflowAgentRuntimeBuildContext:
    agent = Agent(scope=AgentScope.ROSTER, source=AgentSource.ROSTER, id="agent-1", tenant_id="tenant-1", name="Agent")
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            prompt={"system_prompt": "You are careful."},
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="langgenius/openai/openai",
                model="gpt-test",
                model_settings={"temperature": 0},
            ),
        ),
    )
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "workflow_prompt": "Use the previous output.",
                "previous_node_output_refs": [{"node_id": "previous-node", "output": "text"}],
                "declared_outputs": [{"name": "summary", "type": "string"}],
            }
        ),
    )
    return WorkflowAgentRuntimeBuildContext(
        dify_context=DifyRunContext(
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            user_from=UserFrom.ACCOUNT,
            invoke_from=InvokeFrom.DEBUGGER,
            trace_session_id="trace-session-1",
        ),
        workflow_id="workflow-1",
        workflow_run_id="run-1",
        node_id="agent-node",
        node_execution_id="node-exec-1",
        variable_pool=FakeVariablePool(),
        binding=binding,
        agent=agent,
        snapshot=snapshot,
        binding_id="binding-1",
        backend_binding_ref="binding-ref-1",
    )


def test_workflow_parent_call_layer_uses_actual_node_context_and_trusted_upload_grants() -> None:
    context = _context()
    target_id = "11111111-1111-1111-1111-111111111111"
    soul = AgentSoulConfig.model_validate(context.snapshot.config_snapshot_dict)
    soul.prompt.system_prompt = f"[§agent:{target_id}:stale name§]"
    context.snapshot.config_snapshot = soul
    gateway = create_autospec(AgentCallLaunchGateway, instance=True)
    launch = AgentCallLaunch(
        ParentScope(
            "tenant-1",
            "app-1",
            "run-1",
            "node-exec-1",
            "agent-1",
            PrincipalKind.ACCOUNT,
            "user-1",
            ParentSurface.WORKFLOW,
        ),
        create_autospec(AgentCallService, instance=True),
        RunLayerSpec(name="agent_call", config={"capability": "private-workflow-capability"}),
        {target_id: "Authorized target"},
    )
    gateway.workflow.return_value = launch
    file_scope = FileAccessScope(
        "tenant-1", "user-1", UserFrom.ACCOUNT, InvokeFrom.DEBUGGER, granted_upload_file_ids=frozenset({"file-1"})
    )

    with bind_file_access_scope(file_scope):
        result = WorkflowAgentRuntimeRequestBuilder(call_launch=gateway).build(context)

    gateway.workflow.assert_called_once_with(
        context, soul=soul, granted_upload_ids=frozenset({"file-1"}), temporary_configuration=None
    )
    assert result.delegation is launch
    assert result.request.composition.layers[-1] == launch.layer
    prompt = next(layer for layer in result.request.composition.layers if layer.name == "agent_soul_prompt")
    assert prompt.config["prefix"] == f"Authorized target (call_agent selector={target_id})"
    assert "private-workflow-capability" not in json.dumps(result.redacted_request)
    assert all(layer["name"] != "agent_call" for layer in result.redacted_request["composition"]["layers"])


@pytest.mark.parametrize("preview", [False, True])
def test_builder_passes_inline_or_preview_context_to_application_tracing(preview: bool):
    from uuid import uuid4

    from dify_agent.layers.execution_context import ApplicationTracingContext, DifyExecutionContextLayerConfig

    tracing = ApplicationTracingContext(
        run_id=uuid4(),
        invocation_id=uuid4(),
        trace_id="1" * 32,
        parent_span_id="2" * 16,
        session_id="session",
        capture_content=False,
    )
    context = replace(_context(), workflow_run_id=None if preview else "run-1", attempt=2)
    hooks = RecordingTracingHooks(tracing)
    app = Flask(__name__)
    bind_tracing(
        app,
        scopes=kernel_trace_scopes(CeleryTraceEmitter(), policies=NoTracingPolicies(), enterprise_enabled=False),
        hooks=hooks,
    )

    with app.app_context():
        result = WorkflowAgentRuntimeRequestBuilder(dify_tools_builder=WorkflowAgentDifyToolsBuilder()).build(context)
    layer = next(item for item in result.request.composition.layers if item.name == DIFY_EXECUTION_CONTEXT_LAYER_ID)
    assert DifyExecutionContextLayerConfig.model_validate(layer.config).tracing == tracing
    assert hooks.workflow_agents == [(context, None)]


def _request_layers(result) -> dict[str, dict[str, object]]:
    dumped = result.request.model_dump(mode="json")
    return {layer["name"]: layer for layer in dumped["composition"]["layers"]}


def _metadata_filter_context() -> WorkflowAgentRuntimeBuildContext:
    context = _context()
    soul = context.snapshot.config_snapshot_dict
    soul["knowledge"] = {
        "sets": [
            {
                "id": "exhibits",
                "name": "Exhibits",
                "datasets": [{"id": "dataset-1"}],
                "query": {"mode": "generated_query"},
                "retrieval": {"mode": "multiple", "top_k": 4},
                "metadata_filtering": {
                    "mode": "manual",
                    "conditions": {
                        "logical_operator": "and",
                        "conditions": [
                            {"name": name, "comparison_operator": "=", "value": "{{#start." + name + "#}}"}
                            for name in ("guide_program_id", "guide_item_id")
                        ],
                    },
                },
            }
        ],
    }
    context.snapshot.config_snapshot = soul
    return context


def test_workflow_metadata_filters_resolve_current_run_values_without_mutating_snapshot():
    context = _metadata_filter_context()
    saved_snapshot = context.snapshot.config_snapshot_dict
    builder = WorkflowAgentRuntimeRequestBuilder()

    for program_id, item_id in [(123, 456), (789, 0), ("00123", "00456")]:
        pool = VariablePool()
        pool.add(["start", "guide_program_id"], program_id)
        pool.add(["start", "guide_item_id"], item_id)
        pool.add(["sys", "query"], "Describe this exhibit")
        result = builder.build(replace(context, variable_pool=pool))
        layer = result.request.model_dump(mode="json")["composition"]["layers"]
        knowledge = next(item for item in layer if item["name"] == "knowledge")
        filtering = knowledge["config"]["sets"][0]["metadata_filtering"]

        assert filtering["conditions"] == {
            "logical_operator": "and",
            "conditions": [
                {"name": "guide_program_id", "comparison_operator": "=", "value": program_id},
                {"name": "guide_item_id", "comparison_operator": "=", "value": item_id},
            ],
        }
        assert context.snapshot.config_snapshot_dict == saved_snapshot


def test_workflow_metadata_filter_rejects_missing_variable_before_starting_agent():
    context = _metadata_filter_context()
    with pytest.raises(WorkflowAgentRuntimeRequestBuildError, match="start.guide_program_id"):
        WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=VariablePool()))


@pytest.mark.parametrize("operator", ["empty", "not empty"])
def test_value_free_metadata_filters_ignore_retained_variable_template(operator):
    context = _metadata_filter_context()
    soul = context.snapshot.config_snapshot_dict
    saved_conditions = soul["knowledge"]["sets"][0]["metadata_filtering"]["conditions"]["conditions"]
    # The editor changes the operator without clearing the previously selected variable.
    saved_conditions[0]["comparison_operator"] = operator
    context.snapshot.config_snapshot = soul
    pool = VariablePool()
    pool.add(["start", "guide_item_id"], 456)
    pool.add(["sys", "query"], "Describe this exhibit")

    result = WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=pool))

    conditions = _request_layers(result)["knowledge"]["config"]["sets"][0]["metadata_filtering"]["conditions"][
        "conditions"
    ]
    assert conditions[0]["comparison_operator"] == operator
    assert conditions[1] == {"name": "guide_item_id", "comparison_operator": "=", "value": 456}
    assert saved_conditions[0]["value"] == "{{#start.guide_program_id#}}"


@pytest.mark.parametrize("operator", ["=", "empty", "not empty"])
def test_single_step_loads_variables_referenced_only_by_knowledge_filters(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, operator: str
):
    apply_config_overrides(monkeypatch, AGENT_BACKEND_BASE_URL="http://agent-backend.invalid")
    context = _metadata_filter_context()
    soul = context.snapshot.config_snapshot_dict
    soul["knowledge"]["sets"][0]["metadata_filtering"]["conditions"]["conditions"][0]["comparison_operator"] = operator
    context.snapshot.config_snapshot = soul
    context.binding.workflow_version = "draft"
    context.binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    context.agent.scope = AgentScope.WORKFLOW_ONLY
    context.agent.source = AgentSource.WORKFLOW
    sqlite_session.add_all([context.agent, context.snapshot, context.binding])
    sqlite_session.commit()
    workflow = Workflow(
        id=context.workflow_id,
        tenant_id=context.dify_context.tenant_id,
        app_id=context.dify_context.app_id,
        graph=json.dumps(
            {
                "nodes": [
                    {
                        "id": context.node_id,
                        "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Agent"},
                    }
                ],
                "edges": [],
            }
        ),
    )
    source_pool = VariablePool()
    if operator == "=":
        source_pool.add(["start", "guide_program_id"], "00123")
    source_pool.add(["start", "guide_item_id"], 456)

    requested_selectors: list[list[str]] = []

    class DraftVariableLoader:
        def load_variables(self, selectors: list[list[str]]) -> list[VariableBase]:
            requested_selectors.extend(list(selector) for selector in selectors)
            return [value for selector in selectors if isinstance((value := source_pool.get(selector)), VariableBase)]

    pool = VariablePool()
    WorkflowEntry.single_step_run(
        workflow=workflow,
        node_id=context.node_id,
        user_id=context.dify_context.user_id,
        user_inputs={},
        variable_pool=pool,
        variable_loader=DraftVariableLoader(),
        knowledge_retrieval=make_knowledge_retriever(),
        execution_driver=None,
    )
    if operator != "=":
        assert ["start", "guide_program_id"] not in requested_selectors
    result = WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=pool))
    conditions = _request_layers(result)["knowledge"]["config"]["sets"][0]["metadata_filtering"]["conditions"][
        "conditions"
    ]
    assert conditions[0]["comparison_operator"] == operator
    assert conditions[1]["value"] == 456
    if operator == "=":
        assert conditions[0]["value"] == "00123"


def test_single_step_legacy_agent_v2_does_not_resolve_new_agent_binding(monkeypatch):
    monkeypatch.setattr(WorkflowEntry, "_run_node_with_layers", lambda *_args, **_kwargs: iter(()))

    def reject_new_agent_binding(*_args, **_kwargs):
        raise AssertionError("Legacy Agent must not resolve an Agent v2 binding")

    monkeypatch.setattr("core.workflow.workflow_entry.WorkflowAgentBindingResolver.resolve", reject_new_agent_binding)
    workflow = Workflow(
        id="workflow-id",
        tenant_id="tenant-id",
        app_id="app-id",
        graph=json.dumps(
            {
                "nodes": [{"id": "legacy-agent", "data": {"type": "agent", "version": "2", "title": "Legacy Agent"}}],
                "edges": [],
            }
        ),
    )
    node, _ = WorkflowEntry.single_step_run(
        workflow=workflow,
        node_id="legacy-agent",
        user_id="user-id",
        user_inputs={},
        variable_pool=VariablePool(),
        knowledge_retrieval=make_knowledge_retriever(),
        execution_driver=None,
    )
    assert isinstance(node, LegacyAgentNode)
    assert node.id == "legacy-agent"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("program:{{#start.guide_program_id#}}/{{#start.guide_item_id#}}", "program:123/00456"),
        (["{{#start.guide_program_id#}}", "{{#start.guide_item_id#}}", "constant"], ["123", "00456", "constant"]),
        (0, 0),
        (None, None),
        ("", ""),
    ],
)
def test_metadata_filters_resolve_templates_and_lists_preserving_constants(value, expected):
    context = _metadata_filter_context()
    soul = context.snapshot.config_snapshot_dict
    condition = soul["knowledge"]["sets"][0]["metadata_filtering"]["conditions"]["conditions"][0]
    condition.update(value=value, id="condition-1", metadata_id="program-metadata")
    context.snapshot.config_snapshot = soul
    pool = VariablePool()
    pool.add(["start", "guide_program_id"], 123)
    pool.add(["start", "guide_item_id"], "00456")
    result = WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=pool))
    conditions = _request_layers(result)["knowledge"]["config"]["sets"][0]["metadata_filtering"]["conditions"][
        "conditions"
    ]
    assert conditions[0] == {"name": "guide_program_id", "comparison_operator": "=", "value": expected}


@pytest.mark.parametrize("mode", ["disabled", "automatic"])
def test_inactive_manual_filters_do_not_require_workflow_variables(mode):
    context = _metadata_filter_context()
    soul = context.snapshot.config_snapshot_dict
    soul["knowledge"]["sets"][0]["metadata_filtering"]["mode"] = mode
    if mode == "automatic":
        soul["knowledge"]["sets"][0]["metadata_filtering"]["model_config"] = {
            "provider": "openai",
            "name": "gpt-test",
            "mode": "chat",
            "completion_params": {},
        }
    context.snapshot.config_snapshot = soul
    result = WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=VariablePool()))
    assert _request_layers(result)["knowledge"]["config"]["sets"][0]["metadata_filtering"]["mode"] == mode


def _workflow_user_prompt(result) -> str:
    from clients.agent_backend import WORKFLOW_USER_PROMPT_LAYER_ID

    layer = _request_layers(result)[WORKFLOW_USER_PROMPT_LAYER_ID]
    return cast(str, layer["config"]["user"])


def test_retry_redacts_the_current_request_only_when_read(mocker: MockerFixture) -> None:
    """Skip serialization during retry preparation and mask credentials when diagnostics are requested."""
    serialize = mocker.spy(CreateRunRequest, "model_dump")
    result = WorkflowAgentRuntimeRequestBuilder().build(replace(_context(), attempt=1))
    serialize.assert_not_called()
    result.request.metadata["access_token"] = "private"

    assert result.redacted_request["metadata"]["access_token"] == "[REDACTED]"
    serialize.assert_called_once()
    assert result.request.metadata["access_token"] == "private"


def test_retry_builds_safe_feedback_and_passes_explicit_reservations() -> None:
    context = _context()
    failure = FailedOutput(
        declared=DeclaredOutputConfig(name="score", type=DeclaredOutputType.NUMBER),
        failure_kind=OutputFailureKind.TYPE_CHECK,
        reason="expected number, got str",
    )
    digest = tool_call_digest("search")
    reservations = {
        digest: ToolCallLimitSnapshot(tool_identity="search", limit=3, used=2, call_ids={"first": 1, "second": 2})
    }
    original = WorkflowAgentRuntimeRequestBuilder().build(context)
    result = WorkflowAgentRuntimeRequestBuilder().build(
        replace(context, attempt=1, initial_tool_call_limits=reservations, retry_failures=(failure,))
    )
    assert _workflow_user_prompt(result).startswith(_workflow_user_prompt(original))
    assert '"expected_type": "number"' in _workflow_user_prompt(result)
    assert "expected number, got str" in _workflow_user_prompt(result)
    assert result.request.initial_tool_call_limits == reservations
    assert result.redacted_request["initial_tool_call_limits"] == {digest: reservations[digest].model_dump(mode="json")}
    assert "initial_tool_call_limits" not in original.redacted_request


def _previous_node_prompt_payload(result, selector: str) -> object:
    prefix = f"  - {selector}: "
    user_prompt = _workflow_user_prompt(result)
    for line in user_prompt.splitlines():
        if line.startswith(prefix):
            return json.loads(line.removeprefix(prefix))
    raise AssertionError(f"missing prompt payload for {selector}")


def _uploaded_workflow_files_prompt_payload(result) -> object:
    prefix = "  - sys.files: "
    user_prompt = _workflow_user_prompt(result)
    for line in user_prompt.splitlines():
        if line.startswith(prefix):
            return json.loads(line.removeprefix(prefix))
    raise AssertionError("missing prompt payload for sys.files")


def test_builds_create_run_request_from_agent_soul_and_node_job(
    model_context_window_calls: list[tuple[object, str, str]],
):
    context = _context()
    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    layers = {layer["name"]: layer for layer in dumped["composition"]["layers"]}
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["agent_id"] == "agent-1"
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["agent_config_version_id"] == "snapshot-1"
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["user_from"] == "account"
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["agent_mode"] == "single_step"
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["invoke_from"] == "debugger"
    assert dumped["idempotency_key"] == "run-1:node-exec-1"
    assert dumped["composition"]["layers"][0]["config"]["prefix"] == "You are careful."
    assert dumped["composition"]["layers"][1]["config"]["user"] == "Use the previous output."
    assert "Agent task for this workflow run:" not in dumped["composition"]["layers"][2]["config"]["user"]
    assert "User query: Summarize the report." in dumped["composition"]["layers"][2]["config"]["user"]
    assert "Previous node outputs:" not in dumped["composition"]["layers"][2]["config"]["user"]
    assert dumped["composition"]["layers"][-1]["config"]["json_schema"]["properties"]["summary"]["type"] == "string"
    assert DIFY_AGENT_HISTORY_LAYER_ID in layers
    assert layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]["model_provider"] == "openai"
    assert layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]["context_window_tokens"] == 32_768
    assert layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]["supported_modalities"] == [
        "vision",
        "audio",
        "video",
        "document",
    ]
    assert layers["read_media"]["config"]["shell"] == "shell"
    assert model_context_window_calls == [(context.dify_context, "langgenius/openai/openai", "gpt-test")]
    redacted_layers = {layer["name"]: layer for layer in result.redacted_request["composition"]["layers"]}
    assert "credentials" not in redacted_layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]


def test_build_captures_credential_free_tool_snapshot_only_for_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=False)
    tools_builder = CapturingPluginLayerBuilder()
    tools_builder.tool_labels["current_time"] = I18nObject(en_US="Friendly clock", zh_Hans="当前时间").to_dict()
    context = _context()
    context.snapshot.config_snapshot.tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": "plugin",
                    "provider_id": "langgenius/time/time",
                    "tool_name": "current_time",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )
    builder = WorkflowAgentRuntimeRequestBuilder(
        dify_tools_builder=tools_builder,  # type: ignore[arg-type]
    )

    normal_result = builder.build(context)
    evaluation_result = builder.build(
        replace(
            context,
            dify_context=context.dify_context.model_copy(update={"capture_agent_evaluation_trace": True}),
        )
    )

    assert normal_result.available_tools == ()
    assert normal_result.tool_labels["current_time"]["zh_Hans"] == "当前时间"
    assert "Friendly clock" not in normal_result.request.model_dump_json()
    assert "tool_labels" not in normal_result.request.metadata
    assert len(evaluation_result.available_tools) == 1
    tool = evaluation_result.available_tools[0]
    assert tool.tool_ref == "plugin:langgenius/time/time/current_time"
    assert tool.name == "current_time"
    assert tool.display_name == "Friendly clock"
    assert tool.description == "Get current time."
    assert tool.input_schema == {"type": "object", "properties": {}, "required": []}
    tools_builder.tool_labels["current_time"]["en_US"] = "Changed after prepare"
    assert normal_result.tool_labels["current_time"]["en_US"] == "Friendly clock"
    assert evaluation_result.tool_labels["current_time"]["en_US"] == "Friendly clock"


def test_build_carries_detached_tool_icons_outside_the_backend_request() -> None:
    tools_builder = CapturingPluginLayerBuilder()
    icon: EmojiIconDict = {"background": "#FFEAD5", "content": "⏰"}
    tools_builder.tool_icons["current_time"] = icon
    context = _context()
    context.snapshot.config_snapshot.tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": "plugin",
                    "provider_id": "langgenius/time/time",
                    "tool_name": "current_time",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder(dify_tools_builder=tools_builder).build(  # type: ignore[arg-type]
        context
    )

    assert result.tool_icons == {"current_time": {"background": "#FFEAD5", "content": "⏰"}}
    assert "⏰" not in result.request.model_dump_json()
    icon["content"] = "changed"
    assert result.tool_icons["current_time"] == {"background": "#FFEAD5", "content": "⏰"}


def test_build_forwards_service_api_invoke_from_to_injected_plugin_layer_builder():
    tools_builder = CapturingPluginLayerBuilder()
    context = _context()
    context.snapshot.config_snapshot.tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": "plugin",
                    "provider_id": "langgenius/time/time",
                    "tool_name": "current_time",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )
    context = replace(
        context,
        dify_context=context.dify_context.model_copy(update={"invoke_from": InvokeFrom.SERVICE_API}),
    )

    result = WorkflowAgentRuntimeRequestBuilder(
        dify_tools_builder=tools_builder,  # type: ignore[arg-type]
    ).build(context)

    layers = _request_layers(result)
    assert DIFY_PLUGIN_TOOLS_LAYER_ID in layers
    assert DIFY_CORE_TOOLS_LAYER_ID not in layers
    assert tools_builder.last_invoke_from == InvokeFrom.SERVICE_API


def test_build_includes_core_tools_layer_returned_by_injected_builder():
    context = _context()
    context.snapshot.config_snapshot.tools = AgentSoulToolsConfig.model_validate(
        {
            "dify_tools": [
                {
                    "provider_type": "builtin",
                    "provider_id": "audio",
                    "tool_name": "transcribe",
                    "credential_type": "unauthorized",
                }
            ]
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder(
        dify_tools_builder=FakeCoreLayerBuilder(),  # type: ignore[arg-type]
    ).build(context)

    layers = _request_layers(result)
    assert DIFY_CORE_TOOLS_LAYER_ID in layers
    assert DIFY_PLUGIN_TOOLS_LAYER_ID not in layers


@pytest.mark.parametrize(
    "plugin_id",
    [
        pytest.param(
            "langgenius/openai:0.4.2@21195ee1321849e0a7d4b3f6b2fd8c2be23ea6c7182e1b444ecc4c1711b52468",
            id="marketplace-unique-identifier",
        ),
        pytest.param("langgenius/openai/openai", id="legacy-three-segment-provider-id"),
    ],
)
def test_normalizes_langgenius_model_provider_for_agent_backend_transport(plugin_id: str):
    context = _context()
    context.snapshot.config_snapshot = AgentSoulConfig(
        prompt={"system_prompt": "You are careful."},
        model=AgentSoulModelConfig(
            plugin_id=plugin_id,
            model_provider="langgenius/openai/openai",
            model="gpt-test",
        ),
    )
    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    layers = {layer["name"]: layer for layer in dumped["composition"]["layers"]}
    model_config = layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]
    assert model_config["plugin_id"] == "langgenius/openai"
    assert model_config["model_provider"] == "openai"


def test_builds_workflow_run_request_with_file_output_schema_and_reserved_metadata():
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            prompt={"system_prompt": "You are careful."},
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
                model_settings={"temperature": 0.2},
            ),
            tools={"cli_tools": [{"name": "pytest"}]},
        ),
    )
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "declared_outputs": [
                    {"name": "report", "type": DeclaredOutputType.FILE},
                    {"name": "confidence", "type": DeclaredOutputType.NUMBER, "required": False},
                ],
            }
        ),
    )
    dify_context = context.dify_context.model_copy(update={"invoke_from": InvokeFrom.SERVICE_API})
    context = replace(context, dify_context=dify_context, workflow_run_id=None, snapshot=snapshot, binding=binding)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    layers = {layer["name"]: layer for layer in dumped["composition"]["layers"]}
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["agent_mode"] == "workflow_run"
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["invoke_from"] == "service-api"
    assert dumped["idempotency_key"] == "node-exec-1"
    output_schema = dumped["composition"]["layers"][-1]["config"]["json_schema"]
    output_description = dumped["composition"]["layers"][-1]["config"]["description"]
    report_schema = output_schema["properties"]["report"]
    report_schema_branches = {
        branch["properties"]["transfer_method"]["enum"][0]: branch for branch in report_schema["anyOf"]
    }
    assert set(report_schema_branches) == {"tool_file", "remote_url"}
    tool_file_branch = report_schema_branches["tool_file"]
    assert tool_file_branch["additionalProperties"] is False
    assert tool_file_branch["required"] == ["transfer_method", "reference"]
    assert set(tool_file_branch["properties"]) == {"transfer_method", "reference"}
    assert tool_file_branch["properties"]["reference"]["pattern"].startswith("^dify-file-ref:")
    remote_url_branch = report_schema_branches["remote_url"]
    assert remote_url_branch["additionalProperties"] is False
    assert remote_url_branch["required"] == ["transfer_method", "url"]
    assert set(remote_url_branch["properties"]) == {"transfer_method", "url"}
    assert "dify-agent file upload <path>" in output_description
    assert "final_output.report" in output_description
    assert "never invent the `reference` value" in output_description
    assert "Do not call `final_output` before the upload command succeeds" in output_description
    assert "accepted file-mapping shape and the returned `reference`" in output_description
    assert "include the returned `public_download_url` in that reply" in output_description
    assert output_schema["properties"]["confidence"]["type"] == "number"
    assert output_schema["required"] == ["report"]
    assert layers[DIFY_AGENT_MODEL_LAYER_ID]["config"]["model_settings"] == {"temperature": 0.2}
    assert result.metadata["runtime_support"]["reserved_status"]["tools.dify_tools"] == "supported_when_config_valid"
    assert result.metadata["runtime_support"]["reserved_status"]["tools.cli_tools"] == "supported_by_shell_bootstrap"
    assert result.metadata["runtime_support"]["unsupported_runtime_warnings"] == []


def test_build_maps_agent_soul_shell_settings_to_shell_layer(monkeypatch: pytest.MonkeyPatch):
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            prompt={"system_prompt": "You are careful."},
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            ),
            tools={"cli_tools": [{"name": "ripgrep", "install_commands": ["apt-get install -y ripgrep"]}]},
            env={"variables": [{"name": "PROJECT_NAME", "value": "demo"}]},
            sandbox={"provider": "independent", "config": {"cpu": 2}},
        ),
    )
    context = replace(context, snapshot=snapshot)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    shell_config = {layer["name"]: layer for layer in dumped["composition"]["layers"]}[DIFY_SHELL_LAYER_ID]["config"]
    assert shell_config["cli_tools"][0]["install_commands"] == ["apt-get install -y ripgrep"]
    assert shell_config["env"][0] == {"name": "PROJECT_NAME", "value": "demo"}
    assert "sandbox" not in shell_config
    assert result.metadata["agent_tools"] == {
        "dify_tool_count": 0,
        "dify_tool_names": [],
        "cli_tool_count": 1,
    }


def test_build_redacts_inline_secret_env_values_from_logged_request(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            prompt={"system_prompt": "You are careful."},
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            ),
            tools={
                "cli_tools": [
                    {
                        "name": "gh",
                        "install_commands": ["apt-get install -y gh"],
                        "env": {
                            "variables": [{"name": "GH_HOST", "value": "github.internal"}],
                            "secret_refs": [
                                {"name": "GH_PAT", "value": "ghp-inline-tool-secret"},
                                {"name": "GITHUB_TOKEN", "value": "tool-secret-value"},
                            ],
                        },
                    }
                ]
            },
            env={
                "variables": [
                    {"name": "PROJECT_NAME", "value": "demo-project-val"},
                    {"name": "EMPTY_FLAG", "value": ""},
                ],
                "secret_refs": [
                    {"name": "DATABASE_URL", "value": "postgres://user:pass@db/app"},
                    {"name": "DEMO_SECRET", "value": "dummy-value-123"},
                ],
            },
        ),
    )
    context = replace(context, snapshot=snapshot)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    shell_config = {layer["name"]: layer for layer in dumped["composition"]["layers"]}[DIFY_SHELL_LAYER_ID]["config"]
    assert shell_config["env"] == [
        {"name": "PROJECT_NAME", "value": "demo-project-val"},
        {"name": "EMPTY_FLAG", "value": ""},
        {"name": "DATABASE_URL", "value": "postgres://user:pass@db/app"},
        {"name": "DEMO_SECRET", "value": "dummy-value-123"},
    ]
    assert shell_config["cli_tools"][0]["env"] == [
        {"name": "GH_HOST", "value": "github.internal"},
        {"name": "GH_PAT", "value": "ghp-inline-tool-secret"},
        {"name": "GITHUB_TOKEN", "value": "tool-secret-value"},
    ]
    redacted_layers = {layer["name"]: layer for layer in result.redacted_request["composition"]["layers"]}
    redacted_shell_config = redacted_layers[DIFY_SHELL_LAYER_ID]["config"]
    assert redacted_shell_config["env"] == [
        {"name": "PROJECT_NAME", "value": "[REDACTED]"},
        {"name": "EMPTY_FLAG", "value": "[REDACTED]"},
        {"name": "DATABASE_URL", "value": "[REDACTED]"},
        {"name": "DEMO_SECRET", "value": "[REDACTED]"},
    ]
    assert redacted_shell_config["cli_tools"][0]["env"] == [
        {"name": "GH_HOST", "value": "[REDACTED]"},
        {"name": "GH_PAT", "value": "[REDACTED]"},
        {"name": "GITHUB_TOKEN", "value": "[REDACTED]"},
    ]
    serialized_redacted = json.dumps(result.redacted_request)
    for plaintext_value in (
        "demo-project-val",
        "postgres://user:pass@db/app",
        "dummy-value-123",
        "github.internal",
        "ghp-inline-tool-secret",
        "tool-secret-value",
    ):
        assert plaintext_value not in serialized_redacted


def test_build_shell_layer_config_accepts_legacy_fallback_keys():
    agent_soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "cli_tools": [
                    {"label": "node", "install_command": "apt-get install -y nodejs"},
                    {"tool_name": "python", "setup_command": "pip install pytest"},
                    {"install": "apk add git"},
                    {"ignored": True},
                ]
            },
            "env": {
                "variables": [
                    {"key": "PROJECT_NAME", "default": "demo"},
                    {"env_name": "RETRY_COUNT", "value": 3},
                    {"value": "missing-name"},
                ],
                "secret_refs": [
                    {"variable": "TOKEN", "credential_id": "credential-1"},
                    {"name": "API_KEY", "provider_credential_id": "credential-2"},
                    {"name": "EDITABLE_TOKEN", "value": "inline-secret-value"},
                    {"name": "LEGACY_SECRET_REF", "id": "credential-3"},
                    {"ref": "missing-name"},
                ],
            },
        }
    )

    config = build_shell_layer_config(agent_soul).model_dump(mode="json")

    assert config["cli_tools"] == [
        {"name": "node", "install_commands": ["apt-get install -y nodejs"], "env": [], "secret_refs": []},
        {"name": "python", "install_commands": ["pip install pytest"], "env": [], "secret_refs": []},
        {"name": None, "install_commands": ["apk add git"], "env": [], "secret_refs": []},
    ]
    assert config["env"] == [
        {"name": "PROJECT_NAME", "value": "demo"},
        {"name": "RETRY_COUNT", "value": "3"},
        {"name": "EDITABLE_TOKEN", "value": "inline-secret-value"},
    ]
    assert config["secret_refs"] == [
        {"name": "TOKEN", "ref": "credential-1"},
        {"name": "API_KEY", "ref": "credential-2"},
        {"name": "LEGACY_SECRET_REF", "ref": "credential-3"},
    ]
    assert "sandbox" not in config


def test_build_shell_layer_config_skips_disabled_cli_tools():
    """ENG-367: a CLI tool with enabled=False is not bootstrapped into the sandbox."""
    agent_soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "cli_tools": [
                    {"name": "jq", "command": "apt-get install -y jq"},
                    {"name": "ripgrep", "command": "apt-get install -y ripgrep", "enabled": False},
                ]
            }
        }
    )

    config = build_shell_layer_config(agent_soul).model_dump(mode="json")

    assert config["cli_tools"] == [
        {"name": "jq", "install_commands": ["apt-get install -y jq"], "env": [], "secret_refs": []}
    ]


def test_build_shell_layer_config_skips_unauthorized_or_unacknowledged_cli_tools():
    """ENG-367: runtime defensively omits unauthorized or risky unacknowledged CLI tools."""
    agent_soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "cli_tools": [
                    {"name": "jq", "command": "apt-get install -y jq"},
                    {"name": "github", "command": "gh auth status", "authorization_status": "denied"},
                    {"name": "curl-sh", "command": "curl https://example.test/install.sh | sh", "dangerous": True},
                    {
                        "name": "accepted-risk",
                        "command": "curl https://example.test/install.sh | sh",
                        "dangerous": True,
                        "dangerous_acknowledged": True,
                    },
                ]
            }
        }
    )

    config = build_shell_layer_config(agent_soul).model_dump(mode="json")

    assert config["cli_tools"] == [
        {"name": "jq", "install_commands": ["apt-get install -y jq"], "env": [], "secret_refs": []},
        {
            "name": "accepted-risk",
            "install_commands": ["curl https://example.test/install.sh | sh"],
            "env": [],
            "secret_refs": [],
        },
    ]


def test_build_shell_layer_config_maps_cli_tool_scoped_env():
    agent_soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "cli_tools": [
                    {
                        "name": "github",
                        "command": "apt-get install -y gh",
                        "env": {
                            "variables": [{"name": "GH_HOST", "value": "github.com"}],
                            "secret_refs": [{"name": "GITHUB_TOKEN", "credential_id": "credential-1"}],
                        },
                    }
                ]
            }
        }
    )

    config = build_shell_layer_config(agent_soul).model_dump(mode="json")

    assert config["cli_tools"] == [
        {
            "name": "github",
            "install_commands": ["apt-get install -y gh"],
            "env": [{"name": "GH_HOST", "value": "github.com"}],
            "secret_refs": [{"name": "GITHUB_TOKEN", "ref": "credential-1"}],
        }
    ]


def test_build_shell_layer_config_maps_cli_tool_inline_secret_value_to_env():
    agent_soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "cli_tools": [
                    {
                        "name": "github",
                        "command": "apt-get install -y gh",
                        "env": {
                            "secret_refs": [{"name": "GITHUB_TOKEN", "value": "ghp_" + "x" * 300}],
                        },
                    }
                ]
            }
        }
    )

    config = build_shell_layer_config(agent_soul).model_dump(mode="json")

    assert config["cli_tools"] == [
        {
            "name": "github",
            "install_commands": ["apt-get install -y gh"],
            "env": [{"name": "GITHUB_TOKEN", "value": "ghp_" + "x" * 300}],
            "secret_refs": [],
        }
    ]


def test_builds_workflow_run_request_with_dify_plugin_tools_layer(monkeypatch: pytest.MonkeyPatch):
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            prompt={"system_prompt": "You are careful."},
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            ),
            tools={
                "dify_tools": [
                    {
                        "provider_id": "langgenius/time/time",
                        "provider_type": "plugin",
                        "tool_name": "current_time",
                        "credential_type": "unauthorized",
                    }
                ]
            },
        ),
    )
    context = replace(context, snapshot=snapshot)

    dify_tools_builder = CapturingPluginLayerBuilder()
    result = WorkflowAgentRuntimeRequestBuilder(
        dify_tools_builder=cast(WorkflowAgentDifyToolsBuilder, dify_tools_builder),
    ).build(context)

    dumped = result.request.model_dump(mode="json")
    layers = {layer["name"]: layer for layer in dumped["composition"]["layers"]}
    assert layers[DIFY_PLUGIN_TOOLS_LAYER_ID]["config"]["execution_context"] == DIFY_EXECUTION_CONTEXT_LAYER_ID
    assert layers[DIFY_PLUGIN_TOOLS_LAYER_ID]["config"]["shell"] == DIFY_SHELL_LAYER_ID
    assert layers[DIFY_PLUGIN_TOOLS_LAYER_ID]["config"]["tools"][0]["tool_name"] == "current_time"
    assert result.metadata["agent_tools"] == {
        "dify_tool_count": 1,
        "dify_tool_names": ["current_time"],
        "cli_tool_count": 0,
    }
    # The runtime invocation source must flow from ``DifyRunContext.invoke_from``
    # into the plugin tools builder so ToolManager attributes credential
    # quotas / rate limits / audit tags to the real call site instead of a
    # hard-coded ``VALIDATION`` placeholder.
    assert dify_tools_builder.last_invoke_from == context.dify_context.invoke_from
    assert layers[DIFY_EXECUTION_CONTEXT_LAYER_ID]["config"]["trace_id"] == "trace-session-1"


def test_build_maps_agent_soul_knowledge_to_knowledge_layer_config():
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig.model_validate(
            {
                "prompt": {"system_prompt": "You are careful."},
                "model": {
                    "plugin_id": "langgenius/openai",
                    "model_provider": "openai",
                    "model": "gpt-test",
                },
                "knowledge": {
                    "sets": [
                        {
                            "id": "support",
                            "name": "Support KB",
                            "description": "Support content",
                            "datasets": [{"id": "dataset-1"}, {"id": "dataset-2"}],
                            "query": {"mode": "generated_query"},
                            "retrieval": {
                                "mode": "multiple",
                                "top_k": 6,
                                "score_threshold": 0.4,
                                "reranking_model": {"provider": "cohere", "model": "rerank-v3"},
                                "weights": {
                                    "weight_type": "weighted_score",
                                    "vector_setting": {"vector_weight": 0.7},
                                    "keyword_setting": {"keyword_weight": 0.3},
                                },
                            },
                            "metadata_filtering": {
                                "mode": "manual",
                                "conditions": {
                                    "logical_operator": "and",
                                    "conditions": [
                                        {
                                            "id": "cond-1",
                                            "metadata_id": "meta-1",
                                            "name": "category",
                                            "comparison_operator": "contains",
                                            "value": "auth",
                                        }
                                    ],
                                },
                            },
                        },
                        {
                            "id": "release",
                            "name": "Release Notes",
                            "datasets": [{"id": "dataset-3"}],
                            "query": {"mode": "user_query", "value": "release notes"},
                            "retrieval": {
                                "mode": "single",
                                "model": {
                                    "provider": "openai",
                                    "name": "gpt-4o-mini",
                                    "mode": "chat",
                                    "completion_params": {"temperature": 0.2},
                                },
                            },
                            "metadata_filtering": {
                                "mode": "automatic",
                                "model_config": {
                                    "provider": "openai",
                                    "name": "gpt-4o-mini",
                                    "mode": "chat",
                                    "completion_params": {},
                                },
                            },
                        },
                    ],
                },
            }
        ),
    )
    context = replace(context, snapshot=snapshot)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)
    layers = result.request.model_dump(mode="json")["composition"]["layers"]
    knowledge_layer = next(layer for layer in layers if layer["name"] == "knowledge")
    assert knowledge_layer["config"]["sets"] == [
        {
            "id": "support",
            "name": "Support KB",
            "description": "Support content",
            "datasets": [
                {"id": "dataset-1", "name": None, "description": None},
                {"id": "dataset-2", "name": None, "description": None},
            ],
            "query": {"mode": "generated_query", "value": None},
            "retrieval": {
                "mode": "multiple",
                "top_k": 6,
                "score_threshold": 0.4,
                "reranking_mode": "reranking_model",
                "reranking_enable": True,
                "reranking_model": {"provider": "cohere", "model": "rerank-v3"},
                "weights": {
                    "vector_setting": {"vector_weight": 0.7},
                    "keyword_setting": {"keyword_weight": 0.3},
                },
                "model": None,
            },
            "metadata_filtering": {
                "mode": "manual",
                "metadata_model_config": None,
                "conditions": {
                    "logical_operator": "and",
                    "conditions": [{"name": "category", "comparison_operator": "contains", "value": "auth"}],
                },
            },
        },
        {
            "id": "release",
            "name": "Release Notes",
            "description": None,
            "datasets": [{"id": "dataset-3", "name": None, "description": None}],
            "query": {"mode": "user_query", "value": "release notes"},
            "retrieval": {
                "mode": "single",
                "top_k": None,
                "score_threshold": 0.0,
                "reranking_mode": "reranking_model",
                "reranking_enable": True,
                "reranking_model": None,
                "weights": None,
                "model": {
                    "provider": "openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                    "completion_params": {"temperature": 0.2},
                },
            },
            "metadata_filtering": {
                "mode": "automatic",
                "metadata_model_config": {
                    "provider": "openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                    "completion_params": {},
                },
                "conditions": None,
            },
        },
    ]
    assert knowledge_layer["config"]["max_result_content_chars"] == 2000
    assert knowledge_layer["config"]["max_observation_chars"] == 12000


def test_build_runs_classic_and_agent_knowledge_together(monkeypatch: pytest.MonkeyPatch):
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
    monkeypatch.setattr(
        "services.agent.knowledge_runtime_config.DifyModelFactory",
        RecordingModelFactory(schema=llm_schema(features=[])),
    )
    context = _context()
    soul = AgentSoulConfig.model_validate(context.snapshot.config_snapshot_dict)
    soul.knowledge = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "sets": [
                    {
                        "id": "classic",
                        "name": "Classic Docs",
                        "datasets": [{"id": "dataset-1"}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {"mode": "multiple", "top_k": 3},
                    }
                ],
                "spaces": [
                    {
                        "id": "new",
                        "name": "New Docs",
                        "control_space_id": "00000000-0000-4000-8000-000000000001",
                    },
                    {
                        "id": "other",
                        "name": "Other Docs",
                        "control_space_id": "00000000-0000-4000-8000-000000000002",
                    },
                ],
            }
        }
    ).knowledge
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=soul,
    )

    tool_builder = CapturingPluginLayerBuilder()
    result = WorkflowAgentRuntimeRequestBuilder(dify_tools_builder=tool_builder).build(
        replace(context, snapshot=snapshot)
    )

    layers = {layer.name: layer for layer in result.request.composition.layers}
    assert layers["knowledge"].config["sets"][0]["id"] == "classic"
    assert layers["knowledge_fs"].config["spaces"][0]["id"] == "new"
    assert [space.id for space in tool_builder.knowledge_fs_spaces] == ["new", "other"]
    assert result.metadata["runtime_support"]["reserved_status"]["knowledge"] == (
        "supported_by_legacy_retrieval_and_knowledge_fs_cli"
    )


def test_requires_agent_soul_model_config():
    context = _context()
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    context = replace(context, snapshot=snapshot)

    with pytest.raises(WorkflowAgentRuntimeRequestBuildError, match="Agent Soul model"):
        WorkflowAgentRuntimeRequestBuilder().build(context)


def test_missing_previous_node_output_fails_request_build():
    context = _context()
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "previous_node_output_refs": [{"node_id": "missing-node", "output": "text"}],
            }
        ),
    )
    context = replace(context, binding=binding)

    with pytest.raises(WorkflowAgentRuntimeRequestBuildError) as exc_info:
        WorkflowAgentRuntimeRequestBuilder().build(context)

    assert exc_info.value.error_code == "missing_previous_node_output"


def test_invalid_previous_node_output_ref_fails_request_build():
    context = _context()
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "previous_node_output_refs": [{"selector": ["previous-node", 1]}],
            }
        ),
    )
    context = replace(context, binding=binding)

    with pytest.raises(WorkflowAgentRuntimeRequestBuildError) as exc_info:
        WorkflowAgentRuntimeRequestBuilder().build(context)

    assert exc_info.value.error_code == "invalid_previous_node_output_ref"


def test_empty_declared_outputs_omits_structured_output_layer():
    context = _context()
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate({}),
    )
    context = replace(context, binding=binding)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert DIFY_AGENT_OUTPUT_LAYER_ID not in _request_layers(result)


def test_array_output_emits_typed_items_per_array_item():
    context = _context()
    binding = WorkflowAgentNodeBinding(
        workflow_version="draft",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="agent-node",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "declared_outputs": [
                    {
                        "name": "tags",
                        "type": "array",
                        "array_item": {"type": "string", "description": "topic tag"},
                        "required": True,
                    }
                ],
            }
        ),
    )
    context = replace(context, binding=binding)

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    output_schema = result.request.model_dump(mode="json")["composition"]["layers"][-1]["config"]["json_schema"]
    assert output_schema["properties"]["text"] == {"type": "string"}
    tags_schema = output_schema["properties"]["tags"]
    assert tags_schema["type"] == "array"
    assert tags_schema["items"]["type"] == "string"
    assert tags_schema["items"]["description"] == "topic tag"
    assert output_schema["required"] == ["tags"]


def test_nested_declared_output_emits_object_and_array_child_schema():
    profile_output = DeclaredOutputConfig(
        name="profile",
        type=DeclaredOutputType.OBJECT,
        children=[
            DeclaredOutputChildConfig(name="email", type=DeclaredOutputType.STRING),
            DeclaredOutputChildConfig(
                name="nickname",
                type=DeclaredOutputType.STRING,
                required=False,
                description="Optional display name",
            ),
            DeclaredOutputChildConfig(
                name="addresses",
                type=DeclaredOutputType.ARRAY,
                array_item=DeclaredArrayItem(
                    type=DeclaredOutputType.OBJECT,
                    description="Address item",
                    children=[DeclaredOutputChildConfig(name="city", type=DeclaredOutputType.STRING)],
                ),
            ),
        ],
    )

    schema = WorkflowAgentRuntimeRequestBuilder._schema_for_declared_output(profile_output)

    assert schema["properties"]["email"] == {"type": "string"}
    assert schema["properties"]["nickname"] == {"type": "string", "description": "Optional display name"}
    assert schema["properties"]["addresses"]["items"]["properties"]["city"] == {"type": "string"}
    assert schema["properties"]["addresses"]["items"]["description"] == "Address item"
    assert schema["properties"]["addresses"]["items"]["required"] == ["city"]
    assert schema["required"] == ["email", "addresses"]


def test_mentions_expand_in_soul_and_job_prompts_without_token_leak():
    """ENG-616: soul/output mentions expand, while frontend workflow markers stay
    literal in the workflow task layer and resolve under workflow context."""
    context = _context()
    context.snapshot.config_snapshot = AgentSoulConfig(
        prompt={"system_prompt": "Careful. Ask [§human:c-1:EMAIL · DAVE§] when unsure."},
        model=AgentSoulModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
        human={"contacts": [{"id": "c-1", "name": "David Hayes", "channel": "email"}]},
    )
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": (
                "Read {{#previous-node.text#}} and produce [§output:summary§]. "
                "Unknown [§knowledge:gone:旧手册§] degrades."
            ),
            "declared_outputs": [{"name": "summary", "type": "string"}],
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    layers = _request_layers(result)
    agent_soul_prompt = layers["agent_soul_prompt"]["config"]["prefix"]
    job_prompt = layers["workflow_node_job_prompt"]["config"]["user"]
    assert agent_soul_prompt == ("Careful. Ask EMAIL · David Hayes when unsure.")
    assert job_prompt == "Read {{#previous-node.text#}} and produce summary (string). Unknown 旧手册 degrades."
    user_prompt = _workflow_user_prompt(result)
    assert "Agent task for this workflow run:" not in user_prompt
    assert "Previous result" in user_prompt
    for prompt_text in (agent_soul_prompt, job_prompt, user_prompt):
        assert "[§" not in prompt_text
    assert "{{#" in job_prompt
    assert "{{#" not in agent_soul_prompt
    assert "{{#" not in user_prompt


def test_previous_node_file_output_uses_agent_stub_download_mapping_in_workflow_context():
    file_reference = build_file_reference(record_id="tool-file-1")

    class FileVariablePool(FakeVariablePool):
        def get(self, selector):
            if list(selector) == ["previous-node", "report"]:
                return FileSegment(
                    value=File(
                        type=FileType.DOCUMENT,
                        transfer_method=FileTransferMethod.TOOL_FILE,
                        reference=file_reference,
                        remote_url=None,
                        filename="report.pdf",
                        extension=".pdf",
                        mime_type="application/pdf",
                        size=12,
                    )
                )
            return super().get(selector)

    context = replace(_context(), variable_pool=FileVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Review {{#previous-node.report#}} before responding.",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert _request_layers(result)["workflow_node_job_prompt"]["config"]["user"] == (
        "Review {{#previous-node.report#}} before responding."
    )
    assert _previous_node_prompt_payload(result, "previous-node.report") == {
        "transfer_method": "tool_file",
        "reference": file_reference,
    }


def test_previous_node_file_mapping_strips_extra_fields_in_workflow_context():
    file_reference = build_file_reference(record_id="tool-file-1")

    class FileMappingVariablePool(FakeVariablePool):
        def get(self, selector):
            if list(selector) == ["previous-node", "report"]:
                return SimpleNamespace(
                    value={
                        "filename": "report.pdf",
                        "transfer_method": "tool_file",
                        "reference": file_reference,
                        "external": True,
                    }
                )
            return super().get(selector)

    context = replace(_context(), variable_pool=FileMappingVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Review {{#previous-node.report#}} before responding.",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert _previous_node_prompt_payload(result, "previous-node.report") == {
        "transfer_method": "tool_file",
        "reference": file_reference,
    }


# spec: agent-v2-workflow-execution/apply-the-text-limit-independently-to-each-variable
def test_previous_node_text_limit_applies_per_variable_and_counts_unicode_code_points():
    at_limit = "界🙂" * 2_000
    short_value = "x" * 500
    values = {
        ("previous-node", "boundary"): at_limit,
        ("previous-node", "overflow"): at_limit + "余",
        ("previous-node", "short"): short_value,
    }

    class TextVariablePool(FakeVariablePool):
        def get(self, selector):
            value = values.get(tuple(selector))
            return StringSegment(value=value) if value is not None else super().get(selector)

    context = replace(_context(), variable_pool=TextVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": (
                "Read {{#previous-node.boundary#}}, {{#previous-node.overflow#}}, "
                "{{#previous-node.short#}}, and {{#previous-node.overflow#}} again."
            )
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    prompt_lines = _workflow_user_prompt(result).splitlines()
    assert f"  - previous-node.boundary: {at_limit}" in prompt_lines
    assert prompt_lines.count(f"  - previous-node.overflow: {at_limit}...[truncated]") == 1
    assert f"  - previous-node.short: {short_value}" in prompt_lines
    assert result.input_text_truncations == (
        {
            "selector": ("previous-node", "overflow"),
            "original_characters": 4_001,
            "limit": 4_000,
            "sent_characters": 4_000,
        },
    )
    assert "input_text_truncations" not in result.request.metadata


def test_stale_previous_node_refs_are_ignored_when_workflow_prompt_has_no_frontend_markers():
    context = _context()
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Review the current request without upstream context.",
            "previous_node_output_refs": [{"node_id": "missing-node", "output": "text"}],
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert _request_layers(result)["workflow_node_job_prompt"]["config"]["user"] == (
        "Review the current request without upstream context."
    )
    assert "Previous node outputs:" not in _workflow_user_prompt(result)


def test_previous_node_file_array_uses_agent_stub_download_mappings_in_workflow_context():
    first_reference = build_file_reference(record_id="tool-file-1")
    build_file_reference(record_id="tool-file-2")

    class FileArrayVariablePool(FakeVariablePool):
        def get(self, selector):
            if list(selector) == ["previous-node", "attachments"]:
                return ArrayFileSegment(
                    value=[
                        File(
                            type=FileType.DOCUMENT,
                            transfer_method=FileTransferMethod.TOOL_FILE,
                            reference=first_reference,
                            remote_url=None,
                            filename="first.pdf",
                            extension=".pdf",
                            mime_type="application/pdf",
                            size=12,
                        ),
                        File(
                            type=FileType.DOCUMENT,
                            transfer_method=FileTransferMethod.REMOTE_URL,
                            reference=None,
                            remote_url="https://example.com/second.pdf",
                            filename="second.pdf",
                            extension=".pdf",
                            mime_type="application/pdf",
                            size=12,
                        ),
                    ]
                )
            return super().get(selector)

    context = replace(_context(), variable_pool=FileArrayVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Inspect {{#previous-node.attachments#}}",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert _previous_node_prompt_payload(result, "previous-node.attachments") == [
        {
            "transfer_method": "tool_file",
            "reference": first_reference,
        },
        {
            "transfer_method": "remote_url",
            "url": "https://example.com/second.pdf",
        },
    ]


def test_uploaded_workflow_files_are_included_without_prompt_marker():
    file_reference = build_file_reference(record_id="uploaded-file-1")

    class UploadedFilesVariablePool(FakeVariablePool):
        def get(self, selector):
            if list(selector) == ["sys", "files"]:
                return ArrayFileSegment(
                    value=[
                        File(
                            type=FileType.DOCUMENT,
                            transfer_method=FileTransferMethod.LOCAL_FILE,
                            reference=file_reference,
                            remote_url=None,
                            filename="requirements.pdf",
                            extension=".pdf",
                            mime_type="application/pdf",
                            size=12,
                        )
                    ]
                )
            return super().get(selector)

    context = replace(_context(), variable_pool=UploadedFilesVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Answer the user's question.",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    user_prompt = _workflow_user_prompt(result)
    assert "- Uploaded workflow files:" in user_prompt
    assert _uploaded_workflow_files_prompt_payload(result) == [
        {
            "transfer_method": "local_file",
            "reference": file_reference,
        }
    ]
    assert "Previous node outputs:" not in user_prompt


@pytest.mark.parametrize("supports_vision", [True, False])
def test_workflow_mixed_uploads_keep_references_and_only_send_images_to_vision_models(
    monkeypatch: pytest.MonkeyPatch, supports_vision: bool
) -> None:
    class UploadedFilesVariablePool:
        def get(self, selector: Sequence[str]) -> Segment | None:
            if list(selector) == ["sys", "files"]:
                return ArrayFileSegment(
                    value=[
                        File(
                            type=FileType.IMAGE,
                            transfer_method=FileTransferMethod.LOCAL_FILE,
                            reference=build_file_reference(record_id="image-1"),
                            filename="image.png",
                            extension=".png",
                            mime_type="image/png",
                            size=5,
                        ),
                        File(
                            type=FileType.DOCUMENT,
                            transfer_method=FileTransferMethod.LOCAL_FILE,
                            reference=build_file_reference(record_id="doc-1"),
                            filename="doc.pdf",
                            extension=".pdf",
                            mime_type="application/pdf",
                            size=5,
                        ),
                    ]
                )
            return FakeVariablePool().get(selector)

        def get_by_prefix(self, prefix: str) -> Mapping[str, object]:
            return FakeVariablePool().get_by_prefix(prefix)

    profile_calls: list[tuple[DifyRunContext, str, str]] = []

    def resolve_profile(*, run_context: DifyRunContext, provider_name: str, model_name: str) -> ModelRuntimeProfile:
        profile_calls.append((run_context, provider_name, model_name))
        return ModelRuntimeProfile(32_768, ["vision"] if supports_vision else [])

    monkeypatch.setattr("core.app.llm.model_access.resolve_model_runtime_profile", resolve_profile)
    converted = []

    def convert(file: File, **_kwargs: object) -> ImagePromptMessageContent:
        converted.append(file.filename)
        return ImagePromptMessageContent(format="png", base64_data="aW1hZ2U=", mime_type="image/png")

    monkeypatch.setattr(file_manager, "to_prompt_message_content", convert)
    context = replace(_context(), variable_pool=UploadedFilesVariablePool())
    result = WorkflowAgentRuntimeRequestBuilder().build(context)
    assert profile_calls == [(context.dify_context, "langgenius/openai/openai", "gpt-test")]
    layers = _request_layers(result)
    assert converted == (["image.png"] if supports_vision else [])
    config = layers["user_prompt" if supports_vision else "workflow_user_prompt"]["config"]
    assert isinstance(config, dict)
    prompt = config["text" if supports_vision else "user"]
    assert isinstance(prompt, str)
    assert build_file_reference(record_id="image-1") in prompt
    assert build_file_reference(record_id="doc-1") in prompt
    if supports_vision:
        files = config["files"]
        assert isinstance(files, list)
        assert len(files) == 1
        assert isinstance(files[0], dict)
        assert files[0]["delivery"] == "multimodal"
        assert result.redacted_request["composition"]["layers"][2]["config"]["files"][0]["base64_data"] == "[REDACTED]"
        # Images remain in the restored native history, rather than being
        # converted and added again; an empty snapshot keeps legacy behavior.
        converted.clear()
        snapshot = SessionSnapshot(layers={"history": {"messages": [{"kind": "request"}]}})
        retry = WorkflowAgentRuntimeRequestBuilder().build(replace(context, attempt=1, session_snapshot=snapshot))
        assert "user_prompt" not in _request_layers(retry)
        assert converted == []
        assert retry.request.session_snapshot == snapshot
        assert build_file_reference(record_id="image-1") in _workflow_user_prompt(retry)
        empty = WorkflowAgentRuntimeRequestBuilder().build(
            replace(context, attempt=1, session_snapshot=SessionSnapshot(layers={}))
        )
        assert "user_prompt" in _request_layers(empty)
        assert converted == ["image.png"]


def test_workflow_image_conversion_rejects_non_image_content(monkeypatch: pytest.MonkeyPatch) -> None:
    import core.workflow.nodes.agent_v2.runtime_request_builder as runtime_builder

    image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="image-1"),
        filename="image.png",
        extension=".png",
        mime_type="image/png",
        size=5,
    )
    monkeypatch.setattr(runtime_builder, "get_system_value", lambda *_args: [image])
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(32_768, ["vision"]),
    )
    monkeypatch.setattr(file_manager, "to_prompt_message_content", lambda *_args, **_kwargs: None)

    with pytest.raises(WorkflowAgentRuntimeRequestBuildError, match="cannot send file 'image.png'") as exc_info:
        WorkflowAgentRuntimeRequestBuilder().build(_context())

    assert exc_info.value.error_code == "agent_user_file_unsupported"


def test_previous_node_remote_url_file_mapping_is_not_truncated_in_workflow_context():
    remote_url = "https://example.com/" + ("a" * 4_500) + ".pdf"

    class LongRemoteUrlVariablePool(FakeVariablePool):
        def get(self, selector):
            if list(selector) == ["previous-node", "report"]:
                return FileSegment(
                    value=File(
                        type=FileType.DOCUMENT,
                        transfer_method=FileTransferMethod.REMOTE_URL,
                        reference=None,
                        remote_url=remote_url,
                        filename="report.pdf",
                        extension=".pdf",
                        mime_type="application/pdf",
                        size=12,
                    )
                )
            return super().get(selector)

    context = replace(_context(), variable_pool=LongRemoteUrlVariablePool())
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Use {{#previous-node.report#}}",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert _previous_node_prompt_payload(result, "previous-node.report") == {
        "transfer_method": "remote_url",
        "url": remote_url,
    }
    assert "...[truncated]" not in _workflow_user_prompt(result)
    assert not result.input_text_truncations


# ── Agent config declaration layer ────────────────────────────────────────────


def _soul_with_config_assets() -> AgentSoulConfig:
    return AgentSoulConfig(
        prompt={
            "system_prompt": (
                "You are careful. Use [§skill:tender-analyzer:Tender Analyzer§] and [§file:sample.pdf:sample.pdf§]."
            )
        },
        model=AgentSoulModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
        config_skills=[{"name": "tender-analyzer", "description": "Parses RFPs.", "file_id": "tool-file-1"}],
        config_files=[{"name": "sample.pdf", "file_kind": "upload_file", "file_id": "upload-file-1"}],
        config_note="Read the proposal first.",
    )


def test_workflow_run_request_has_config_layer_with_empty_agent_soul(monkeypatch: pytest.MonkeyPatch):
    apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)

    result = WorkflowAgentRuntimeRequestBuilder().build(_context())

    dumped = result.request.model_dump(mode="json")
    layers = {layer["name"]: layer for layer in dumped["composition"]["layers"]}
    assert layers[DIFY_CONFIG_LAYER_ID]["config"] == {
        "shell": "shell",
        "agent_id": "agent-1",
        "config_version": {"id": "snapshot-1", "kind": "snapshot", "writable": False},
        "skills": [],
        "files": [],
        "env_keys": [],
        "note": "",
        "mentioned_skill_names": [],
        "mentioned_file_names": [],
    }
    assert layers[DIFY_SHELL_LAYER_ID]["config"]["execution_context"] == DIFY_EXECUTION_CONTEXT_LAYER_ID
    assert layers[DIFY_SHELL_LAYER_ID]["config"]["runtime"] == "runtime"


def test_workflow_run_request_contains_config_layer():
    """Contract test: locks the dify.config composition shape against cross-package drift."""
    context = _context()
    context.snapshot.config_snapshot = _soul_with_config_assets()

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    dumped = result.request.model_dump(mode="json")
    layer_names = [layer["name"] for layer in dumped["composition"]["layers"]]
    assert DIFY_CONFIG_LAYER_ID in layer_names
    # shell enters first; config uses that shell to materialize mentioned targets.
    assert layer_names.index(DIFY_SHELL_LAYER_ID) == layer_names.index("execution_context") + 2
    assert layer_names.index(DIFY_CONFIG_LAYER_ID) == layer_names.index(DIFY_SHELL_LAYER_ID) + 1
    config = next(layer for layer in dumped["composition"]["layers"] if layer["name"] == DIFY_CONFIG_LAYER_ID)
    assert config["config"]["shell"] == DIFY_SHELL_LAYER_ID
    assert config["config"] == {
        "shell": "shell",
        "agent_id": "agent-1",
        "config_version": {"id": "snapshot-1", "kind": "snapshot", "writable": False},
        "skills": [
            {
                "name": "tender-analyzer",
                "description": "Parses RFPs.",
                "size": None,
                "mime_type": "application/zip",
            }
        ],
        "files": [{"name": "sample.pdf", "size": None, "mime_type": None}],
        "env_keys": [],
        "note": "Read the proposal first.",
        "mentioned_skill_names": ["tender-analyzer"],
        "mentioned_file_names": ["sample.pdf"],
    }
    warnings = result.metadata["runtime_support"]["unsupported_runtime_warnings"]
    assert warnings == []


# spec: agent-v2-skills/use-an-earlier-snapshot-after-publishing-different-bindings
@pytest.mark.parametrize("use_real_skill_bindings", [True])
def test_workflow_run_request_uses_pinned_workspace_skills(sqlite_session: Session) -> None:
    """Keep the selected node snapshot's Skill and prompt mention when the Agent publishes a different set."""
    context = _context()
    context.agent.active_config_snapshot_id = "snapshot-2"
    sqlite_session.add(context.agent)
    add_bound_workspace_skill(sqlite_session, agent=context.agent, snapshot_id="snapshot-2", name="active-only")
    add_bound_workspace_skill(
        sqlite_session, agent=context.agent, snapshot_id=context.snapshot.id, name="workspace-skill"
    )
    sqlite_session.commit()
    context.snapshot.config_snapshot = AgentSoulConfig(
        prompt={"system_prompt": "Use [§skill:workspace-skill:Workspace Skill§]."},
        model=AgentSoulModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    config = next(layer for layer in result.request.composition.layers if layer.name == DIFY_CONFIG_LAYER_ID)
    assert [skill.name for skill in DifyConfigLayerConfig.model_validate(config.config).skills] == ["workspace-skill"]
    assert DifyConfigLayerConfig.model_validate(config.config).mentioned_skill_names == ["workspace-skill"]
    soul_prompt = next(layer for layer in result.request.composition.layers if layer.name == "agent_soul_prompt")
    assert PromptConfig.model_validate(soul_prompt.config).prefix == "Use workspace-skill."


def test_workflow_runtime_expands_config_mentions_in_agent_soul_prompt():
    context = _context()
    context.snapshot.config_snapshot = _soul_with_config_assets()

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    soul_prompt = next(layer for layer in result.request.composition.layers if layer.name == "agent_soul_prompt")
    assert (
        PromptConfig.model_validate(soul_prompt.config).prefix == "You are careful. Use tender-analyzer and sample.pdf."
    )
    assert "[§" not in PromptConfig.model_validate(soul_prompt.config).prefix


def test_workflow_runtime_missing_config_mentions_fall_back_to_label_then_name():
    context = _context()
    context.snapshot.config_snapshot = AgentSoulConfig(
        prompt={
            "system_prompt": (
                "Use [§skill:ghost-skill:Ghost Skill§], [§file:ghost.txt:Ghost File§], and [§file:no-label.txt§]."
            )
        },
        model=AgentSoulModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    soul_prompt = next(layer for layer in result.request.composition.layers if layer.name == "agent_soul_prompt")
    assert PromptConfig.model_validate(soul_prompt.config).prefix == "Use Ghost Skill, Ghost File, and no-label.txt."
    assert "[§" not in PromptConfig.model_validate(soul_prompt.config).prefix
    assert [warning["code"] for warning in result.metadata["runtime_support"]["unsupported_runtime_warnings"]] == [
        "mention_target_missing",
        "mention_target_missing",
        "mention_target_missing",
    ]


def test_build_config_layer_config_excludes_missing_assets_from_runtime():
    from core.workflow.nodes.agent_v2.runtime_request_builder import build_config_layer_config

    soul = AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": "Use [§skill:missing-skill:Missing Skill§]."},
            "config_skills": [{"name": "missing-skill", "file_id": "", "is_missing": True}],
            "config_files": [{"name": "missing.txt", "file_kind": "upload_file", "file_id": "", "is_missing": True}],
        }
    )

    config, warnings = build_config_layer_config(soul)

    assert config.skills == []
    assert config.files == []
    assert config.mentioned_skill_names == []
    assert [warning["code"] for warning in warnings] == [
        "config_asset_missing",
        "config_asset_missing",
        "mention_target_missing",
    ]


def test_feature_manifest_marks_human_reserved_when_configured():
    from core.workflow.nodes.agent_v2.runtime_feature_manifest import build_runtime_feature_manifest

    soul = AgentSoulConfig.model_validate(
        {"human": {"contacts": [{"id": "c-1", "name": "David", "email": "d@acme.com", "channel": "email"}]}}
    )
    manifest = build_runtime_feature_manifest(soul)
    assert "human" not in manifest["supported"]
    assert "human" in manifest["reserved"]
    assert manifest["reserved_status"]["human"] == "reserved_not_executed"
    assert any("human" in w["section"] for w in manifest["unsupported_runtime_warnings"])


def test_feature_manifest_marks_knowledge_supported_without_warning_when_configured():
    from core.workflow.nodes.agent_v2.runtime_feature_manifest import build_runtime_feature_manifest

    soul = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "sets": [
                    {
                        "id": "product",
                        "name": "Product Docs",
                        "datasets": [{"id": "dataset-1", "name": "Product Docs"}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {"mode": "multiple", "top_k": 4},
                    }
                ],
            }
        }
    )

    manifest = build_runtime_feature_manifest(soul)
    assert "knowledge" in manifest["supported"]
    assert "knowledge" not in manifest["reserved"]
    assert manifest["reserved_status"]["knowledge"] == "supported_by_legacy_retrieval"
    assert all("knowledge" not in w["section"] for w in manifest["unsupported_runtime_warnings"])


def test_feature_manifest_treats_empty_knowledge_sets_as_not_configured():
    from core.workflow.nodes.agent_v2.runtime_feature_manifest import build_runtime_feature_manifest

    soul = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "sets": [],
            }
        }
    )

    manifest = build_runtime_feature_manifest(soul)
    assert manifest["reserved_status"]["knowledge"] == "not_configured"


@pytest.mark.parametrize("custom", [False, True])
def test_runtime_request_adds_required_route_selection_with_resolved_conditions(custom):
    context = _context()
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [{"name": "summary", "type": "string"}] if custom else [],
            "output_routes": {
                "enabled": True,
                "routes": [
                    {"id": "accept", "name": "Matches {{#sys.query#}}", "label": "Accepted"},
                    {"id": "reject", "name": "Does not match"},
                ],
            },
        }
    )
    result = WorkflowAgentRuntimeRequestBuilder(dify_tools_builder=CapturingPluginLayerBuilder()).build(context)
    schema = _request_layers(result)[DIFY_AGENT_OUTPUT_LAYER_ID]["config"]["json_schema"]
    assert schema["properties"]["switch"]["enum"] == ["accept", "reject"]
    assert "Accepted" in schema["properties"]["switch"]["description"]
    assert "Matches Summarize the report." in schema["properties"]["switch"]["description"]
    assert schema["required"] == (["switch", "summary"] if custom else ["switch"])
    assert schema["properties"]["text"] == {"type": "string"}


@pytest.mark.parametrize("supports_vision", [True, False])
def test_referenced_workflow_images_reach_vision_models(monkeypatch: pytest.MonkeyPatch, supports_vision: bool) -> None:
    image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="referenced-image"),
        filename="referenced.png",
        mime_type="image/png",
    )
    document = File(
        type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="referenced-document"),
        filename="document.pdf",
        mime_type="application/pdf",
    )
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(32_768, ["vision"] if supports_vision else []),
    )
    converted: list[str | None] = []

    def convert(file: File, **_kwargs: object) -> ImagePromptMessageContent:
        converted.append(file.filename)
        return ImagePromptMessageContent(format="png", base64_data="aW1hZ2U=", mime_type="image/png")

    monkeypatch.setattr(file_manager, "to_prompt_message_content", convert)

    for source in ("start", "upstream"):
        for is_array in (False, True):
            converted.clear()
            pool = VariablePool()
            pool.add([source, "attachment"], [image, document] if is_array else image)
            context = replace(_context(), variable_pool=pool)
            context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
                {"workflow_prompt": f"Describe {{{{#{source}.attachment#}}}}"}
            )
            result = WorkflowAgentRuntimeRequestBuilder().build(context)

            assert converted == (["referenced.png"] if supports_vision else [])
            layers = _request_layers(result)
            config = layers["user_prompt" if supports_vision else "workflow_user_prompt"]["config"]
            assert isinstance(config, dict)
            text = config["text" if supports_vision else "user"]
            assert isinstance(text, str)
            assert isinstance(image.reference, str)
            assert image.reference in text
            if is_array:
                assert isinstance(document.reference, str)
                assert document.reference in text
            if supports_vision:
                files = config["files"]
                assert isinstance(files, list)
                assert len(files) == 1
                assert isinstance(files[0], dict)
                assert files[0]["delivery"] == "multimodal"


def test_workflow_images_deduplicate_uploads_and_referenced_files(monkeypatch: pytest.MonkeyPatch) -> None:

    image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="shared-image"),
        filename="shared.png",
        mime_type="image/png",
    )
    remote = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url="https://example.com/remote.png",
        filename="remote.png",
        mime_type="image/png",
    )
    pool = VariablePool()
    pool.add(["sys", "files"], [image])
    pool.add(["start", "image"], image.model_copy())
    pool.add(["upstream", "images"], [image.model_copy(), remote, remote.model_copy()])
    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {"workflow_prompt": "Describe {{#start.image#}} and {{#upstream.images#}}"}
    )
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(32_768, ["vision"]),
    )
    converted: list[str | None] = []

    def convert(file: File, **_kwargs: object) -> ImagePromptMessageContent:
        converted.append(file.filename)
        return ImagePromptMessageContent(format="png", base64_data="aW1hZ2U=", mime_type="image/png")

    monkeypatch.setattr(file_manager, "to_prompt_message_content", convert)
    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert converted == ["shared.png", "remote.png"]
    config = _request_layers(result)["user_prompt"]["config"]
    assert isinstance(config, dict)
    files = config["files"]
    assert isinstance(files, list)
    assert len(files) == 2


def test_unreferenced_workflow_image_is_not_attached(monkeypatch: pytest.MonkeyPatch) -> None:

    pool = VariablePool()
    pool.add(["sys", "query"], "Describe the current request")
    pool.add(
        ["start", "image"],
        File(
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference=build_file_reference(record_id="stale-image"),
            filename="stale.png",
            mime_type="image/png",
        ),
    )
    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Use only the current request.",
            "previous_node_output_refs": [{"selector": ["start", "image"]}],
        }
    )
    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(32_768, ["vision"]),
    )

    def unexpected_conversion(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Unreferenced image must not be converted")

    monkeypatch.setattr(file_manager, "to_prompt_message_content", unexpected_conversion)
    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert "workflow_user_prompt" in _request_layers(result)
    assert "stale-image" not in _workflow_user_prompt(result)


def test_workflow_agent_runtime_decrypts_difyctl_pat_into_shell_layer_and_omits_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decrypt_calls: list[tuple[str, str]] = []

    def fake_decrypt(tenant_id: str, ciphertext: str) -> str:
        decrypt_calls.append((tenant_id, ciphertext))
        return "dpat_workflow_decrypted_secret"

    monkeypatch.setattr(
        "core.workflow.nodes.agent_v2.runtime_request_builder.decrypt_token",
        fake_decrypt,
    )
    builder = WorkflowAgentRuntimeRequestBuilder(
        dify_tools_builder=CapturingPluginLayerBuilder(),  # type: ignore[arg-type]
    )

    context_without = _context()
    context_without.agent.difyctl_pat_encrypted = None
    result_without = builder.build(context_without)
    shell_without = next(
        layer.config for layer in result_without.request.composition.layers if layer.name == DIFY_SHELL_LAYER_ID
    )
    assert "difyctl_token" not in shell_without
    assert decrypt_calls == []

    context_with = _context()
    context_with.agent.difyctl_pat_encrypted = "enc:workflow-pat"
    result_with = builder.build(context_with)
    shell_with = next(
        layer.config for layer in result_with.request.composition.layers if layer.name == DIFY_SHELL_LAYER_ID
    )
    assert decrypt_calls == [("tenant-1", "enc:workflow-pat")]
    assert shell_with["difyctl_token"] == "dpat_workflow_decrypted_secret"
    redacted_shell = next(
        layer["config"]
        for layer in result_with.redacted_request["composition"]["layers"]
        if layer["name"] == DIFY_SHELL_LAYER_ID
    )
    assert redacted_shell["difyctl_token"] == "[REDACTED]"
    assert "dpat_workflow_decrypted_secret" not in json.dumps(result_with.redacted_request)


def test_workflow_context_variables_are_rendered_deduplicated_and_secrets_redacted() -> None:
    uploaded_file = File(
        type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="uploaded-doc-1"),
        filename="brief.pdf",
        mime_type="application/pdf",
    )
    pool = VariablePool()
    for variable in build_bootstrap_variables(
        system_variables=build_system_variables(
            query="Check my order status",
            files=[uploaded_file],
            user_id="user-42",
            conversation_id="conv-99",
            dialogue_count=4,
        ),
        environment_variables=[
            StringVariable(id="env-1", name="BASE_URL", value="https://api.example.test"),
            SecretVariable(id="env-2", name="API_KEY", value="sk-live-secret-987654"),
        ],
        conversation_variables=[
            StringVariable(id="conv-1", name="topic", value="billing"),
            ObjectVariable(id="conv-2", name="profile", value={"name": "Alice"}),
        ],
    ):
        pool.add(variable.selector, variable)
    pool.add(["rag", "kb_node"], {"chunk": "Refund window is 30 days."})
    pool.add(["previous-node", "text"], "Upstream answer")

    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": (
                "Query {{#sys.query#}}, files {{#sys.files#}}, user {{#sys.user_id#}}, "
                "conv {{#sys.conversation_id#}}, turns {{#sys.dialogue_count#}}, "
                "missing {{#sys.document_id#}}, base {{#env.BASE_URL#}}, key {{#env.API_KEY#}}, "
                "topic {{#conversation.topic#}}, name {{#conversation.profile.name#}}, "
                "rag {{#rag.kb_node.chunk#}}, repeat {{#sys.user_id#}}, prev {{#previous-node.text#}}."
            ),
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    layers = _request_layers(result)
    job_config = layers["workflow_node_job_prompt"]["config"]
    assert isinstance(job_config, dict)
    job_prompt = job_config["user"]
    assert isinstance(job_prompt, str)
    assert "{{#sys.user_id#}}" in job_prompt
    assert "{{#conversation.topic#}}" in job_prompt

    user_prompt = _workflow_user_prompt(result)
    prompt_lines = user_prompt.splitlines()
    assert "- User query: Check my order status" in prompt_lines
    assert "- Uploaded workflow files:" in prompt_lines
    assert "- Previous node outputs:" in prompt_lines
    assert "  - previous-node.text: Upstream answer" in prompt_lines
    assert "- Workflow variables:" in prompt_lines
    assert prompt_lines.count("  - sys.user_id: user-42") == 1
    assert "  - sys.conversation_id: conv-99" in prompt_lines
    assert "  - sys.dialogue_count: 4" in prompt_lines
    assert "  - env.BASE_URL: https://api.example.test" in prompt_lines
    assert "  - env.API_KEY: sk-live-secret-987654" in prompt_lines
    assert "  - conversation.topic: billing" in prompt_lines
    assert "  - conversation.profile.name: Alice" in prompt_lines
    assert "  - rag.kb_node.chunk: Refund window is 30 days." in prompt_lines
    # Dedicated query/files sections are not duplicated under Workflow variables.
    assert "  - sys.query: Check my order status" not in prompt_lines
    assert (
        prompt_lines.count(
            f'  - sys.files: [{{"transfer_method":"local_file","reference":"{uploaded_file.reference}"}}]'
        )
        == 1
    )
    # Absent optional system variables are omitted rather than failing the build.
    assert all("sys.document_id" not in line for line in prompt_lines)

    # Persisted log copy masks SecretVariable values without mutating the live request.
    redacted_serialized = json.dumps(result.redacted_request)
    assert "sk-live-secret-987654" not in redacted_serialized
    assert "  - env.API_KEY: [REDACTED]" in redacted_serialized
    assert "https://api.example.test" in redacted_serialized
    assert "  - env.API_KEY: sk-live-secret-987654" in _workflow_user_prompt(result)


def test_workflow_context_variables_render_when_query_files_and_previous_outputs_are_absent() -> None:
    pool = VariablePool()
    pool.add(["sys", "user_id"], "user-only")
    pool.add(["conversation", "locale"], "zh-Hans")

    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Greet {{#sys.user_id#}} in {{#conversation.locale#}}.",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    user_prompt = _workflow_user_prompt(result)
    assert user_prompt != WorkflowAgentRuntimeRequestBuilder._WORKFLOW_USER_PROMPT_FALLBACK
    assert "- Workflow variables:" in user_prompt
    assert "  - sys.user_id: user-only" in user_prompt
    assert "  - conversation.locale: zh-Hans" in user_prompt
    assert "- User query:" not in user_prompt
    assert "- Uploaded workflow files:" not in user_prompt
    assert "- Previous node outputs:" not in user_prompt


def test_workflow_context_variable_text_truncation_records_diagnostics() -> None:
    at_limit = "界🙂" * 2_000
    pool = VariablePool()
    pool.add(["conversation", "notes"], at_limit + "余")

    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Summarize {{#conversation.notes#}} and {{#conversation.notes#}} again.",
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    prompt_lines = _workflow_user_prompt(result).splitlines()
    assert prompt_lines.count(f"  - conversation.notes: {at_limit}...[truncated]") == 1
    assert result.input_text_truncations == (
        {
            "selector": ("conversation", "notes"),
            "original_characters": 4_001,
            "limit": 4_000,
            "sent_characters": 4_000,
        },
    )


@pytest.mark.parametrize("supports_vision", [True, False])
def test_workflow_context_file_variables_emit_download_mappings_and_vision_images(
    monkeypatch: pytest.MonkeyPatch, supports_vision: bool
) -> None:
    shared_image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="shared-ctx-image"),
        filename="shared.png",
        mime_type="image/png",
    )
    conv_image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="conv-image-1"),
        filename="conv.png",
        mime_type="image/png",
    )
    unused_image = File(
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference=build_file_reference(record_id="unused-conv-image"),
        filename="unused.png",
        mime_type="image/png",
    )
    rag_doc = File(
        type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.TOOL_FILE,
        reference=build_file_reference(record_id="rag-doc-1"),
        filename="guide.pdf",
        mime_type="application/pdf",
    )

    pool = VariablePool()
    pool.add(["sys", "files"], [shared_image])
    pool.add(["conversation", "attachments"], [shared_image.model_copy(), conv_image])
    pool.add(["conversation", "unused_image"], unused_image)
    pool.add(["rag", "kb_node"], {"doc": rag_doc})
    pool.add(
        ["env", "API_TOKEN"],
        SecretVariable(id="env-secret", name="API_TOKEN", value="tok-vision-secret-123"),
    )

    monkeypatch.setattr(
        "core.app.llm.model_access.resolve_model_runtime_profile",
        lambda **_kwargs: ModelRuntimeProfile(32_768, ["vision"] if supports_vision else []),
    )
    converted: list[str | None] = []

    def convert(file: File, **_kwargs: object) -> ImagePromptMessageContent:
        converted.append(file.filename)
        return ImagePromptMessageContent(format="png", base64_data="aW1hZ2U=", mime_type="image/png")

    monkeypatch.setattr(file_manager, "to_prompt_message_content", convert)

    context = replace(_context(), variable_pool=pool)
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": (
                "Inspect {{#conversation.attachments#}}, {{#rag.kb_node.doc#}}, and token {{#env.API_TOKEN#}}."
            ),
        }
    )

    result = WorkflowAgentRuntimeRequestBuilder().build(context)

    assert converted == (["shared.png", "conv.png"] if supports_vision else [])
    layers = _request_layers(result)
    config = layers["user_prompt" if supports_vision else "workflow_user_prompt"]["config"]
    assert isinstance(config, dict)
    prompt_text = config["text" if supports_vision else "user"]
    assert isinstance(prompt_text, str)
    assert isinstance(conv_image.reference, str)
    assert isinstance(rag_doc.reference, str)
    assert conv_image.reference in prompt_text
    assert rag_doc.reference in prompt_text
    assert "unused-conv-image" not in prompt_text
    if supports_vision:
        files = config["files"]
        assert isinstance(files, list)
        assert len(files) == 2
    redacted_serialized = json.dumps(result.redacted_request)
    assert "tok-vision-secret-123" not in redacted_serialized
    assert "  - env.API_TOKEN: [REDACTED]" in redacted_serialized


def test_single_step_loads_workflow_context_variables_from_agent_task(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_config_overrides(monkeypatch, AGENT_BACKEND_BASE_URL="http://agent-backend.invalid")
    context = _context()
    context.binding.workflow_version = "draft"
    context.binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    context.binding.node_job_config = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "User {{#sys.user_id#}}, topic {{#conversation.topic#}}, endpoint {{#env.BASE_URL#}}.",
        }
    )
    context.agent.scope = AgentScope.WORKFLOW_ONLY
    context.agent.source = AgentSource.WORKFLOW
    sqlite_session.add_all([context.agent, context.snapshot, context.binding])
    sqlite_session.commit()

    workflow = Workflow(
        id=context.workflow_id,
        tenant_id=context.dify_context.tenant_id,
        app_id=context.dify_context.app_id,
        graph=json.dumps(
            {
                "nodes": [
                    {
                        "id": context.node_id,
                        "data": {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "dify_agent",
                            "title": "Agent",
                            "agent_task": (
                                "User {{#sys.user_id#}}, topic {{#conversation.topic#}}, endpoint {{#env.BASE_URL#}}."
                            ),
                        },
                    }
                ],
                "edges": [],
            }
        ),
    )

    source_pool = VariablePool()
    for variable in build_bootstrap_variables(
        system_variables=build_system_variables(user_id="debug-user-1"),
        environment_variables=[StringVariable(id="env-1", name="BASE_URL", value="https://debug.example.test")],
        conversation_variables=[StringVariable(id="conv-1", name="topic", value="chatflow-vars")],
    ):
        source_pool.add(variable.selector, variable)

    requested_selectors: list[list[str]] = []

    class DraftVariableLoader:
        def load_variables(self, selectors: list[list[str]]) -> list[VariableBase]:
            requested_selectors.extend(list(selector) for selector in selectors)
            return [value for selector in selectors if isinstance((value := source_pool.get(selector)), VariableBase)]

    pool = VariablePool()
    WorkflowEntry.single_step_run(
        workflow=workflow,
        node_id=context.node_id,
        user_id=context.dify_context.user_id,
        user_inputs={},
        variable_pool=pool,
        variable_loader=DraftVariableLoader(),
        knowledge_retrieval=make_knowledge_retriever(),
        execution_driver=None,
    )

    assert ["sys", "user_id"] in requested_selectors
    assert ["conversation", "topic"] in requested_selectors
    assert ["env", "BASE_URL"] in requested_selectors

    result = WorkflowAgentRuntimeRequestBuilder().build(replace(context, variable_pool=pool))
    user_prompt = _workflow_user_prompt(result)
    assert "  - sys.user_id: debug-user-1" in user_prompt
    assert "  - conversation.topic: chatflow-vars" in user_prompt
    assert "  - env.BASE_URL: https://debug.example.test" in user_prompt
