"""Build dify-agent run requests for one Agent App conversation turn.

Mirrors the workflow ``WorkflowAgentRuntimeRequestBuilder`` but for the Agent
App surface: the user prompt combines declared app inputs with the chat message
(no workflow-node job / previous-node context). Multi-turn continuity flows
through the conversation-keyed ``session_snapshot`` plus the history layer,
and Agent Soul knowledge config is mapped into the same fixed
``dify.knowledge_base`` layer used by workflow runs.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, cast

from dify_agent.layers.config import DifyConfigSkillConfig
from dify_agent.layers.execution_context import (
    ApplicationTracingContext,
    DifyExecutionContextInvokeFrom,
    DifyExecutionContextLayerConfig,
    DifyExecutionContextUserFrom,
)
from dify_agent.layers.user_prompt import (
    DifyUserPromptDownloadConfig,
    DifyUserPromptFileConfig,
    DifyUserPromptFileType,
    DifyUserPromptImageConfig,
)
from dify_agent.protocol import CreateRunRequest
from dify_agent.protocol.knowledge_fs import KnowledgeFsError
from dify_agent.protocol.snapshot import SessionSnapshot

from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from adapters.agent_call_temporary_plan import capture_temporary_configuration
from clients.agent_backend import (
    AgentBackendAgentAppRunInput,
    AgentBackendModelConfig,
    AgentBackendRunRequestBuilder,
    redact_run_request_for_log,
)
from configs import dify_config
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom
from core.app.llm import model_access
from core.plugin.provider_identity import normalize_plugin_daemon_provider_identity
from core.tools.entities.common_entities import I18nObjectDict
from core.workflow.file_reference import build_file_reference, is_canonical_file_reference, resolve_file_record_id
from core.workflow.nodes.agent_v2.dify_tools_builder import (
    WorkflowAgentDifyToolLayersBuilder,
    WorkflowAgentDifyToolsBuilder,
    WorkflowAgentDifyToolsBuildError,
    WorkflowAgentToolLayers,
)
from core.workflow.nodes.agent_v2.runtime_request_builder import (
    append_runtime_warnings,
    build_config_aware_soul_mention_resolver,
    build_config_layer_config,
    build_knowledge_layer_config,
    build_shell_layer_config,
    load_runtime_agent_skill_configs,
)
from core.workflow.nodes.agent_v2.tool_snapshot import (
    AgentRuntimeToolDefinition,
    build_runtime_tool_definitions,
)
from extensions.tracing import application_tracing_hooks
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.message_entities import (
    ImagePromptMessageContent,
    PromptMessageContentUnionTypes,
)
from models.agent_config_entities import (
    AgentCallCandidateKind,
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulToolsConfig,
)
from models.provider_ids import ModelProviderID
from services.agent.knowledge_runtime_config import (
    KnowledgeModelFactoryProvider,
    build_knowledge_fs_layer_config,
)
from services.agent.prompt_mentions import expand_prompt_mentions
from services.agent_calls.contracts import TemporaryCallConfiguration


class AgentAppRuntimeRequestBuildError(ValueError):
    """Raised when Agent App state cannot be mapped to a valid run request."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


type _ReferenceFileTransferMethod = Literal["local_file", "tool_file", "datasource_file"]


@dataclass(frozen=True, slots=True)
class AgentAppRuntimeBuildContext:
    """Validated runtime inputs and their tracing and delegation contracts.

    With collect_message_trace=True (the default) and prepare_child_delegation=None,
    idempotency_key must be the persisted Message.id: tracing_hooks.prepare_agent_app
    uses it as the trace source with source_kind="message". Ephemeral turns using a
    fresh per-run UUID must set collect_message_trace=False (no Message source record
    exists) and allow_delegation=False (no durable Parent Call scope should be
    registered or exposed).
    """

    dify_context: DifyRunContext
    agent_id: str
    agent_config_snapshot_id: str
    agent_soul: AgentSoulConfig
    conversation_id: str
    user_query: str
    idempotency_key: str
    binding_id: str
    backend_binding_ref: str
    files: tuple[File, ...] = ()
    image_detail_config: ImagePromptMessageContent.DETAIL | None = None
    capture_available_tools: bool = False
    agent_config_version_kind: Literal["snapshot", "draft", "build_draft"] = "snapshot"
    session_snapshot: SessionSnapshot | None = None
    inputs: Mapping[str, Any] = field(default_factory=dict)
    collect_message_trace: bool = True
    allow_delegation: bool = True
    prepare_child_delegation: Callable[[TemporaryCallConfiguration | None], AgentCallLaunch | None] | None = field(
        default=None, repr=False
    )
    child_tracing: ApplicationTracingContext | None = field(default=None, repr=False)
    app_task_id: str | None = None
    difyctl_pat_encrypted: str | None = None


