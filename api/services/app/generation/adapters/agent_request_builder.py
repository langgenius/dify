"""Build dify-agent run requests for one Agent App conversation turn.

Mirrors the workflow ``WorkflowAgentRuntimeRequestBuilder`` but for the Agent
App surface: the user prompt is the chat message (no workflow-node job / no
previous-node context), multi-turn continuity flows through the
conversation-keyed ``session_snapshot`` plus the history layer, and Agent Soul
knowledge config is mapped into the same fixed ``dify.knowledge_base`` layer
used by workflow runs.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from dify_agent.layers.execution_context import (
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

from clients.agent_backend import (
    AgentBackendAgentAppRunInput,
    AgentBackendModelConfig,
    AgentBackendRunRequestBuilder,
    redact_for_agent_backend_log,
)
from configs import dify_config
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.llm import model_access
from core.plugin.provider_identity import normalize_plugin_daemon_provider_identity
from core.tools.entities.common_entities import I18nObjectDict
from core.workflow.file_reference import build_file_reference, is_canonical_file_reference
from core.workflow.nodes.agent_v2.tool_snapshot import AgentRuntimeToolDefinition, build_runtime_tool_definitions
from extensions.tracing import application_tracing_hooks
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent
from models.agent_config_entities import AgentKnowledgeSpaceConfig, AgentSoulConfig, AgentSoulToolsConfig
from models.provider_ids import ModelProviderID
from services.agent.agent_config_contracts import AgentConfigVersionKind
from services.agent.knowledge_runtime_config import build_knowledge_fs_layer_config
from services.agent.prompt_mentions import expand_prompt_mentions
from services.workflow.execution.adapters.agent_v2.dify_tools_builder import (
    WorkflowAgentDifyToolLayersBuilder,
    WorkflowAgentDifyToolsBuildError,
    WorkflowAgentToolLayers,
)
from services.workflow.execution.adapters.agent_v2.runtime_request_builder import (
    append_runtime_warnings,
    build_config_aware_soul_mention_resolver,
    build_config_layer_config,
    build_knowledge_layer_config,
    build_shell_layer_config,
    load_runtime_agent_skill_configs,
)


class AgentAppRuntimeRequestBuildError(ValueError):
    """Raised when Agent App state cannot be mapped to a valid run request."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


type _ReferenceFileTransferMethod = Literal["local_file", "tool_file", "datasource_file"]


@dataclass(frozen=True, slots=True)
class AgentAppRuntimeBuildContext:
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
    agent_config_version_kind: AgentConfigVersionKind = AgentConfigVersionKind.SNAPSHOT
    session_snapshot: SessionSnapshot | None = None
    inputs: Mapping[str, Any] = field(default_factory=dict)


AgentAppRuntimeToolDefinition = AgentRuntimeToolDefinition


AgentAppRuntimeToolDefinition = AgentRuntimeToolDefinition


@dataclass(frozen=True, slots=True)
class AgentAppRuntimeRequest:
    """Backend request plus API-owned, credential-free display snapshots.

    Tool labels never enter the backend request or metadata. Empty labels cover
    native-only requests and retain compatibility with internal constructors.
    """

    request: CreateRunRequest
    redacted_request: dict[str, Any]
    metadata: dict[str, Any]
    binding_id: str
    available_tools: tuple[AgentAppRuntimeToolDefinition, ...] = ()
    tool_labels: Mapping[str, I18nObjectDict] = field(default_factory=dict)


