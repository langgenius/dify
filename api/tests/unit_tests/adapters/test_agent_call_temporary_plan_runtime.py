"""Actual captured-plan crypto and request composition preserve Temporary capability boundaries."""

import json
from dataclasses import dataclass, replace
from datetime import timedelta
from uuid import uuid4

import pytest
from dify_agent.layers.config import (
    DifyConfigFileConfig,
    DifyConfigLayerConfig,
    DifyConfigSkillConfig,
    DifyConfigVersionConfig,
)
from dify_agent.layers.dify_plugin import DifyPluginToolsLayerConfig
from dify_agent.layers.execution_context import ApplicationTracingContext, DifyExecutionContextLayerConfig
from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from dify_agent.protocol.knowledge_fs import KnowledgeFsBinding
from dify_agent.protocol.snapshot import SessionSnapshot
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_temporary_plan import (
    InheritedToolGrant,
    ResolvedRuntimeSkill,
    TemporaryExecutionPlan,
    capture_temporary_configuration,
    open_temporary_configuration,
    seal_temporary_configuration,
)
from adapters.agent_call_temporary_runtime import prepare_temporary_run
from clients.agent_backend import AgentBackendModelConfig
from core.agent.entities import AgentToolEntity
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom
from core.app.file_access.scope import get_current_file_access_scope
from core.app.llm.model_access import ModelRuntimeProfile
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolDescription, ToolEntity, ToolIdentity, ToolProviderType
from core.tools.errors import ToolProviderNotFoundError
from core.tools.plugin_tool.tool import PluginTool
from core.tools.tool_manager import ToolManager
from core.workflow.file_reference import build_file_reference, resolve_file_record_id
from graphon.file import File, FileTransferMethod, FileType
from libs.datetime_utils import naive_utc_now
from models.agent_config_entities import AgentSoulConfig, AgentSoulDifyToolConfig, AgentSoulDifyToolCredentialRef
from models.enums import CreatorUserRole
from services.agent_calls.contracts import (
    DispatchInput,
    DispatchPermit,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
)
from services.agent_calls.native_execution import NativeChildUnavailableError
from tests.helpers.unit.model_factories import make_upload_file

_KEY = b"temporary-plan-test-stable-key"
_INSTALLATION = "langgenius/search:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Case:
    scope: ParentScope
    source_run_id: str
    soul: AgentSoulConfig
    grant: InheritedToolGrant
    raw: TemporaryCallConfiguration
    sealed: TemporaryCallConfiguration

    def attempt(self, materials: tuple[str, ...] = ()) -> DispatchInput:
        return DispatchInput(
            scope=self.scope,
            permit=DispatchPermit(_id(), _id(), Target(TargetKind.TEMPORARY, _id()), self.source_run_id, _id()),
            input_data={"prompt": "Only the explicit delegated task", "background": "Selected context"},
            material_ids=materials,
            output_format=None,
            previous_call_id=None,
            context_generation=1,
            deadline_at=naive_utc_now() + timedelta(minutes=5),
            execution_ref=None,
            stop_requested_at=None,
            parent_closed_at=None,
            temporary_configuration=self.sealed,
        )


def _capture(
    scope: ParentScope,
    soul: AgentSoulConfig,
    grant: InheritedToolGrant,
    *,
    knowledge_fs: DifyKnowledgeFsLayerConfig | None = None,
) -> TemporaryCallConfiguration | None:
    return capture_temporary_configuration(
        configuration_id=_id(),
        configuration_kind="snapshot",
        soul=soul,
        model=AgentBackendModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="frozen-parent-model",
            model_settings={"temperature": 0.25, "max_tokens": 2048},
            context_window_tokens=4096,
            supported_modalities=["vision", "document"],
        ),
        invoke_from=InvokeFrom.WEB_APP if scope.surface == ParentSurface.AGENT_APP else InvokeFrom.DEBUGGER,
        agent_mode="agent_app" if scope.surface == ParentSurface.AGENT_APP else "workflow_run",
        connection_context=None,
        workflow_id=_id() if scope.surface == ParentSurface.WORKFLOW else None,
        node_id="source-node" if scope.surface == ParentSurface.WORKFLOW else None,
        tools=(grant,),
        knowledge=None,
        knowledge_fs=knowledge_fs,
        shell=DifyShellLayerConfig.model_validate(
            {
                "env": [{"name": "ENV_SECRET", "value": "private-shell-value"}],
                "secret_refs": [{"name": "HOST_KEY", "ref": "ref-only"}],
            }
        ),
        config=DifyConfigLayerConfig(
            agent_id=scope.parent_agent_id,
            config_version=DifyConfigVersionConfig(id="parent-private-config-version"),
            note="private-parent-note",
            files=[DifyConfigFileConfig(name="private-parent-file")],
            skills=[
                DifyConfigSkillConfig(name="approved"),
                DifyConfigSkillConfig(name="runtime-approved"),
                DifyConfigSkillConfig(name="unapproved"),
            ],
        ),
        runtime_skills=[ResolvedRuntimeSkill(name="runtime-approved", archive_id="runtime-archive")],
    )