AgentAppRuntimeToolDefinition = AgentRuntimeToolDefinition


@dataclass(frozen=True, slots=True)
class AgentAppRuntimeRequest:
    """Backend request plus API-owned, credential-free display snapshots.

    Tool labels never enter the backend request or metadata. Empty labels cover
    native-only requests and retain compatibility with internal constructors.
    """

    request: CreateRunRequest = field(repr=False)
    metadata: dict[str, Any]
    binding_id: str
    available_tools: tuple[AgentAppRuntimeToolDefinition, ...] = ()
    tool_labels: Mapping[str, I18nObjectDict] = field(default_factory=dict)
    delegation: AgentCallLaunch | None = None
    temporary_configuration: TemporaryCallConfiguration | None = field(default=None, repr=False)

    @property
    def redacted_request(self) -> dict[str, Any]:
        """Serialize and redact the full request, including session history, on each diagnostic read."""
        return redact_run_request_for_log(self.request)


class RuntimeAgentSkillConfigsLoader(Protocol):
    """Callable protocol for loading runtime skill configs bound to an Agent."""

    def __call__(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        config_snapshot_id: str | None,
    ) -> list[DifyConfigSkillConfig]: ...


class ModelRuntimeProfileResolver(Protocol):
    """Callable protocol for resolving a model's context window and modalities."""

    def __call__(
        self,
        *,
        run_context: DifyRunContext,
        provider_name: str,
        model_name: str,
    ) -> model_access.ModelRuntimeProfile: ...


class FilePromptMessageContentBuilder(Protocol):
    """Callable protocol for converting a File into prompt message content."""

    def __call__(
        self,
        file: File,
        /,
        *,
        image_detail_config: ImagePromptMessageContent.DETAIL | None = None,
    ) -> PromptMessageContentUnionTypes: ...