class AgentAppRuntimeRequestBuilder:
    """Build dify-agent run requests from Agent App conversation state."""

    def __init__(
        self,
        *,
        request_builder: AgentBackendRunRequestBuilder | None = None,
        dify_tools_builder: WorkflowAgentDifyToolLayersBuilder,
    ) -> None:
        self._request_builder = request_builder or AgentBackendRunRequestBuilder()
        self._dify_tools_builder = dify_tools_builder

    def build(self, context: AgentAppRuntimeBuildContext) -> AgentAppRuntimeRequest:
        """Prepare one admitted turn's native input and detached display labels.

        Tool/provider resolution keeps its existing validation and error paths.
        Successful results freeze labels by exposed name for the API recorder;
        those labels never enter SDK configuration or request metadata.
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

        runtime_config_skills = load_runtime_agent_skill_configs(
            tenant_id=context.dify_context.tenant_id,
            agent_id=context.agent_id,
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
            knowledge_fs_config = build_knowledge_fs_layer_config(agent_soul, run_context=context.dify_context)
        except KnowledgeFsError as exc:
            raise AgentAppRuntimeRequestBuildError(exc.code, exc.message) from exc
        model_profile = model_access.resolve_model_runtime_profile(
            run_context=context.dify_context,
            provider_name=agent_soul.model.model_provider,
            model_name=agent_soul.model.model,
        )
        model_plugin_id, model_provider = normalize_plugin_daemon_provider_identity(
            ModelProviderID(agent_soul.model.model_provider),
            agent_soul.model.plugin_id,
        )
        user_files = self._build_user_files(
            files=context.files,
            supports_vision="vision" in model_profile.supported_modalities,
            image_detail_config=context.image_detail_config,
            include_image_references=knowledge_fs_config is not None,
        )

        tracing_hooks = application_tracing_hooks()
        shell_config = build_shell_layer_config(agent_soul)
        request = self._request_builder.build_for_agent_app(
            AgentBackendAgentAppRunInput(
                model=AgentBackendModelConfig(
                    plugin_id=model_plugin_id,
                    model_provider=model_provider,
                    model=agent_soul.model.model,
                    model_settings=agent_soul.model.model_settings.model_dump(mode="json", exclude_none=True),
                    context_window_tokens=model_profile.context_window_tokens,
                    supported_modalities=model_profile.supported_modalities,
                ),
                execution_context=DifyExecutionContextLayerConfig(
                    tenant_id=context.dify_context.tenant_id,
                    user_id=context.dify_context.user_id,
                    app_id=context.dify_context.app_id,
                    conversation_id=context.conversation_id,
                    agent_id=context.agent_id,
                    agent_config_version_id=context.agent_config_snapshot_id,
                    agent_config_version_kind=context.agent_config_version_kind.value,
                    # Agent Files §1.3: real Dify access context + agent run mode.
                    user_from=_execution_context_user_from(context.dify_context.user_from),
                    invoke_from=_execution_context_invoke_from(context.dify_context.invoke_from),
                    agent_mode="agent_app",
                    trace_id=context.dify_context.trace_session_id,
                    tracing=tracing_hooks.prepare_agent_app(context) if tracing_hooks is not None else None,
                ),
                backend_binding_ref=context.backend_binding_ref,
                # ENG-616: expand slash-menu mention tokens to canonical names so
                # no frontend-internal {{#…#}} marker ever reaches the model.
                agent_soul_prompt=expand_prompt_mentions(agent_soul.prompt.system_prompt, soul_prompt_resolver).strip()
                or None,
                agent_config_version_kind=context.agent_config_version_kind.value,
                user_prompt=_build_user_prompt(context.agent_soul, context.inputs, context.user_query),
                user_files=user_files,
                tools=tool_layers.plugin_tools,
                core_tools=tool_layers.core_tools,
                knowledge=build_knowledge_layer_config(agent_soul),
                knowledge_fs=knowledge_fs_config,
                config_layer_config=config_layer_config,
                include_shell=dify_config.AGENT_SHELL_ENABLED,
                shell_config=shell_config,
                session_snapshot=context.session_snapshot,
                idempotency_key=context.idempotency_key,
                metadata=metadata,
            )
        )
        redacted_payload = redact_for_agent_backend_log(request)
        if not isinstance(redacted_payload, dict):
            raise TypeError(f"Expected dict from redact_for_agent_backend_log, got {type(redacted_payload).__name__}")
        redacted = redacted_payload
        return AgentAppRuntimeRequest(
            request=request,
            redacted_request=redacted,
            metadata=metadata,
            binding_id=context.binding_id,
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
    def _build_user_files(
        *,
        files: tuple[File, ...],
        supports_vision: bool,
        image_detail_config: ImagePromptMessageContent.DETAIL | None,
        include_image_references: bool,
    ) -> list[DifyUserPromptFileConfig]:
        """Use the resolved model capabilities for vision content and file locators.

        Trusted File inputs retain download references; supported images also
        become native vision content. No additional model schema is fetched.
        """
        user_files: list[DifyUserPromptFileConfig] = []
        for file in files:
            if supports_vision and file.type == FileType.IMAGE:
                user_files.append(_build_user_image(file, image_detail_config=image_detail_config))
                # KnowledgeFS image search needs the upload reference even when
                # the model also receives the image as native vision content.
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
) -> DifyUserPromptImageConfig:
    content = file_manager.to_prompt_message_content(file, image_detail_config=image_detail_config)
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


def _execution_context_user_from(user_from: UserFrom) -> DifyExecutionContextUserFrom:
    match user_from:
        case UserFrom.ACCOUNT:
            return "account"
        case UserFrom.END_USER:
            return "end-user"


def _execution_context_invoke_from(invoke_from: InvokeFrom) -> DifyExecutionContextInvokeFrom:
    match invoke_from:
        case InvokeFrom.SERVICE_API:
            return "service-api"
        case InvokeFrom.OPENAPI:
            return "openapi"
        case InvokeFrom.WEB_APP:
            return "web-app"
        case InvokeFrom.EXPLORE:
            return "explore"
        case InvokeFrom.DEBUGGER:
            return "debugger"
        case InvokeFrom.PUBLISHED_PIPELINE:
            return "published"
        case InvokeFrom.VALIDATION:
            return "validation"
        case InvokeFrom.TRIGGER:
            return "trigger"


def _user_prompt_file_type(file_type: FileType) -> DifyUserPromptFileType:
    match file_type:
        case FileType.IMAGE:
            return "image"
        case FileType.DOCUMENT:
            return "document"
        case FileType.AUDIO:
            return "audio"
        case FileType.VIDEO:
            return "video"
        case FileType.CUSTOM:
            return "custom"


def _build_user_download(file: File) -> DifyUserPromptDownloadConfig:
    file_type = _user_prompt_file_type(file.type)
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