@pytest.fixture(params=list(ParentSurface))
def planned(request: pytest.FixtureRequest) -> _Case:
    surface: ParentSurface = request.param
    run_id = _id()
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=run_id,
        parent_run_id=run_id,
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.END_USER if surface == ParentSurface.AGENT_APP else PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=run_id if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )
    tool = AgentSoulDifyToolConfig(
        provider_type=ToolProviderType.PLUGIN,
        provider_id="langgenius/search/search",
        tool_name="search",
        credential_ref=AgentSoulDifyToolCredentialRef(id="authoring-default"),
        max_calls_per_run=3,
    )
    grant = InheritedToolGrant(
        name="search",
        config=tool,
        credential_id="parent-selected-credential",
        connection_id=None,
        plugin_installation=_INSTALLATION,
    )
    soul = AgentSoulConfig.model_validate(
        {
            "allow_temporary_agents": True,
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "frozen-parent-model",
            },
            "prompt": {"system_prompt": "private-parent-prompt"},
            "config_note": "private-parent-note",
            "config_files": [{"name": "private-parent-file", "file_id": _id(), "file_kind": "upload_file"}],
            "config_skills": [{"name": "approved", "file_id": "config-archive"}],
            "memory": {"artifacts": [{"name": "private-parent-memory", "url": "https://private.invalid/memory"}]},
            "app_variables": [
                {"name": "private-parent-variable", "type": "text-input", "default": "private-parent-default"}
            ],
        }
    )
    raw = _capture(scope, soul, grant)
    assert raw is not None
    sealed = seal_temporary_configuration(raw, secret=_KEY, tenant_id=scope.tenant_id, source_run_id=run_id)
    assert sealed is not None
    return _Case(scope, run_id, soul, grant, raw, sealed)


def test_capture_requires_opt_in_and_excludes_parent_scratch_configuration(planned: _Case) -> None:
    legacy = AgentSoulConfig.model_validate(planned.soul.model_dump(exclude={"call_agents", "allow_temporary_agents"}))
    assert _capture(planned.scope, legacy, planned.grant) is None
    assert (
        _capture(planned.scope, legacy.model_copy(update={"allow_temporary_agents": True}), planned.grant) is not None
    )
    assert _capture(planned.scope, planned.soul.model_copy(update={"model": None}), planned.grant) is None
    payload = json.dumps(planned.raw.data)
    for marker in (
        "private-parent-prompt",
        "private-parent-note",
        "private-parent-file",
        "private-parent-memory",
        "private-parent-variable",
        "private-parent-default",
    ):
        assert marker not in payload
    plan = TemporaryExecutionPlan.model_validate(planned.raw.data)
    assert {(asset.name, asset.archive_id) for asset in plan.skills} == {
        ("approved", "config-archive"),
        ("runtime-approved", "runtime-archive"),
    }
    pinned = plan.tools[0].pin_credential().credential_ref
    assert pinned is not None
    assert pinned.id == "parent-selected-credential"
    assert "archive_id" not in json.dumps([skill.model_dump(mode="json") for skill in plan.skill_descriptions])


def test_sealed_capture_hides_values_and_exact_replay_round_trips(planned: _Case) -> None:
    encoded = json.dumps(planned.sealed.data)
    assert "private-shell-value" not in encoded
    assert "parent-selected-credential" not in encoded
    assert "frozen-parent-model" not in encoded
    assert (
        seal_temporary_configuration(
            planned.raw, secret=_KEY, tenant_id=planned.scope.tenant_id, source_run_id=planned.source_run_id
        )
        == planned.sealed
    )
    restored = open_temporary_configuration(
        planned.sealed, secret=_KEY, tenant_id=planned.scope.tenant_id, source_run_id=planned.source_run_id
    )
    assert restored == TemporaryExecutionPlan.model_validate(planned.raw.data)
    assert restored.shell.env[0].value == "private-shell-value"
    assert (
        seal_temporary_configuration(
            None, secret=_KEY, tenant_id=planned.scope.tenant_id, source_run_id=planned.source_run_id
        )
        is None
    )