class AgentAppRuntimeRequestBuilder:
    """Build dify-agent run requests from Agent App conversation state."""

    def __init__(
        self,
        *,
        request_builder: AgentBackendRunRequestBuilder | None = None,
        dify_tools_builder: WorkflowAgentDifyToolLayersBuilder | None = None,
        call_launch: AgentCallLaunchGateway | None = None,
        skill_configs_loader: RuntimeAgentSkillConfigsLoader | None = None,
        model_profile_resolver: ModelRuntimeProfileResolver | None = None,
        prompt_message_content_builder: FilePromptMessageContentBuilder | None = None,
        knowledge_model_factory: KnowledgeModelFactoryProvider | None = None,
        token_decryptor: Callable[[str, str], str] | None = None,
    ) -> None:
        """Initialize the request builder with optional dependency overrides.

        Preconditions: Optional override callables match their respective
        protocols (``RuntimeAgentSkillConfigsLoader``,
        ``ModelRuntimeProfileResolver``, ``FilePromptMessageContentBuilder``,
        ``KnowledgeModelFactoryProvider``, and ``(tenant_id, ciphertext) -> str``).
        Postconditions: Unspecified dependencies default to their standard
        production implementations.
        """
        self._request_builder = request_builder or AgentBackendRunRequestBuilder()
        self._dify_tools_builder = dify_tools_builder or WorkflowAgentDifyToolsBuilder()
        self._call_launch = call_launch
        self._skill_configs_loader = skill_configs_loader
        self._model_profile_resolver = model_profile_resolver
        self._prompt_message_content_builder = prompt_message_content_builder
        self._knowledge_model_factory = knowledge_model_factory
        self._token_decryptor = token_decryptor

    def build(self, context: AgentAppRuntimeBuildContext) -> AgentAppRuntimeRequest:
        """Build the turn's native run request and detached tool labels for the API recorder.

        Requires an Agent Soul with an available model. Tool/provider resolution
        keeps its existing validation and error paths. Local images stay visible to
        vision models. When native delegation is enabled and configured, the Parent
        also gets the file reference for explicit selection; the child still receives
        only the materials authorized for its own Call. Successful results freeze
        labels by exposed name for the API recorder; those labels never enter SDK
        configuration or request metadata. The default collect_message_trace=True
        prepares a message trace for persisted parent turns, child turns use
        child_tracing, and ephemeral finalization sets collect_message_trace=False
        and allow_delegation=False.
        """
        agent_soul = context.agent_soul
        if agent_soul.model is None:
            raise AgentAppRuntimeRequestBuildError(
                "agent_model_not_configured",
                "Agent App requires the Agent Soul model to be configured.",
            )

        metadata = self._build_metadata(context)
        try:
            tool_layers = self._build_tool_layers(
                tenant_id=context.dify_context.tenant_id,
                app_id=context.dify_context.app_id,
                user_id=context.dify_context.user_id,
                tools=agent_soul.tools,
                invoke_from=context.dify_context.invoke_from,
                knowledge_fs_spaces=tuple(agent_soul.knowledge.spaces),
            )
        except WorkflowAgentDifyToolsBuildError as error:
            raise AgentAppRuntimeRequestBuildError(error.error_code, str(error)) from error
        if tool_layers.plugin_tools is not None or tool_layers.core_tools is not None or agent_soul.tools.cli_tools:
            metadata["agent_tools"] = {
                "dify_tool_count": len(tool_layers.exposed_tool_names()),
                "dify_tool_names": tool_layers.exposed_tool_names(),
                "cli_tool_count": len(agent_soul.tools.cli_tools),
            }

        skill_configs_loader = self._skill_configs_loader or load_runtime_agent_skill_configs
        runtime_config_skills = skill_configs_loader(
            tenant_id=context.dify_context.tenant_id,
            agent_id=context.agent_id,
            config_snapshot_id=(
                context.agent_config_snapshot_id if context.agent_config_version_kind == "snapshot" else None
            ),
        )
        config_layer_config, config_warnings = build_config_layer_config(
            agent_soul,
            agent_id=context.agent_id,
            config_version_id=context.agent_config_snapshot_id,
            config_version_kind=context.agent_config_version_kind,
            runtime_config_skills=runtime_config_skills,
        )
        append_runtime_warnings(metadata, config_warnings)
        soul_prompt_resolver = build_config_aware_soul_mention_resolver(
            agent_soul,
            runtime_config_skills=runtime_config_skills,
        )
        try:
            knowledge_fs_config = build_knowledge_fs_layer_config(
                agent_soul,
                run_context=context.dify_context,
                model_factory=self._knowledge_model_factory,
            )
        except KnowledgeFsError as exc:
            raise AgentAppRuntimeRequestBuildError(exc.code, exc.message) from exc
        model_profile_resolver = self._model_profile_resolver or model_access.resolve_model_runtime_profile
        model_profile = model_profile_resolver(
            run_context=context.dify_context,
            provider_name=agent_soul.model.model_provider,
            model_name=agent_soul.model.model,
        )
        model_plugin_id, model_provider = normalize_plugin_daemon_provider_identity(
            ModelProviderID(agent_soul.model.model_provider),
            agent_soul.model.plugin_id,
        )
        user_files = self.build_user_files(
            files=context.files,
            supports_vision="vision" in model_profile.supported_modalities,
            image_detail_config=context.image_detail_config,
            prompt_message_content_builder=self._prompt_message_content_builder,
            include_image_references=(
                knowledge_fs_config is not None
                or (
                    context.allow_delegation
                    and (
                        agent_soul.allow_temporary_agents
                        or any(candidate.kind == AgentCallCandidateKind.DIFY for candidate in agent_soul.call_agents)
                    )
                )
            ),
        )

        shell_config = build_shell_layer_config(
            agent_soul,
            tenant_id=context.dify_context.tenant_id,
            difyctl_pat_encrypted=context.difyctl_pat_encrypted,
            token_decryptor=self._token_decryptor,
        )
        model_config = AgentBackendModelConfig(
            plugin_id=model_plugin_id,
            model_provider=model_provider,
            model=agent_soul.model.model,
            model_settings=agent_soul.model.model_settings.model_dump(mode="json", exclude_none=True),
            context_window_tokens=model_profile.context_window_tokens,
            supported_modalities=model_profile.supported_modalities,
        )
        knowledge = build_knowledge_layer_config(agent_soul)
        temporary_configuration = (
            capture_temporary_configuration(
                configuration_id=context.agent_config_snapshot_id,
                configuration_kind=context.agent_config_version_kind,
                soul=agent_soul,
                model=model_config,
                invoke_from=context.dify_context.invoke_from,
                agent_mode="agent_app",
                connection_context=context.dify_context.connection_context,
                tools=tool_layers.inherited_tool_grants,
                knowledge=knowledge,
                knowledge_fs=knowledge_fs_config,
                shell=shell_config,
                config=config_layer_config,
                runtime_skills=runtime_config_skills,
            )
            if context.allow_delegation
            else None
        )
        delegation = None
        if context.allow_delegation:
            if context.prepare_child_delegation is not None:
                delegation = context.prepare_child_delegation(temporary_configuration)
            elif self._call_launch is not None:
                delegation = self._call_launch.agent_app(
                    context,
                    temporary_configuration=temporary_configuration,
                    granted_upload_ids=frozenset(
                        record_id
                        for file in context.files
                        if file.transfer_method == FileTransferMethod.LOCAL_FILE
                        and (record_id := resolve_file_record_id(file.reference)) is not None
                    ),
                )
        if delegation is not None:
            soul_prompt_resolver = delegation.mention_resolver(soul_prompt_resolver)
        if context.prepare_child_delegation is not None:
            tracing = context.child_tracing
        elif context.collect_message_trace:
            tracing_hooks = application_tracing_hooks()
            tracing = tracing_hooks.prepare_agent_app(context) if tracing_hooks is not None else None
        else:
            tracing = None
        if delegation is not None:
            delegation.bind_tracing(tracing)
        request = self._request_builder.build_for_agent_app(
            AgentBackendAgentAppRunInput(
                model=model_config,
                execution_context=DifyExecutionContextLayerConfig(
                    tenant_id=context.dify_context.tenant_id,
                    user_id=context.dify_context.user_id,
                    app_id=context.dify_context.app_id,
                    conversation_id=context.conversation_id,
                    agent_id=context.agent_id,
                    agent_config_version_id=context.agent_config_snapshot_id,
                    agent_config_version_kind=context.agent_config_version_kind,
                    # Agent Files §1.3: real Dify access context + agent run mode.
                    user_from=cast(DifyExecutionContextUserFrom, context.dify_context.user_from.value),
                    invoke_from=cast(DifyExecutionContextInvokeFrom, context.dify_context.invoke_from.value),
                    agent_mode="agent_app",
                    trace_id=context.dify_context.trace_session_id,
                    tracing=tracing,
                ),
                backend_binding_ref=context.backend_binding_ref,
                # ENG-616: expand slash-menu mention tokens to canonical names so
                # no frontend-internal {{#…#}} marker ever reaches the model.
                agent_soul_prompt=expand_prompt_mentions(agent_soul.prompt.system_prompt, soul_prompt_resolver).strip()
                or None,
                agent_config_version_kind=context.agent_config_version_kind,
                user_prompt=_build_user_prompt(context.agent_soul, context.inputs, context.user_query),
                user_files=user_files,
                tools=tool_layers.plugin_tools,
                core_tools=tool_layers.core_tools,
                knowledge=knowledge,
                knowledge_fs=knowledge_fs_config,
                config_layer_config=config_layer_config,
                include_shell=dify_config.AGENT_SHELL_ENABLED,
                shell_config=shell_config,
                session_snapshot=context.session_snapshot,
                idempotency_key=context.idempotency_key,
                metadata=metadata,
            )
        )
        if delegation is not None:
            request.composition.layers.append(delegation.layer)
        return AgentAppRuntimeRequest(
            request=request,
            metadata=metadata,
            binding_id=context.binding_id,
            delegation=delegation,
            temporary_configuration=temporary_configuration,
            tool_labels={name: label.copy() for name, label in tool_layers.tool_labels.items()},
            available_tools=(
                build_runtime_tool_definitions(
                    tool_layers=tool_layers,
                    include_shell=dify_config.AGENT_SHELL_ENABLED,
                )
                if context.capture_available_tools
                else ()
            ),
        )

    @staticmethod
    def build_user_files(
        *,
        files: tuple[File, ...],
        supports_vision: bool,
        image_detail_config: ImagePromptMessageContent.DETAIL | None,
        include_image_references: bool,
        prompt_message_content_builder: FilePromptMessageContentBuilder | None = None,
    ) -> list[DifyUserPromptFileConfig]:
        """Use the resolved model capabilities for vision content and file locators.

        Trusted File inputs retain download references; supported images also
        become native vision content. No additional model schema is fetched.
        """
        user_files: list[DifyUserPromptFileConfig] = []
        for file in files:
            if supports_vision and file.type == FileType.IMAGE:
                user_files.append(
                    _build_user_image(
                        file,
                        image_detail_config=image_detail_config,
                        prompt_message_content_builder=prompt_message_content_builder,
                    )
                )
                # KnowledgeFS and native delegation both need an opaque locator.
                # Never duplicate a remote URL or an unrelated tool file here.
                if not include_image_references or file.transfer_method != FileTransferMethod.LOCAL_FILE:
                    continue
            user_files.append(_build_user_download(file))
        return user_files

    def _build_tool_layers(
        self,
        *,
        tenant_id: str,
        app_id: str,
        user_id: str | None,
        tools: AgentSoulToolsConfig,
        invoke_from: InvokeFrom,
        knowledge_fs_spaces: tuple[AgentKnowledgeSpaceConfig, ...],
    ) -> WorkflowAgentToolLayers:
        # Production Agent App runs intentionally keep existing plugin configs
        # on the direct `dify.plugin.tools` route. This builder emits plugin
        # tools directly and non-plugin Dify tools through `dify.core.tools`.
        return self._dify_tools_builder.build_layers(
            tenant_id=tenant_id,
            app_id=app_id,
            user_id=user_id,
            tools=tools,
            invoke_from=invoke_from,
            knowledge_fs_spaces=knowledge_fs_spaces,
        )

    @staticmethod
    def _build_metadata(context: AgentAppRuntimeBuildContext) -> dict[str, Any]:
        return {
            "tenant_id": context.dify_context.tenant_id,
            "app_id": context.dify_context.app_id,
            "conversation_id": context.conversation_id,
            "agent_id": context.agent_id,
            "agent_config_snapshot_id": context.agent_config_snapshot_id,
        }


