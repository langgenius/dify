"""Unit tests for the Agent App runtime request builder + the app-shaped
``AgentBackendRunRequestBuilder.build_for_agent_app`` DTO assembler."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING
from unittest.mock import create_autospec

import httpx
import pytest
from dify_agent.layers.config import DifyConfigLayerConfig, DifyConfigSkillConfig
from dify_agent.layers.dify_core_tools import DifyCoreToolConfig, DifyCoreToolsLayerConfig
from dify_agent.layers.dify_plugin import (
    DifyModelModality,
    DifyPluginLLMLayerConfig,
    DifyPluginToolConfig,
    DifyPluginToolsLayerConfig,
)
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.knowledge import DifyKnowledgeBaseLayerConfig
from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.prompt import Config as PromptConfig
from dify_agent.layers.user_prompt import DifyUserPromptLayerConfig
from dify_agent.layers.user_prompt import layer as user_prompt_layer
from dify_agent.protocol import CreateRunRequest, RunLayerSpec
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.runtime.context import Deps, LayerData, Services
from dify_trace_sdk.events import TraceEvent
from flask import Flask
from pydantic import JsonValue, ValidationError
from pydantic_ai.messages import BinaryContent, ImageUrl
from pytest_mock import MockerFixture

from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from clients.agent_backend import (
    DIFY_CONFIG_LAYER_ID,
    DIFY_CORE_TOOLS_LAYER_ID,
    DIFY_PLUGIN_TOOLS_LAYER_ID,
    AgentBackendAgentAppRunInput,
    AgentBackendModelConfig,
    AgentBackendRunRequestBuilder,
)
from clients.agent_backend.request_builder import DIFY_SHELL_LAYER_ID
from core.app.apps.agent_app.runtime_request_builder import (
    AgentAppRuntimeBuildContext,
    AgentAppRuntimeRequestBuilder,
    AgentAppRuntimeRequestBuildError,
    FilePromptMessageContentBuilder,
    ModelRuntimeProfileResolver,
)
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.llm.model_access import ModelRuntimeProfile
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.agent_v2.dify_tools_builder import (
    WorkflowAgentDifyToolLayersBuilder,
    WorkflowAgentDifyToolsBuilder,
    WorkflowAgentToolLayers,
)
from extensions.tracing import bind_tracing
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent
from graphon.model_runtime.entities.model_entities import ModelFeature
from models.agent import AgentConfigVersionKind
from models.agent_config_entities import (
    AgentHarnessProfile,
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulDifyToolConfig,
    AgentSoulHarnessConfig,
    AppVariableConfig,
)
from services.agent.knowledge_runtime_config import KnowledgeModelFactoryProvider
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.agent_model_factories import add_bound_workspace_skill, make_test_agent
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.knowledge_fs_core_fakes import RecordingModelFactory, llm_schema
from tests.helpers.unit.services.tracing_ports import NoTracingPolicies, RecordingTracingHooks, kernel_trace_scopes

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

type _AppInputValue = str | int | bool | None | list[str | int] | dict[str, str]


class _TraceRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


def _empty_skill_configs(
    *,
    tenant_id: str,
    agent_id: str,
    config_snapshot_id: str | None,
) -> list[DifyConfigSkillConfig]:
    del tenant_id, agent_id, config_snapshot_id
    return []


def _default_model_profile(
    *,
    run_context: DifyRunContext,
    provider_name: str,
    model_name: str,
) -> ModelRuntimeProfile:
    del run_context, provider_name, model_name
    return ModelRuntimeProfile(32_768, ["vision", "audio", "video", "document"])


def _builder(
    *,
    request_builder: AgentBackendRunRequestBuilder | None = None,
    call_launch: AgentCallLaunchGateway | None = None,
    dify_tools_builder: WorkflowAgentDifyToolLayersBuilder | None = None,
    model_profile_resolver: ModelRuntimeProfileResolver | None = None,
    prompt_message_content_builder: FilePromptMessageContentBuilder | None = None,
    knowledge_model_factory: KnowledgeModelFactoryProvider | None = None,
    token_decryptor: Callable[[str, str], str] | None = None,
) -> AgentAppRuntimeRequestBuilder:
    return AgentAppRuntimeRequestBuilder(
        request_builder=request_builder,
        call_launch=call_launch,
        dify_tools_builder=dify_tools_builder or _NoToolsBuilder(),
        skill_configs_loader=_empty_skill_configs,
        model_profile_resolver=model_profile_resolver or _default_model_profile,
        prompt_message_content_builder=prompt_message_content_builder,
        knowledge_model_factory=knowledge_model_factory,
        token_decryptor=token_decryptor,
    )


def _exec_ctx() -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_from="end-user",
        invoke_from="web-app",
        agent_mode="agent_app",
    )


class TestBuildForAgentApp:
    def test_layers_have_no_workflow_job_prompt_and_include_history(self) -> None:
        request = AgentBackendRunRequestBuilder().build_for_agent_app(
            AgentBackendAgentAppRunInput(
                model=AgentBackendModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
                execution_context=_exec_ctx(),
                backend_binding_ref="binding-ref-1",
                user_prompt="hello",
                agent_soul_prompt="You are Iris.",
            )
        )
        names = [layer.name for layer in request.composition.layers]
        assert names == [
            "agent_soul_prompt",
            "agent_app_user_prompt",
            "execution_context",
            "history",
            "llm",
            "read_media",
        ]
        assert "workflow_node_job_prompt" not in names
        # Agent App keeps layers alive across turns by default.

    def test_blank_user_prompt_rejected(self) -> None:
        with pytest.raises(ValueError, match="must not be blank"):
            AgentBackendAgentAppRunInput(
                model=AgentBackendModelConfig(plugin_id="p/q", model_provider="openai", model="m"),
                execution_context=_exec_ctx(),
                backend_binding_ref="binding-ref-1",
                user_prompt="   ",
            )

    def test_soul_prompt_optional(self) -> None:
        request = AgentBackendRunRequestBuilder().build_for_agent_app(
            AgentBackendAgentAppRunInput(
                model=AgentBackendModelConfig(plugin_id="langgenius/openai", model_provider="openai", model="gpt-test"),
                execution_context=_exec_ctx(),
                backend_binding_ref="binding-ref-1",
                user_prompt="hi",
            )
        )
        assert [layer.name for layer in request.composition.layers][0] == "agent_app_user_prompt"


@pytest.mark.parametrize("source", ["app", "child_inherited", "child_disabled"])
def test_builder_carries_only_authorized_application_trace_context(source: str) -> None:
    from uuid import uuid4

    from dify_agent.layers.execution_context import ApplicationTracingContext

    tracing = ApplicationTracingContext(
        run_id=uuid4(),
        invocation_id=uuid4(),
        trace_id="1" * 32,
        parent_span_id="2" * 16,
        session_id="private-session",
        capture_content=False,
    )
    hooks = RecordingTracingHooks(tracing)
    inherited = tracing.model_copy(update={"invocation_id": uuid4()})
    context = _ctx(_soul_with_model())
    if source != "app":
        context = replace(
            context,
            prepare_child_delegation=lambda _capture: None,
            child_tracing=inherited if source == "child_inherited" else None,
        )
    expected = tracing if source == "app" else context.child_tracing
    app = Flask(__name__)
    bind_tracing(
        app,
        scopes=kernel_trace_scopes(_TraceRecorder(), policies=NoTracingPolicies(), enterprise_enabled=False),
        hooks=hooks,
    )

    with app.app_context():
        result = _builder(dify_tools_builder=WorkflowAgentDifyToolsBuilder()).build(context)
    layer = next(item for item in result.request.composition.layers if item.name == "execution_context")
    assert DifyExecutionContextLayerConfig.model_validate(layer.config).tracing == expected
    redacted = next(
        item for item in result.redacted_request["composition"]["layers"] if item["name"] == "execution_context"
    )
    assert redacted["config"].get("tracing") == ("[REDACTED]" if expected else None)
    assert hooks.agent_apps == ([context] if source == "app" else [])


class _NoToolsBuilder:
    def __init__(self) -> None:
        self.knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...] = ()

    def build_layers(
        self, *, knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...] = (), **_kwargs: object
    ) -> WorkflowAgentToolLayers:
        self.knowledge_fs_spaces = knowledge_fs_spaces
        return WorkflowAgentToolLayers()


class _PluginLayerBuilder:
    def __init__(self) -> None:
        self.tool_labels = {"current_time": I18nObject(en_US="Current Time", zh_Hans="当前时间").to_dict()}

    def build_layers(self, **_kwargs: object) -> WorkflowAgentToolLayers:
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
        )


class _CoreLayerBuilder:
    def build_layers(self, **_kwargs: object) -> WorkflowAgentToolLayers:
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
            tool_labels={"transcribe": I18nObject(en_US="Speech To Text", zh_Hans="语音转文字").to_dict()},
        )


def _ctx(
    soul: AgentSoulConfig,
    *,
    query: str = "hello",
    agent_config_version_kind: AgentConfigVersionKind = AgentConfigVersionKind.SNAPSHOT,
    session_snapshot: SessionSnapshot | None = None,
    files: tuple[File, ...] = (),
    image_detail_config: ImagePromptMessageContent.DETAIL | None = None,
    capture_available_tools: bool = False,
    difyctl_pat_encrypted: str | None = None,
) -> AgentAppRuntimeBuildContext:
    dify_context = DifyRunContext(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
        trace_session_id="trace-session-1",
    )
    match agent_config_version_kind:
        case AgentConfigVersionKind.SNAPSHOT:
            version_kind = "snapshot"
        case AgentConfigVersionKind.DRAFT:
            version_kind = "draft"
        case AgentConfigVersionKind.BUILD_DRAFT:
            version_kind = "build_draft"
    return AgentAppRuntimeBuildContext(
        dify_context=dify_context,
        agent_id="agent-1",
        agent_config_snapshot_id="snap-1",
        agent_soul=soul,
        conversation_id="conv-1",
        user_query=query,
        idempotency_key="msg-1",
        binding_id="binding-1",
        backend_binding_ref="binding-ref-1",
        agent_config_version_kind=version_kind,
        session_snapshot=session_snapshot,
        files=files,
        image_detail_config=image_detail_config,
        capture_available_tools=capture_available_tools,
        difyctl_pat_encrypted=difyctl_pat_encrypted,
    )


def _soul(**fields: JsonValue) -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "gpt-4o-mini",
            },
            **fields,
        }
    )


def _soul_with_model() -> AgentSoulConfig:
    return _soul(prompt={"system_prompt": "You are Iris."})


def _soul_with_dify_tool(provider_type: ToolProviderType, provider_id: str, tool_name: str) -> AgentSoulConfig:
    soul = _soul_with_model()
    soul.tools.dify_tools = [
        AgentSoulDifyToolConfig(
            provider_type=provider_type,
            provider_id=provider_id,
            tool_name=tool_name,
            credential_type="unauthorized",
        )
    ]
    return soul


def test_parent_call_layer_uses_saved_identity_and_keeps_capability_out_of_request_logs() -> None:
    target_id = "11111111-1111-1111-1111-111111111111"
    soul = _soul_with_model()
    soul.prompt.system_prompt = f"Delegate to [§agent:{target_id}:old name§]."
    upload_id = "22222222-2222-2222-2222-222222222222"
    uploaded = _document_file().model_copy(update={"reference": build_file_reference(record_id=upload_id)})
    context = _ctx(soul, files=(uploaded,))
    gateway = create_autospec(AgentCallLaunchGateway, instance=True)
    launch = AgentCallLaunch(
        ParentScope(
            "tenant-1", "app-1", "root", "run", "agent-1", PrincipalKind.END_USER, "user-1", ParentSurface.AGENT_APP
        ),
        create_autospec(AgentCallService, instance=True),
        RunLayerSpec(name="agent_call", config={"capability": "private-fixture-value"}),
        {target_id: "Authorized target"},
    )
    gateway.agent_app.return_value = launch

    result = _builder(call_launch=gateway, dify_tools_builder=_NoToolsBuilder()).build(context)

    gateway.agent_app.assert_called_once_with(
        context, granted_upload_ids=frozenset({upload_id}), temporary_configuration=None
    )
    assert result.delegation is launch
    assert result.request.composition.layers[-1] == launch.layer
    prompt = next(layer for layer in result.request.composition.layers if layer.name == "agent_soul_prompt")
    assert prompt.config["prefix"] == f"Delegate to Authorized target (call_agent selector={target_id})."
    assert "private-fixture-value" not in json.dumps(result.redacted_request)
    assert all(layer["name"] != "agent_call" for layer in result.redacted_request["composition"]["layers"])


def _image_file() -> File:
    return File(
        file_id="file-1",
        file_type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference="upload-file-1",
        filename="earth.png",
        extension=".png",
        mime_type="image/png",
        size=12,
    )


def _document_file() -> File:
    return File(
        file_id="file-2",
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference="upload-document-1",
        filename="brief.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size=24,
    )


def _layer_config(request: CreateRunRequest, name: str) -> dict[str, JsonValue]:
    """Return the config of the first layer with the given name; fail when the request has none."""
    return next(layer.config for layer in request.composition.layers if layer.name == name)


def _user_prompt(request: CreateRunRequest) -> DifyUserPromptLayerConfig:
    return DifyUserPromptLayerConfig.model_validate(_layer_config(request, "agent_app_user_prompt"))


def _llm(request: CreateRunRequest) -> DifyPluginLLMLayerConfig:
    return DifyPluginLLMLayerConfig.model_validate(_layer_config(request, "llm"))


def _soul_prompt_prefix(request: CreateRunRequest) -> str | list[str]:
    return PromptConfig.model_validate(_layer_config(request, "agent_soul_prompt")).prefix


def _dify_config(request: CreateRunRequest) -> DifyConfigLayerConfig:
    return DifyConfigLayerConfig.model_validate(_layer_config(request, DIFY_CONFIG_LAYER_ID))


def _model_profile(*modalities: DifyModelModality) -> ModelRuntimeProfileResolver:
    def resolve(*, run_context: DifyRunContext, provider_name: str, model_name: str) -> ModelRuntimeProfile:
        del run_context, provider_name, model_name
        return ModelRuntimeProfile(32_768, list(modalities))

    return resolve


def _image_content(*, url: str = "", base64_data: str = "") -> FilePromptMessageContentBuilder:
    def build(
        _file: File, /, *, image_detail_config: ImagePromptMessageContent.DETAIL | None = None
    ) -> ImagePromptMessageContent:
        return ImagePromptMessageContent(
            format="png",
            url=url,
            base64_data=base64_data,
            mime_type="image/png",
            filename="earth.png",
            detail=image_detail_config or ImagePromptMessageContent.DETAIL.LOW,
        )

    return build


def _snapshot_for_layer_names(layer_names: list[str]) -> SessionSnapshot:
    return SessionSnapshot(layers={name: {} for name in layer_names})


class TestAgentAppRuntimeRequestBuilder:
    def test_redaction_reads_current_request_without_changing_it(self, mocker: MockerFixture) -> None:
        """Skip serialization during preparation and mask credentials when diagnostics are requested."""
        serialize = mocker.spy(CreateRunRequest, "model_dump")
        result = _builder(dify_tools_builder=WorkflowAgentDifyToolsBuilder()).build(_ctx(_soul_with_model()))
        serialize.assert_not_called()
        result.request.metadata["access_token"] = "private"

        assert result.redacted_request["metadata"]["access_token"] == "[REDACTED]"
        serialize.assert_called_once()
        assert result.request.metadata["access_token"] == "private"

    def test_build_maps_soul_to_run_request(self) -> None:
        model_context_window_calls: list[tuple[DifyRunContext, str, str]] = []

        def resolve_profile(
            *,
            run_context: DifyRunContext,
            provider_name: str,
            model_name: str,
        ) -> ModelRuntimeProfile:
            model_context_window_calls.append((run_context, provider_name, model_name))
            return ModelRuntimeProfile(32_768, ["vision", "audio", "video", "document"])

        builder = _builder(model_profile_resolver=resolve_profile)
        context = _ctx(_soul_with_model())
        result = builder.build(context)

        req = result.request
        names = [layer.name for layer in req.composition.layers]
        assert names == [
            "agent_soul_prompt",
            "agent_app_user_prompt",
            "execution_context",
            "runtime",
            DIFY_SHELL_LAYER_ID,
            DIFY_CONFIG_LAYER_ID,
            "history",
            "llm",
            "read_media",
        ]
        # plugin_id / provider normalized for plugin-daemon transport.
        llm = _llm(req)
        assert llm.plugin_id == "langgenius/openai"
        assert llm.model_provider == "openai"
        assert llm.context_window_tokens == 32_768
        assert llm.supported_modalities == ["vision", "audio", "video", "document"]
        assert _layer_config(req, "read_media")["shell"] == "shell"
        assert model_context_window_calls == [(context.dify_context, "langgenius/openai/openai", "gpt-4o-mini")]
        # execution context carries conversation + agent_app invoke source.
        exec_ctx = DifyExecutionContextLayerConfig.model_validate(_layer_config(req, "execution_context"))
        assert exec_ctx.conversation_id == "conv-1"
        # Real Dify access context forwarded; agent run mode in agent_mode.
        assert exec_ctx.user_from == "end-user"
        assert exec_ctx.invoke_from == "web-app"
        assert exec_ctx.agent_mode == "agent_app"
        assert exec_ctx.trace_id == "trace-session-1"
        # LLM credentials are resolved by API and never enter the Agent request.
        redacted_llm = next(
            layer for layer in result.redacted_request["composition"]["layers"] if layer["name"] == "llm"
        )
        assert "credentials" not in redacted_llm["config"]
        assert result.metadata["conversation_id"] == "conv-1"

    def test_build_minimal_harness_trims_optional_layers(self):
        builder = _builder(dify_tools_builder=_PluginLayerBuilder())  # type: ignore[arg-type]
        soul = _soul_with_model().model_copy(
            update={"harness": AgentSoulHarnessConfig(profile=AgentHarnessProfile.MINIMAL)}
        )

        result = builder.build(_ctx(soul))

        names = [layer.name for layer in result.request.composition.layers]
        assert names[:9] == [
            "agent_soul_prompt",
            "agent_app_user_prompt",
            "execution_context",
            "runtime",
            DIFY_SHELL_LAYER_ID,
            DIFY_CONFIG_LAYER_ID,
            "history",
            "transcript",
            "llm",
        ]
        assert names[9] == "read_media"

    def test_build_sends_images_directly_to_vision_model(self) -> None:
        model_context_window_calls: list[tuple[DifyRunContext, str, str]] = []
        prompt_content_calls: list[tuple[File, ImagePromptMessageContent.DETAIL | None]] = []

        def resolve_profile(
            *,
            run_context: DifyRunContext,
            provider_name: str,
            model_name: str,
        ) -> ModelRuntimeProfile:
            model_context_window_calls.append((run_context, provider_name, model_name))
            return ModelRuntimeProfile(32_768, ["vision", "audio", "video", "document"])

        def to_prompt_message_content(
            file: File,
            *,
            image_detail_config: ImagePromptMessageContent.DETAIL | None = None,
        ) -> ImagePromptMessageContent:
            prompt_content_calls.append((file, image_detail_config))
            return ImagePromptMessageContent(
                format="png",
                url="https://files.example.com/earth.png?sign=secret",
                mime_type="image/png",
                filename="earth.png",
                detail=image_detail_config or ImagePromptMessageContent.DETAIL.LOW,
            )

        builder = _builder(
            model_profile_resolver=resolve_profile,
            prompt_message_content_builder=to_prompt_message_content,
        )

        context = _ctx(
            _soul_with_model(),
            query="Describe this image.",
            files=(_image_file(),),
            image_detail_config=ImagePromptMessageContent.DETAIL.HIGH,
        )
        result = builder.build(context)
        assert model_context_window_calls == [(context.dify_context, "langgenius/openai/openai", "gpt-4o-mini")]
        config = _user_prompt(result.request)

        assert config.text == "Describe this image."
        assert len(config.files) == 1
        image = config.files[0]
        assert image.delivery == "multimodal"
        assert image.type == "image"
        assert image.url == "https://files.example.com/earth.png?sign=secret"
        assert image.detail == "high"
        assert prompt_content_calls == [(_image_file(), ImagePromptMessageContent.DETAIL.HIGH)]

    def test_build_keeps_image_locator_for_non_vision_model(self) -> None:
        builder = _builder(model_profile_resolver=_model_profile())

        result = builder.build(_ctx(_soul_with_model(), query="Inspect the attachment.", files=(_image_file(),)))
        config = _user_prompt(result.request)

        assert config.text == "Inspect the attachment."
        assert [file.model_dump(exclude_none=True) for file in config.files] == [
            {
                "delivery": "download",
                "type": "image",
                "filename": "earth.png",
                "transfer_method": "local_file",
                "reference": build_file_reference(record_id="upload-file-1"),
            }
        ]

    @pytest.mark.parametrize("vision", [False, True])
    @pytest.mark.parametrize("transport", ["url", "base64"])
    @pytest.mark.parametrize("consumer", ["knowledge", "temporary", "native", "both"])
    # spec: agent-v2-conversation-runtime/offer-vision-uploads-to-a-delegating-parent
    def test_named_uploads_are_selectable_without_losing_vision_content(
        self, monkeypatch: pytest.MonkeyPatch, vision: bool, transport: str, consumer: str
    ) -> None:
        """Verify the actual model-facing content and avoid duplicate references when both features are active."""
        apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
        model_factory = RecordingModelFactory(schema=llm_schema(features=[ModelFeature.VISION] if vision else []))

        def image_content(
            file: File,
            *,
            image_detail_config: ImagePromptMessageContent.DETAIL | None = None,
        ) -> ImagePromptMessageContent:
            del image_detail_config
            return ImagePromptMessageContent(
                format="png",
                url=f"https://files.example.com/{file.filename}" if transport == "url" else "",
                base64_data="aW1hZ2UtYnl0ZXM=" if transport == "base64" else "",
                mime_type="image/png",
                filename=file.filename or "image.png",
                detail="low",
            )

        soul = _soul_with_model()
        knowledge_enabled = consumer in ("knowledge", "both")
        if knowledge_enabled:
            soul.knowledge = AgentSoulConfig.model_validate(
                {
                    "knowledge": {
                        "spaces": [
                            {
                                "id": "docs",
                                "control_space_id": "00000000-0000-4000-8000-000000000001",
                                "name": "Docs",
                            }
                        ]
                    }
                }
            ).knowledge
        if consumer in ("temporary", "both"):
            soul.allow_temporary_agents = True
        if consumer == "native":
            soul.call_agents = AgentSoulConfig.model_validate(
                {"call_agents": [{"kind": "dify", "agent_id": "11111111-1111-4111-8111-111111111111"}]}
            ).call_agents
        upload_ids = ["a013fb44-3e12-4f5d-8de2-000000000001", "a013fb44-3e12-4f5d-8de2-000000000002"]
        references = [build_file_reference(record_id=upload_id) for upload_id in upload_ids]
        # Cover both raw upload IDs and already-canonical references, with distinct filenames.
        files = tuple(
            File(
                file_id=upload_id,
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                reference=reference,
                filename=filename,
                extension=".png",
                mime_type="image/png",
                size=11,
            )
            for upload_id, reference, filename in zip(
                upload_ids, [upload_ids[0], references[1]], ["earth.png", "moon.png"], strict=True
            )
        )
        result = _builder(
            model_profile_resolver=_model_profile("vision") if vision else _model_profile(),
            prompt_message_content_builder=image_content,
            knowledge_model_factory=model_factory,
        ).build(_ctx(soul, query="Use the first image for this task.", files=files))
        layers = {layer.name: layer for layer in result.request.composition.layers}
        assert ("knowledge_fs" in layers) is knowledge_enabled
        config = DifyUserPromptLayerConfig.model_validate(layers["agent_app_user_prompt"].config)
        # Render the serialized request through the actual runtime module, not just the API DTO.
        http_client = httpx.AsyncClient()
        deps = Deps(
            layers={"agent_app_user_prompt": LayerData(config=json.loads(config.model_dump_json()), state={})},
            services=Services(plugin_daemon_http_client=http_client, dify_api_http_client=http_client),
            run_id="run-1",
        )
        prompts = user_prompt_layer.Capability("agent_app_user_prompt").build_user_content(deps)
        assert isinstance(prompts[0], str)
        assert json.loads(prompts[0].splitlines()[-1]) == [
            {"filename": file.filename, "transfer_method": "local_file", "reference": reference}
            for file, reference in zip(files, references, strict=True)
        ]
        assert len(prompts) == (3 if vision else 1)
        for content, file in zip(prompts[1:], files, strict=False):
            if transport == "url":
                assert isinstance(content, ImageUrl)
                assert content.url == f"https://files.example.com/{file.filename}"
            else:
                assert isinstance(content, BinaryContent)
                assert content.data == b"image-bytes"
            assert content.vendor_metadata == {"filename": file.filename, "detail": "low"}

    def test_build_preserves_inline_base64_transport_for_vision_model(self) -> None:
        builder = _builder(
            model_profile_resolver=_model_profile("vision"),
            prompt_message_content_builder=_image_content(base64_data="aW1hZ2UtYnl0ZXM="),
        )

        result = builder.build(_ctx(_soul_with_model(), query="Describe this image.", files=(_image_file(),)))
        config = _user_prompt(result.request)

        image = config.files[0]
        assert image.delivery == "multimodal"
        assert image.url is None
        assert image.base64_data == "aW1hZ2UtYnl0ZXM="

    def test_build_keeps_non_image_locator_when_vision_image_is_direct(self) -> None:
        builder = _builder(
            model_profile_resolver=_model_profile("vision"),
            prompt_message_content_builder=_image_content(url="https://files.example.com/earth.png"),
        )

        result = builder.build(
            _ctx(_soul_with_model(), files=(_image_file(), _document_file()), query="Compare the attachments.")
        )
        config = _user_prompt(result.request)

        assert config.text == "Compare the attachments."
        assert len(config.files) == 2
        image, download = config.files
        assert image.delivery == "multimodal"
        assert image.filename == "earth.png"
        assert download.model_dump(exclude_none=True) == {
            "delivery": "download",
            "type": "document",
            "filename": "brief.pdf",
            "transfer_method": "local_file",
            "reference": build_file_reference(record_id="upload-document-1"),
        }

    @pytest.mark.parametrize(
        ("previous_prompt", "current_prompt"),
        [("", "You are Iris."), ("You are Iris.", ""), ("You are Iris.", "You are Ada.")],
        ids=["prompt-added", "prompt-removed", "prompt-changed"],
    )
    def test_build_preserves_snapshot_when_prompt_changes(self, previous_prompt: str, current_prompt: str) -> None:
        builder = _builder()
        previous_soul = _soul(prompt={"system_prompt": previous_prompt})
        previous_request = builder.build(
            _ctx(previous_soul, agent_config_version_kind=AgentConfigVersionKind.DRAFT)
        ).request
        snapshot = _snapshot_for_layer_names([layer.name for layer in previous_request.composition.layers])
        current_soul = _soul(prompt={"system_prompt": current_prompt})

        result = builder.build(
            _ctx(current_soul, agent_config_version_kind=AgentConfigVersionKind.DRAFT, session_snapshot=snapshot)
        )
        assert result.request.session_snapshot is snapshot
        assert ("agent_soul_prompt" in {s.name for s in result.request.composition.layers}) == bool(current_prompt)

    def test_build_wraps_agent_soul_prompt_for_build_draft(self) -> None:
        result = _builder().build(
            _ctx(_soul_with_model(), agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT)
        )

        prefix = _soul_prompt_prefix(result.request)
        assert isinstance(prefix, str)
        assert prefix.startswith("You are running in build mode.")
        assert "```text\nYou are Iris.\n```" in prefix

    def test_build_propagates_draft_version_kind_without_wrapping_prompt(self) -> None:
        result = _builder().build(_ctx(_soul_with_model(), agent_config_version_kind=AgentConfigVersionKind.DRAFT))

        assert _soul_prompt_prefix(result.request) == "You are Iris."
        execution_context = DifyExecutionContextLayerConfig.model_validate(
            _layer_config(result.request, "execution_context")
        )
        assert execution_context.agent_config_version_kind == "draft"
        config_version = _dify_config(result.request).config_version
        assert config_version is not None
        assert config_version.kind == "draft"

    def test_build_includes_plugin_tools_layer_returned_by_injected_builder_for_draft(self) -> None:
        soul = _soul_with_dify_tool(ToolProviderType.PLUGIN, "langgenius/time/time", "current_time")
        tools_builder = _PluginLayerBuilder()
        builder = _builder(dify_tools_builder=tools_builder)

        result = builder.build(
            _ctx(soul, agent_config_version_kind=AgentConfigVersionKind.DRAFT, capture_available_tools=True)
        )

        names = [layer.name for layer in result.request.composition.layers]
        assert DIFY_PLUGIN_TOOLS_LAYER_ID in names
        assert DIFY_CORE_TOOLS_LAYER_ID not in names
        plugin_tool = next(
            tool for tool in result.available_tools if tool.tool_ref == "plugin:langgenius/time/time/current_time"
        )
        assert plugin_tool.name == "current_time"
        assert plugin_tool.display_name == "Current Time"
        assert plugin_tool.input_schema == {"type": "object", "properties": {}, "required": []}
        assert result.tool_labels["current_time"]["zh_Hans"] == "当前时间"
        tools_builder.tool_labels["current_time"]["en_US"] = "Renamed"
        assert result.tool_labels["current_time"]["en_US"] == "Current Time"
        assert "Current Time" not in result.request.model_dump_json()
        assert "tool_labels" not in result.request.model_dump_json()

    def test_build_includes_plugin_tools_layer_returned_by_injected_builder_for_snapshot(self) -> None:
        soul = _soul_with_dify_tool(ToolProviderType.PLUGIN, "langgenius/time/time", "current_time")
        tools_builder = _PluginLayerBuilder()
        builder = _builder(dify_tools_builder=tools_builder)

        result = builder.build(_ctx(soul, agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT))

        names = [layer.name for layer in result.request.composition.layers]
        assert DIFY_PLUGIN_TOOLS_LAYER_ID in names
        assert DIFY_CORE_TOOLS_LAYER_ID not in names
        assert result.available_tools == ()
        assert result.tool_labels["current_time"]["en_US"] == "Current Time"

    def test_build_includes_core_tools_layer_returned_by_injected_builder(self) -> None:
        soul = _soul_with_dify_tool(ToolProviderType.BUILT_IN, "audio", "transcribe")
        builder = _builder(dify_tools_builder=_CoreLayerBuilder())

        result = builder.build(_ctx(soul, capture_available_tools=True))

        names = [layer.name for layer in result.request.composition.layers]
        assert DIFY_CORE_TOOLS_LAYER_ID in names
        assert DIFY_PLUGIN_TOOLS_LAYER_ID not in names
        assert result.available_tools[0].tool_ref == "core:builtin/audio/transcribe"
        assert result.available_tools[0].name == "transcribe"
        assert result.available_tools[0].display_name == "Speech To Text"
        assert result.tool_labels["transcribe"]["zh_Hans"] == "语音转文字"

    @pytest.mark.parametrize(
        "plugin_id",
        [
            "langgenius/openai:0.4.2@21195ee1321849e0a7d4b3f6b2fd8c2be23ea6c7182e1b444ecc4c1711b52468",
            "langgenius/openai/openai",
        ],
        ids=["marketplace", "legacy-three-segment"],
    )
    def test_build_normalizes_model_plugin_id(self, plugin_id: str) -> None:
        soul = _soul_with_model()
        assert soul.model is not None
        soul.model.plugin_id = plugin_id

        result = _builder().build(_ctx(soul))

        assert _llm(result.request).plugin_id == "langgenius/openai"
        assert _llm(result.request).model_provider == "openai"
        assert result.available_tools == ()

    def test_build_runs_legacy_knowledge_without_shell(self, monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=False)
        soul = _soul(
            knowledge={
                "sets": [
                    {
                        "id": "support",
                        "name": "Support KB",
                        "datasets": [{"id": "dataset-1"}, {"id": "dataset-2"}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {
                            "mode": "multiple",
                            "top_k": 3,
                            "score_threshold": None,
                        },
                    }
                ],
            },
        )
        result = _builder().build(_ctx(soul))
        layers = {layer.name: layer for layer in result.request.composition.layers}
        assert "knowledge" in layers
        assert "knowledge_fs" not in layers
        assert DifyKnowledgeBaseLayerConfig.model_validate(layers["knowledge"].config).sets[0].id == "support"

    def test_build_runs_classic_and_agent_knowledge_together(self, monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
        model_factory = RecordingModelFactory(schema=llm_schema(features=[]))
        soul = _soul_with_model()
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

        tool_builder = _NoToolsBuilder()
        result = _builder(dify_tools_builder=tool_builder, knowledge_model_factory=model_factory).build(_ctx(soul))
        layers = {layer.name: layer for layer in result.request.composition.layers}
        assert DifyKnowledgeBaseLayerConfig.model_validate(layers["knowledge"].config).sets[0].id == "classic"
        assert DifyKnowledgeFsLayerConfig.model_validate(layers["knowledge_fs"].config).spaces[0].id == "new"
        assert [space.id for space in tool_builder.knowledge_fs_spaces] == ["new", "other"]

    def test_build_raises_when_model_missing(self) -> None:
        builder = _builder()
        with pytest.raises(AgentAppRuntimeRequestBuildError) as exc:
            builder.build(_ctx(AgentSoulConfig()))
        assert exc.value.error_code == "agent_model_not_configured"

    def test_build_maps_agent_soul_shell_settings_to_shell_layer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
        soul = _soul(
            tools={
                "cli_tools": [
                    {
                        "name": "ripgrep",
                        "install_command": "apt-get install -y ripgrep",
                        "env": {"secret_refs": [{"name": "RG_AUTH", "value": "tool-inline-secret"}]},
                    }
                ]
            },
            env={
                "variables": [{"name": "PROJECT_NAME", "value": "demo"}],
                "secret_refs": [{"name": "DATABASE_URL", "value": "postgres://user:pass@db/app"}],
            },
            sandbox={"provider": "independent", "config": {"cpu": 2}},
        )
        result = _builder().build(_ctx(soul, capture_available_tools=True))

        dumped = result.request.model_dump(mode="json")
        shell_config = {layer["name"]: layer for layer in dumped["composition"]["layers"]}[DIFY_SHELL_LAYER_ID][
            "config"
        ]
        assert shell_config["cli_tools"][0]["install_commands"] == ["apt-get install -y ripgrep"]
        assert shell_config["env"] == [
            {"name": "PROJECT_NAME", "value": "demo"},
            {"name": "DATABASE_URL", "value": "postgres://user:pass@db/app"},
        ]
        assert shell_config["cli_tools"][0]["env"] == [{"name": "RG_AUTH", "value": "tool-inline-secret"}]
        assert "sandbox" not in shell_config
        redacted_shell_config = {layer["name"]: layer for layer in result.redacted_request["composition"]["layers"]}[
            DIFY_SHELL_LAYER_ID
        ]["config"]
        assert redacted_shell_config["env"] == [
            {"name": "PROJECT_NAME", "value": "[REDACTED]"},
            {"name": "DATABASE_URL", "value": "[REDACTED]"},
        ]
        assert redacted_shell_config["cli_tools"][0]["env"] == [{"name": "RG_AUTH", "value": "[REDACTED]"}]
        serialized_redacted = json.dumps(result.redacted_request)
        assert "postgres://user:pass@db/app" not in serialized_redacted
        assert "tool-inline-secret" not in serialized_redacted
        assert result.metadata["agent_tools"] == {
            "dify_tool_count": 0,
            "dify_tool_names": [],
            "cli_tool_count": 1,
        }
        assert [tool.name for tool in result.available_tools] == [
            "shell_run",
            "shell_wait",
            "shell_input",
            "shell_interrupt",
        ]

    @pytest.mark.parametrize(
        ("inputs", "expected_block"),
        [
            (
                {"second": "中文\nnext", "first": 0, "flag": False, "empty": "", "null": None, "secret": "hidden"},
                '- first: 0\n- second: "中文\\nnext"\n- flag: false',
            ),
            ({"second": ["a", 2], "first": {"key": "值"}}, '- first: {"key": "值"}\n- second: ["a", 2]'),
            ({"empty": "", "null": None, "secret": "hidden"}, None),
            ({}, None),
            ({"first": "  "}, '- first: "  "'),
        ],
        ids=["mixed", "nested", "all-skipped", "empty", "whitespace"],
    )
    def test_build_injects_only_declared_nonempty_inputs_in_declaration_order(
        self, inputs: dict[str, _AppInputValue], expected_block: str | None
    ) -> None:
        soul = _soul_with_model()
        soul.app_variables = [
            AppVariableConfig(name=name, type="text-input") for name in ("first", "second", "flag", "empty", "null")
        ]
        query = "  original\n用户消息  "
        context = replace(_ctx(soul, query=query), inputs=inputs)
        result = _builder().build(context)

        expected = (
            query
            if expected_block is None
            else (
                "App inputs for this run:\n"
                + expected_block
                + "\nThe above app inputs are run-specific. Do not treat them as Agent Soul or persistent memory.\n\n"
                + query
            )
        )
        assert _user_prompt(result.request).text == expected

    @pytest.mark.parametrize("query", ["", "  \n\t"])
    def test_build_rejects_blank_query_with_inputs(self, query: str) -> None:
        soul = _soul_with_model()
        soul.app_variables = [AppVariableConfig(name="name", type="text-input")]
        context = replace(_ctx(soul, query=query), inputs={"name": "value"})
        builder = _builder()

        with pytest.raises(ValidationError, match="prompt must not be blank"):
            builder.build(context)

    def test_build_rejects_non_json_input(self) -> None:
        soul = _soul_with_model()
        soul.app_variables = [AppVariableConfig(name="name", type="text-input")]
        context = replace(_ctx(soul), inputs={"name": object()})
        builder = _builder()

        with pytest.raises(TypeError, match="not JSON serializable"):
            builder.build(context)


# ── Agent config layer declaration on the Agent App surface ──────────────────


def _soul_with_model_and_skill() -> AgentSoulConfig:
    return _soul(
        prompt={"system_prompt": "Use [§skill:tender-analyzer:Tender Analyzer§]"},
        config_skills=[{"name": "tender-analyzer", "description": "Parses RFPs.", "file_id": "tool-file-1"}],
        config_files=[{"name": "sample.pdf", "file_kind": "upload_file", "file_id": "upload-file-1"}],
        config_note="Read the proposal first.",
    )


class TestAgentAppConfigLayer:
    def test_config_layer_injected(self) -> None:
        result = _builder().build(_ctx(_soul_with_model_and_skill()))

        assert _layer_config(result.request, DIFY_CONFIG_LAYER_ID)["shell"] == DIFY_SHELL_LAYER_ID
        validated_config = _dify_config(result.request)
        assert validated_config.agent_id == "agent-1"
        assert validated_config.config_version is not None
        assert validated_config.config_version.id == "snap-1"
        assert validated_config.config_version.kind == "snapshot"
        assert validated_config.config_version.writable is False
        assert [skill.name for skill in validated_config.skills] == ["tender-analyzer"]
        assert [file_ref.name for file_ref in validated_config.files] == ["sample.pdf"]
        assert validated_config.note == "Read the proposal first."
        assert validated_config.mentioned_skill_names == ["tender-analyzer"]
        assert validated_config.mentioned_file_names == []
        # shell enters first; config uses that shell to materialize mentioned targets.
        names = [layer.name for layer in result.request.composition.layers]
        assert names.index(DIFY_SHELL_LAYER_ID) == names.index("execution_context") + 2
        assert names.index(DIFY_CONFIG_LAYER_ID) == names.index(DIFY_SHELL_LAYER_ID) + 1

    def test_config_layer_includes_note_as_read_only_data_for_every_agent_app_run(self):
        builder = _builder(dify_tools_builder=_NoToolsBuilder())  # type: ignore[arg-type]
        minimal_soul = _soul_with_model_and_skill().model_copy(
            update={"harness": AgentSoulHarnessConfig(profile=AgentHarnessProfile.MINIMAL)}
        )

        minimal = builder.build(_ctx(minimal_soul))
        minimal_config = next(
            layer for layer in minimal.request.composition.layers if layer.name == DIFY_CONFIG_LAYER_ID
        )
        minimal_note = DifyConfigLayerConfig.model_validate(minimal_config.config)
        assert minimal_note.note == "Read the proposal first."
        assert "note_writable" not in minimal_note.model_dump()

        standard = builder.build(_ctx(_soul_with_model_and_skill()))
        standard_config = next(
            layer for layer in standard.request.composition.layers if layer.name == DIFY_CONFIG_LAYER_ID
        )
        standard_note = DifyConfigLayerConfig.model_validate(standard_config.config)
        assert standard_note.note == "Read the proposal first."
        assert "note_writable" not in standard_note.model_dump()

    def test_config_layer_present_when_agent_soul_has_no_config_assets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(monkeypatch, AGENT_SHELL_ENABLED=True)
        result = _builder().build(_ctx(_soul_with_model()))

        assert _dify_config(result.request).model_dump(mode="json") == {
            "shell": "shell",
            "agent_id": "agent-1",
            "config_version": {"id": "snap-1", "kind": "snapshot", "writable": False},
            "skills": [],
            "files": [],
            "env_keys": [],
            "note": "",
            "mentioned_skill_names": [],
            "mentioned_file_names": [],
            "expose_cli_help": True,
        }
        shell_config = _layer_config(result.request, DIFY_SHELL_LAYER_ID)
        assert shell_config["execution_context"] == "execution_context"
        assert shell_config["runtime"] == "runtime"

    def test_config_layer_for_build_draft_marks_config_writable(self) -> None:
        result = _builder().build(
            _ctx(_soul_with_model_and_skill(), agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT)
        )

        assert _dify_config(result.request).model_dump(mode="json") == {
            "shell": "shell",
            "agent_id": "agent-1",
            "config_version": {"id": "snap-1", "kind": "build_draft", "writable": True},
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
            "mentioned_file_names": [],
            "expose_cli_help": True,
        }

    # spec: agent-v2-skills/use-an-earlier-snapshot-after-publishing-different-bindings
    # spec: agent-v2-skills/use-draft-bindings-before-publishing
    @pytest.mark.parametrize("kind", list(AgentConfigVersionKind))
    def test_config_layer_uses_selected_workspace_skill_bindings(
        self, sqlite_session: Session, kind: AgentConfigVersionKind
    ) -> None:
        """Resolve the prompt and the advertised Skill from the same conversation or draft configuration."""
        agent = make_test_agent()
        agent.active_config_snapshot_id = "snap-2"
        sqlite_session.add(agent)
        add_bound_workspace_skill(sqlite_session, agent=agent, snapshot_id="snap-2", name="active-only")
        add_bound_workspace_skill(
            sqlite_session,
            agent=agent,
            snapshot_id="snap-1" if kind == AgentConfigVersionKind.SNAPSHOT else None,
            name="workspace-skill",
        )
        sqlite_session.commit()
        soul = _soul_with_model()
        soul.prompt.system_prompt = "Use [§skill:workspace-skill:Workspace Skill§]."

        result = AgentAppRuntimeRequestBuilder(model_profile_resolver=_default_model_profile).build(
            _ctx(soul, agent_config_version_kind=kind)
        )

        layer = _dify_config(result.request)
        assert [(skill.name, skill.description) for skill in layer.skills] == [
            ("workspace-skill", "Published description")
        ]
        assert layer.mentioned_skill_names == ["workspace-skill"]
        prefix = _soul_prompt_prefix(result.request)
        assert isinstance(prefix, str)
        assert "Use workspace-skill." in prefix.splitlines()

    @pytest.mark.parametrize(
        ("system_prompt", "expected_prefix"),
        [
            (
                "Use [§skill:tender-analyzer:Tender Analyzer§] and [§file:sample.pdf:sample.pdf§].",
                "Use tender-analyzer and sample.pdf.",
            ),
            (
                "Use [§skill:tender-analyzer:Tender Analyzer§] and [§file:sample.pdf:sample.pdf§]",
                "Use tender-analyzer and sample.pdf",
            ),
        ],
    )
    def test_agent_app_runtime_expands_config_mentions_in_agent_soul_prompt(
        self,
        system_prompt: str,
        expected_prefix: str,
    ) -> None:
        soul = _soul_with_model_and_skill()
        soul.prompt.system_prompt = system_prompt
        result = _builder().build(_ctx(soul))

        assert _soul_prompt_prefix(result.request) == expected_prefix

    def test_agent_app_runtime_missing_config_mentions_fall_back_without_marker_leak(
        self,
    ) -> None:
        soul = _soul_with_model()
        soul.prompt.system_prompt = (
            "Use [§skill:ghost-skill:Ghost Skill§], [§file:ghost.txt:Ghost File§], and [§file:no-label.txt§]."
        )
        result = _builder().build(_ctx(soul))

        assert _soul_prompt_prefix(result.request) == "Use Ghost Skill, Ghost File, and no-label.txt."
        assert [warning["code"] for warning in result.metadata["runtime_support"]["unsupported_runtime_warnings"]] == [
            "mention_target_missing",
            "mention_target_missing",
            "mention_target_missing",
        ]

    def test_agent_app_runtime_decrypts_difyctl_pat_into_shell_layer_and_omits_when_none(self) -> None:
        decrypt_calls: list[tuple[str, str]] = []

        def fake_decrypt(tenant_id: str, ciphertext: str) -> str:
            decrypt_calls.append((tenant_id, ciphertext))
            return "dpat_agent_app_decrypted_secret"

        builder = _builder(token_decryptor=fake_decrypt)

        without_pat = builder.build(_ctx(_soul_with_model(), difyctl_pat_encrypted=None))
        assert "difyctl_token" not in _layer_config(without_pat.request, DIFY_SHELL_LAYER_ID)
        assert decrypt_calls == []

        with_pat = builder.build(_ctx(_soul_with_model(), difyctl_pat_encrypted="enc:agent-app-pat"))
        assert decrypt_calls == [("tenant-1", "enc:agent-app-pat")]
        shell_with = _layer_config(with_pat.request, DIFY_SHELL_LAYER_ID)
        assert shell_with["difyctl_token"] == "dpat_agent_app_decrypted_secret"
        redacted_shell = next(
            layer["config"]
            for layer in with_pat.redacted_request["composition"]["layers"]
            if layer["name"] == DIFY_SHELL_LAYER_ID
        )
        assert redacted_shell["difyctl_token"] == "[REDACTED]"
        assert "dpat_agent_app_decrypted_secret" not in json.dumps(with_pat.redacted_request)