@pytest.mark.parametrize("changed", ["tenant", "source", "configuration", "kind", "key", "ciphertext"])
def test_sealed_capture_rejects_changed_authority_or_payload(planned: _Case, changed: str) -> None:
    capture = planned.sealed
    if changed == "configuration":
        capture = replace(capture, configuration_id=_id())
    elif changed == "kind":
        capture = replace(capture, configuration_kind="draft")
    elif changed == "ciphertext":
        capture = replace(capture, data={"sealed": "invalid-ciphertext"})
    with pytest.raises(ValueError, match="Temporary configuration is unavailable"):
        open_temporary_configuration(
            capture,
            secret=b"other-key" if changed == "key" else _KEY,
            tenant_id=_id() if changed == "tenant" else planned.scope.tenant_id,
            source_run_id=_id() if changed == "source" else planned.source_run_id,
        )


@dataclass
class _Resolved:
    calls: list[tuple[str, str, str | None, InvokeFrom, AgentToolEntity]]
    model_calls: list[DifyRunContext]
    changed: str | None = None


@pytest.fixture
def resolved(planned: _Case, monkeypatch: pytest.MonkeyPatch) -> _Resolved:
    state = _Resolved([], [])

    def tool(
        tenant_id: str,
        app_id: str,
        agent_tool: AgentToolEntity,
        user_id: str | None = None,
        invoke_from: InvokeFrom = InvokeFrom.DEBUGGER,
        variable_pool: object | None = None,
        allow_file_parameters: bool = False,
        use_default_for_missing_form_parameters: bool = False,
    ) -> PluginTool:
        del variable_pool
        assert allow_file_parameters
        assert use_default_for_missing_form_parameters
        state.calls.append((tenant_id, app_id, user_id, invoke_from, agent_tool))
        if state.changed == "revoked":
            raise ToolProviderNotFoundError("Selected credential was revoked")
        runtime = ToolRuntime(
            tenant_id=tenant_id,
            user_id=user_id,
            credential_id="replacement-credential" if state.changed == "credential" else planned.grant.credential_id,
            connection_id="replacement-connection" if state.changed == "connection" else planned.grant.connection_id,
            credentials={"api_key": "fresh-provider-secret"},
        )
        entity = ToolEntity(
            identity=ToolIdentity(author="test", name="search", provider="search", label=I18nObject(en_US="Search")),
            description=ToolDescription(human=I18nObject(en_US="Search"), llm="Search"),
            parameters=[],
        )
        return PluginTool(
            entity,
            runtime,
            tenant_id,
            "icon.svg",
            "changed-installation" if state.changed == "installation" else _INSTALLATION,
        )

    def model(*, run_context: DifyRunContext, provider_name: str, model_name: str) -> ModelRuntimeProfile:
        assert provider_name == "langgenius/openai/openai"
        assert model_name == "frozen-parent-model"
        state.model_calls.append(run_context)
        return ModelRuntimeProfile(8192, ["document"])

    monkeypatch.setattr(ToolManager, "get_agent_tool_runtime", tool)
    monkeypatch.setattr("adapters.agent_call_temporary_runtime.model_access.resolve_model_runtime_profile", model)
    return state


def test_temporary_request_with_knowledge_fs_includes_shell(
    planned: _Case,
    resolved: _Resolved,
) -> None:
    knowledge_fs = DifyKnowledgeFsLayerConfig(spaces=[KnowledgeFsBinding(id="kb-1", control_space_id=_id(), name="KB")])
    captured = _capture(planned.scope, planned.soul, planned.grant, knowledge_fs=knowledge_fs)
    assert captured is not None
    sealed = seal_temporary_configuration(
        captured,
        secret=_KEY,
        tenant_id=planned.scope.tenant_id,
        source_run_id=planned.source_run_id,
    )
    attempt = replace(planned.attempt(), temporary_configuration=sealed)
    directory = f"outputs/{attempt.permit.context_id}"
    request = prepare_temporary_run(
        attempt,
        binding_id=_id(),
        backend_binding_ref="temporary-binding",
        session_snapshot=None,
        output_directory=directory,
        files=(),
        secret=_KEY,
    )
    layers = {layer.name: layer.config for layer in request.composition.layers}
    assert DifyKnowledgeFsLayerConfig.model_validate(layers["knowledge_fs"]).spaces == knowledge_fs.spaces
    assert DifyShellLayerConfig.model_validate(layers["shell"]).output_directory == directory
    assert request.idempotency_key == f"agent-call-temporary:{attempt.permit.call_id}"
    assert resolved.model_calls[0].app_id == planned.scope.app_id