def _build_user_prompt(agent_soul: AgentSoulConfig, inputs: Mapping[str, Any], query: str) -> str:
    """Prefix declared app inputs to the query in declaration order.

    Skips None and "" values; returns the query unchanged when nothing applies or it is blank.
    """
    if not query.strip():
        return query
    lines: list[str] = []
    for variable in agent_soul.app_variables:
        value = inputs.get(variable.name)
        if value is None or value == "":
            continue
        lines.append(f"- {variable.name}: {json.dumps(value, ensure_ascii=False)}")
    if not lines:
        return query
    return (
        "App inputs for this run:\n"
        + "\n".join(lines)
        + "\nThe above app inputs are run-specific. Do not treat them as Agent Soul or persistent memory.\n\n"
        + query
    )


def _build_user_image(
    file: File,
    *,
    image_detail_config: ImagePromptMessageContent.DETAIL | None,
    prompt_message_content_builder: FilePromptMessageContentBuilder | None = None,
) -> DifyUserPromptImageConfig:
    resolved_builder = prompt_message_content_builder or file_manager.to_prompt_message_content
    content = resolved_builder(file, image_detail_config=image_detail_config)
    if not isinstance(content, ImagePromptMessageContent):
        raise AgentAppRuntimeRequestBuildError(
            "agent_user_file_unsupported",
            f"Agent App cannot send file '{file.filename or 'image'}' as vision content.",
        )
    detail = content.detail.value
    return DifyUserPromptImageConfig(
        filename=content.filename or file.filename or f"image.{content.format}",
        mime_type=content.mime_type,
        format=content.format,
        url=content.url or None,
        base64_data=content.base64_data or None,
        detail=detail if detail in {"low", "high"} else None,
    )