@pytest.mark.parametrize("traced", [False, True])
def test_runtime_reauthorizes_selected_credential_and_builds_only_scoped_explicit_request(
    planned: _Case,
    resolved: _Resolved,
    sqlite_session_factory: sessionmaker[Session],
    traced: bool,
) -> None:
    with sqlite_session_factory.begin() as session:
        upload = make_upload_file(
            tenant_id=planned.scope.tenant_id,
            created_by=planned.scope.principal_id,
            created_by_role=CreatorUserRole.END_USER
            if planned.scope.principal_kind == PrincipalKind.END_USER
            else CreatorUserRole.ACCOUNT,
        )
        session.add(upload)
        session.flush()
        upload_id = upload.id
        selected = File(
            file_type=FileType.DOCUMENT,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference=build_file_reference(record_id=upload_id),
            filename=upload.name,
            extension=upload.extension,
            mime_type=upload.mime_type,
            size=upload.size,
        )
    attempt = planned.attempt((upload_id,))
    history = SessionSnapshot(layers={"history": {"messages": []}})
    tracing = (
        ApplicationTracingContext(
            run_id=uuid4(),
            invocation_id=uuid4(),
            trace_id=uuid4().hex,
            parent_span_id=uuid4().hex[:16],
            session_id="parent session",
            capture_content=False,
        )
        if traced
        else None
    )
    request = prepare_temporary_run(
        attempt,
        binding_id=_id(),
        backend_binding_ref="temporary-binding",
        session_snapshot=history,
        output_directory=f"outputs/{attempt.permit.context_id}",
        files=(selected,),
        secret=_KEY,
        tracing=tracing,
    )
    layers = {layer.name: layer.config for layer in request.composition.layers}
    assert set(layers) == {
        "agent_soul_prompt",
        "agent_app_user_prompt",
        "execution_context",
        "runtime",
        "shell",
        "config",
        "history",
        "llm",
        "read_media",
        "tools",
        "agent_call_child",
    }
    execution = DifyExecutionContextLayerConfig.model_validate(layers["execution_context"])
    assert execution.tenant_id == planned.scope.tenant_id
    assert execution.app_id == planned.scope.app_id
    assert execution.user_id == planned.scope.principal_id
    assert execution.user_from == ("end-user" if planned.scope.principal_kind == PrincipalKind.END_USER else "account")
    assert execution.invoke_from == ("web-app" if planned.scope.surface == ParentSurface.AGENT_APP else "debugger")
    assert execution.conversation_id == attempt.permit.context_id != planned.scope.conversation_id
    assert execution.workflow_run_id == planned.scope.workflow_run_id
    assert execution.node_execution_id == planned.scope.parent_node_execution_id
    assert execution.tracing == tracing
    assert execution.trace_id == (tracing.session_id if tracing is not None else None)
    assert execution.agent_config_version_id is None
    assert execution.agent_config_version_kind is None
    assert execution.temporary_call is not None
    assert str(execution.temporary_call.call_id) == attempt.permit.call_id
    config = DifyConfigLayerConfig.model_validate(layers["config"])
    assert config.agent_id is None
    assert config.config_version is None
    assert config.files == []
    assert config.note == ""
    assert {skill.name for skill in config.skills} == {"approved", "runtime-approved"}
    tools = DifyPluginToolsLayerConfig.model_validate(layers["tools"])
    assert len(tools.tools) == 1
    assert tools.tools[0].credentials == {"api_key": "fresh-provider-secret"}
    assert tools.tools[0].max_calls_per_run == 3
    assert resolved.calls[0][:3] == (planned.scope.tenant_id, planned.scope.app_id, planned.scope.principal_id)
    assert resolved.calls[0][4].credential_id == planned.grant.credential_id
    assert resolved.model_calls[0].user_id == planned.scope.principal_id
    assert resolved.model_calls[0].invoke_from == resolved.calls[0][3]
    assert request.session_snapshot == history
    assert layers["llm"]["supported_modalities"] == ["document"]
    files = layers["agent_app_user_prompt"]["files"]
    assert isinstance(files, list)
    assert len(files) == 1
    assert isinstance(files[0], dict)
    reference = files[0].get("reference")
    assert isinstance(reference, str)
    assert resolve_file_record_id(reference) == upload_id
    text = request.model_dump_json()
    assert "Only the explicit delegated task" in text
    assert f"outputs/{attempt.permit.context_id}" in text
    assert "private-parent" not in text
    assert planned.raw.configuration_id not in text
    assert get_current_file_access_scope() is None


@pytest.mark.parametrize("changed", ["credential", "connection", "installation", "revoked"])
def test_runtime_refuses_changed_or_revoked_tool_authority_before_model_prepare(
    planned: _Case,
    resolved: _Resolved,
    changed: str,
) -> None:
    resolved.changed = changed
    reason = "temporary_request_unavailable" if changed == "revoked" else "temporary_tool_authority_changed"
    with pytest.raises(NativeChildUnavailableError, match=reason):
        prepare_temporary_run(
            planned.attempt(),
            binding_id=_id(),
            backend_binding_ref="temporary-binding",
            session_snapshot=None,
            output_directory="outputs/context",
            files=(),
            secret=_KEY,
        )
    assert resolved.calls[0][4].credential_id == planned.grant.credential_id
    assert resolved.model_calls == []