def _build_user_download(file: File) -> DifyUserPromptDownloadConfig:
    file_type = cast(DifyUserPromptFileType, file.type.value)
    if file.transfer_method == FileTransferMethod.REMOTE_URL:
        if file.remote_url is None:
            raise AgentAppRuntimeRequestBuildError("agent_user_file_invalid", "Remote user file is missing its URL.")
        return DifyUserPromptDownloadConfig(
            type=file_type, filename=file.filename or None, transfer_method="remote_url", url=file.remote_url
        )
    if file.reference is None:
        raise AgentAppRuntimeRequestBuildError("agent_user_file_invalid", "User file is missing its reference.")
    reference = file.reference
    if not reference.startswith("dify-file-ref:"):
        reference = build_file_reference(record_id=reference)
    elif not is_canonical_file_reference(reference):
        raise AgentAppRuntimeRequestBuildError("agent_user_file_invalid", "User file reference is invalid.")
    transfer_method: _ReferenceFileTransferMethod
    match file.transfer_method:
        case FileTransferMethod.LOCAL_FILE:
            transfer_method = "local_file"
        case FileTransferMethod.TOOL_FILE:
            transfer_method = "tool_file"
        case FileTransferMethod.DATASOURCE_FILE:
            transfer_method = "datasource_file"
        case _:
            raise AgentAppRuntimeRequestBuildError(
                "agent_user_file_invalid",
                f"User file transfer method '{file.transfer_method.value}' is unsupported.",
            )
    return DifyUserPromptDownloadConfig(
        type=file_type, filename=file.filename or None, transfer_method=transfer_method, reference=reference
    )


__all__ = [
    "AgentAppRuntimeBuildContext",
    "AgentAppRuntimeRequest",
    "AgentAppRuntimeRequestBuildError",
    "AgentAppRuntimeRequestBuilder",
    "AgentAppRuntimeToolDefinition",
]
