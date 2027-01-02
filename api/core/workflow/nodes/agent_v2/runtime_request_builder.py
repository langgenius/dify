from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypedDict, assert_never, cast

from dify_agent.agent_stub.protocol import AgentStubFileMapping
from dify_agent.layers.config import (
    DifyConfigFileConfig,
    DifyConfigLayerConfig,
    DifyConfigSkillConfig,
    DifyConfigVersionConfig,
)
from dify_agent.layers.execution_context import (
    DifyExecutionContextInvokeFrom,
    DifyExecutionContextLayerConfig,
    DifyExecutionContextUserFrom,
)
from dify_agent.layers.knowledge import (
    DifyKnowledgeBaseLayerConfig,
    DifyKnowledgeDatasetConfig,
    DifyKnowledgeMetadataConditions,
    DifyKnowledgeMetadataFilteringConfig,
    DifyKnowledgeModelConfig,
    DifyKnowledgeQueryConfig,
    DifyKnowledgeRerankingModelConfig,
    DifyKnowledgeRetrievalConfig,
    DifyKnowledgeSetConfig,
)
from dify_agent.layers.shell import (
    DifyShellCliToolConfig,
    DifyShellEnvVarConfig,
    DifyShellLayerConfig,
    DifyShellSecretRefConfig,
)
from dify_agent.layers.user_prompt import DifyUserPromptImageConfig
from dify_agent.protocol import CreateRunRequest
from dify_agent.protocol.knowledge_fs import KnowledgeFsError
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import OperationalError

from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from adapters.agent_call_temporary_plan import ResolvedRuntimeSkill, capture_temporary_configuration
from clients.agent_backend import (
    WORKFLOW_USER_PROMPT_LAYER_ID,
    AgentBackendModelConfig,
    AgentBackendOutputConfig,
    AgentBackendRunRequestBuilder,
    AgentBackendWorkflowNodeRunInput,
    redact_run_request_for_log,
)
from configs import dify_config
from constants.workflow_agent import WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom
from core.app.file_access.scope import get_current_file_access_scope
from core.app.llm import model_access
from core.helper.encrypter import decrypt_token
from core.plugin.provider_identity import normalize_plugin_daemon_provider_identity
from core.tools.entities.common_entities import I18nObjectDict
from core.tools.entities.tool_entities import EmojiIconDict
from core.workflow.system_variables import (
    SystemVariableKey,
    get_system_text,
    get_system_value,
    system_variable_selector,
)
from extensions.tracing import application_tracing_hooks
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent
from graphon.variables.segments import SecretSegment, Segment
from graphon.variables.template_resolution import convert_template
from libs.workflow_template_values import resolve_template_value
from models.agent import Agent, AgentConfigSnapshot, WorkflowAgentNodeBinding
from models.agent_config_entities import (
    AgentKnowledgeMetadataFilteringConfig,
    AgentKnowledgeModelConfig,
    AgentKnowledgeRetrievalConfig,
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulToolsConfig,
    DeclaredArrayItem,
    DeclaredOutputChildConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
    WorkflowOutputRoutes,
    WorkflowPreviousNodeOutputRef,
)
from models.provider_ids import ModelProviderID
from services.agent.knowledge_runtime_config import build_knowledge_fs_layer_config
from services.agent.prompt_mentions import (
    MentionKind,
    build_node_job_mention_resolver,
    build_soul_mention_resolver,
    expand_prompt_mentions,
    extract_workflow_context_variable_selectors,
    extract_workflow_node_output_selectors,
    normalize_previous_node_output_selector,
    parse_prompt_mentions,
    workflow_previous_node_output_refs_from_selectors,
)

from .dify_tools_builder import (
    WorkflowAgentDifyToolLayersBuilder,
    WorkflowAgentDifyToolsBuilder,
    WorkflowAgentDifyToolsBuildError,
    WorkflowAgentToolLayers,
)
from .output_failure_orchestrator import FailedOutput, retry_idempotency_key
from .runtime_feature_manifest import build_runtime_feature_manifest
from .tool_snapshot import AgentRuntimeToolDefinition, build_runtime_tool_definitions

_DENIED_PERMISSION_STATUSES = frozenset({"unauthorized", "denied", "forbidden", "invalid", "unavailable"})
_DANGEROUS_FLAG_KEYS = ("dangerous", "dangerous_command", "requires_confirmation")
_DANGEROUS_ACK_KEYS = (
    "dangerous_acknowledged",
    "dangerous_accepted",
    "risk_accepted",
    "approved",
)
type AgentStubFileTransferMethod = Literal["local_file", "tool_file", "datasource_file", "remote_url"]
_AGENT_STUB_FILE_TRANSFER_METHODS: Mapping[FileTransferMethod, AgentStubFileTransferMethod] = {
    FileTransferMethod.LOCAL_FILE: "local_file",
    FileTransferMethod.TOOL_FILE: "tool_file",
    FileTransferMethod.DATASOURCE_FILE: "datasource_file",
    FileTransferMethod.REMOTE_URL: "remote_url",
}
_CANONICAL_DIFY_FILE_REFERENCE_PATTERN = r"^dify-file-ref:eyJyZWNvcmRfaWQiOi[A-Za-z0-9_-]+={0,2}$"
_TRUNCATION_SUFFIX = "...[truncated]"
_WORKFLOW_AGENT_NON_TEXT_CONTEXT_CHARACTER_LIMIT = 2_000


class WorkflowAgentRuntimeRequestBuildError(ValueError):
    """Raised when workflow state cannot be mapped to a valid Agent backend run request."""

    def __init__(self, error_code: str, message: str) -> None:
        self.error_code = error_code
        super().__init__(message)


class VariablePoolReader(Protocol):
    def get(self, selector: Sequence[str], /) -> Segment | None: ...

    def get_by_prefix(self, prefix: str, /) -> Mapping[str, object]: ...


class WorkflowAgentTextTruncation(TypedDict):
    """Describe the retained prefix of one referenced text value without storing its contents."""

    selector: tuple[str, ...]
    original_characters: int
    limit: int
    sent_characters: int


@dataclass(frozen=True, slots=True)
class WorkflowAgentRuntimeBuildContext:
    dify_context: DifyRunContext
    workflow_id: str
    workflow_run_id: str | None
    node_id: str
    node_execution_id: str
    variable_pool: VariablePoolReader
    binding: WorkflowAgentNodeBinding
    agent: Agent
    snapshot: AgentConfigSnapshot
    binding_id: str
    backend_binding_ref: str
    # Stage 4 §7 / D-4: 0 for the first run, then incremented per retry. Drives the
    # idempotency key so the backend treats each retry as a fresh request.
    attempt: int = 0
    session_snapshot: SessionSnapshot | None = None
    # Only output-validation retries inherit reservations and safe failure details.
    initial_tool_call_limits: Mapping[str, ToolCallLimitSnapshot] | None = None
    retry_failures: tuple[FailedOutput, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkflowAgentRuntimeRequest:
    request: CreateRunRequest = field(repr=False)
    agent_soul: AgentSoulConfig
    node_job: WorkflowNodeJobConfig
    metadata: dict[str, Any]
    available_tools: tuple[AgentRuntimeToolDefinition, ...] = ()
    # Display labels and icons belong to the prepared API run, never the native request.
    tool_labels: Mapping[str, I18nObjectDict] = field(default_factory=dict)
    delegation: AgentCallLaunch | None = None
    tool_icons: Mapping[str, str | EmojiIconDict] = field(default_factory=dict)
    # Only the workflow execution record uses these diagnostics.
    input_text_truncations: tuple[WorkflowAgentTextTruncation, ...] = ()
    _secret_prompt_redactions: tuple[tuple[str, str], ...] = field(default=(), repr=False)

    @property
    def redacted_request(self) -> dict[str, Any]:
        """Serialize and redact the full request on every read. Only the first attempt needs this copy."""
        redacted = redact_run_request_for_log(self.request)
        if not self._secret_prompt_redactions:
            return redacted
        return _apply_secret_prompt_redactions(redacted, self._secret_prompt_redactions)


class WorkflowAgentRuntimeRequestBuilder:
    """Build public Dify Agent run requests from workflow Agent v2 runtime state."""

    _WORKFLOW_USER_PROMPT_FALLBACK = "Use the current workflow context."
    _WORKFLOW_JOB_PROMPT_FALLBACK = "Use the workflow user prompt for this run."

    def __init__(
        self,
        *,
        request_builder: AgentBackendRunRequestBuilder | None = None,
        dify_tools_builder: WorkflowAgentDifyToolLayersBuilder | None = None,
        call_launch: AgentCallLaunchGateway | None = None,
    ) -> None:
        self._request_builder = request_builder or AgentBackendRunRequestBuilder()
        self._dify_tools_builder = dify_tools_builder or WorkflowAgentDifyToolsBuilder()
        self._call_launch = call_launch

    def build(self, context: WorkflowAgentRuntimeBuildContext) -> WorkflowAgentRuntimeRequest:
        """Prepare a validated node invocation and its detached display labels.

        Existing binding, model and tool validation errors still abort prepare.
        Returned labels describe the resolved exposed names without changing
        native configuration, request metadata or tool/call identity.
        """
        agent_soul = AgentSoulConfig.model_validate(context.snapshot.config_snapshot_dict)
        node_job = WorkflowNodeJobConfig.model_validate(context.binding.node_job_config_dict)
        node_job.output_routes.validate_for_execution()
        if agent_soul.model is None:
            raise WorkflowAgentRuntimeRequestBuildError(
                "agent_model_not_configured",
                "Workflow Agent node requires Agent Soul model config.",
            )

        metadata = self._build_metadata(context, agent_soul, node_job)
        effective_node_job = node_job.model_copy(
            update={"previous_node_output_refs": self._effective_previous_node_output_refs(node_job)}
        )
        context_variable_selectors = extract_workflow_context_variable_selectors(effective_node_job.workflow_prompt)
        workflow_task_prompt = self._build_workflow_task_prompt(context, effective_node_job)
        workflow_context_prompt, input_text_truncations, secret_prompt_redactions = self._build_workflow_context_prompt(
            context, effective_node_job, context_variable_selectors
        )
        workflow_job_prompt = workflow_task_prompt or self._WORKFLOW_JOB_PROMPT_FALLBACK
        user_prompt = workflow_context_prompt or self._WORKFLOW_USER_PROMPT_FALLBACK
        if context.attempt > 0 and context.retry_failures:
            user_prompt = self._append_output_validation_feedback(user_prompt, context.retry_failures)
        # The successful native attempt captured its current user content in
        # history, including image parts. Do not introduce those parts again.
        inherited_history = (
            context.attempt > 0
            and context.session_snapshot is not None
            and bool(context.session_snapshot.layers.get("history", {}).get("messages"))
        )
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
            raise WorkflowAgentRuntimeRequestBuildError(error.error_code, str(error)) from error
        if tool_layers.plugin_tools is not None or tool_layers.core_tools is not None or agent_soul.tools.cli_tools:
            metadata["agent_tools"] = {
                "dify_tool_count": len(tool_layers.exposed_tool_names()),
                "dify_tool_names": tool_layers.exposed_tool_names(),
                "cli_tool_count": len(agent_soul.tools.cli_tools),
            }

        runtime_config_skills = load_runtime_agent_skill_configs(
            tenant_id=context.dify_context.tenant_id,
            agent_id=context.agent.id,
            config_snapshot_id=context.snapshot.id,
        )
        config_layer_config, config_warnings = build_config_layer_config(
            agent_soul,
            agent_id=context.agent.id,
            config_version_id=context.snapshot.id,
            config_version_kind="snapshot",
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
            raise WorkflowAgentRuntimeRequestBuildError(exc.code, exc.message) from exc
        model_profile = model_access.resolve_model_runtime_profile(
            run_context=context.dify_context,
            provider_name=agent_soul.model.model_provider,
            model_name=agent_soul.model.model,
        )
        model_plugin_id, model_provider = normalize_plugin_daemon_provider_identity(
            ModelProviderID(agent_soul.model.model_provider),
            agent_soul.model.plugin_id,
        )
        shell_config = build_shell_layer_config(
            agent_soul,
            tenant_id=context.dify_context.tenant_id,
            difyctl_pat_encrypted=context.agent.difyctl_pat_encrypted,
        )

        file_scope = get_current_file_access_scope()
        upload_grants = (
            file_scope.granted_upload_file_ids
            if file_scope is not None
            and file_scope.tenant_id == context.dify_context.tenant_id
            and file_scope.user_id == context.dify_context.user_id
            and file_scope.user_from == context.dify_context.user_from
            else frozenset()
        )
        model_config = AgentBackendModelConfig(
            plugin_id=model_plugin_id,
            model_provider=model_provider,
            model=agent_soul.model.model,
            model_settings=agent_soul.model.model_settings.model_dump(mode="json", exclude_none=True),
            context_window_tokens=model_profile.context_window_tokens,
            supported_modalities=model_profile.supported_modalities,
        )
        knowledge = build_knowledge_layer_config(agent_soul, variable_pool=context.variable_pool)
        agent_mode = self._agent_backend_agent_mode(context.dify_context.invoke_from)
        temporary_configuration = capture_temporary_configuration(
            configuration_id=context.snapshot.id,
            configuration_kind="snapshot",
            soul=agent_soul,
            model=model_config,
            invoke_from=context.dify_context.invoke_from,
            agent_mode=agent_mode,
            connection_context=context.dify_context.connection_context,
            workflow_id=context.workflow_id,
            node_id=context.node_id,
            tools=tool_layers.inherited_tool_grants,
            knowledge=knowledge,
            knowledge_fs=knowledge_fs_config,
            shell=shell_config,
            config=config_layer_config,
            runtime_skills=runtime_config_skills,
        )
        delegation = (
            self._call_launch.workflow(
                context,
                soul=agent_soul,
                granted_upload_ids=upload_grants,
                temporary_configuration=temporary_configuration,
            )
            if self._call_launch is not None
            else None
        )
        if delegation is not None:
            soul_prompt_resolver = delegation.mention_resolver(soul_prompt_resolver)
        soul_prompt = expand_prompt_mentions(agent_soul.prompt.system_prompt, soul_prompt_resolver).strip()
        tracing_hooks = application_tracing_hooks()
        tracing = (
            tracing_hooks.prepare_workflow_agent(
                context, get_system_text(context.variable_pool, SystemVariableKey.CONVERSATION_ID)
            )
            if tracing_hooks is not None
            else None
        )
        if delegation is not None:
            delegation.bind_tracing(tracing)
        request = self._request_builder.build_for_workflow_node(
            AgentBackendWorkflowNodeRunInput(
                model=model_config,
                # The execution-context layer is now the only public protocol
                # carrier for Dify tenant/user/run identifiers. ``user_id`` and
                # ``user_from`` must be forwarded here because downstream plugin-
                # API model gateway, daemon tool clients, and knowledge-base
                # layers read caller identity from this layer rather than from
                # any parallel top-level request field.
                execution_context=DifyExecutionContextLayerConfig(
                    tenant_id=context.dify_context.tenant_id,
                    user_id=context.dify_context.user_id,
                    user_from=cast(DifyExecutionContextUserFrom, context.dify_context.user_from.value),
                    app_id=context.dify_context.app_id,
                    workflow_id=context.workflow_id,
                    workflow_run_id=context.workflow_run_id,
                    node_id=context.node_id,
                    node_execution_id=context.node_execution_id,
                    conversation_id=get_system_text(context.variable_pool, SystemVariableKey.CONVERSATION_ID),
                    agent_id=context.agent.id,
                    agent_config_version_id=context.snapshot.id,
                    agent_config_version_kind="snapshot",
                    agent_mode=agent_mode,
                    invoke_from=cast(DifyExecutionContextInvokeFrom, context.dify_context.invoke_from.value),
                    trace_id=context.dify_context.trace_session_id,
                    tracing=tracing,
                ),
                backend_binding_ref=context.backend_binding_ref,
                agent_soul_prompt=soul_prompt or None,
                workflow_node_job_prompt=workflow_job_prompt,
                user_prompt=user_prompt,
                user_images=[]
                if inherited_history
                else self._build_user_images(
                    context,
                    effective_node_job.previous_node_output_refs,
                    context_variable_selectors,
                    supports_vision="vision" in model_profile.supported_modalities,
                ),
                output=self._build_output_config(
                    node_job.declared_outputs, node_job.output_routes, context.variable_pool
                ),
                tools=tool_layers.plugin_tools,
                core_tools=tool_layers.core_tools,
                knowledge=knowledge,
                knowledge_fs=knowledge_fs_config,
                config_layer_config=config_layer_config,
                include_shell=dify_config.AGENT_SHELL_ENABLED,
                shell_config=shell_config,
                session_snapshot=context.session_snapshot,
                initial_tool_call_limits=dict(context.initial_tool_call_limits or {}),
                idempotency_key=self._idempotency_key(context),
                metadata=metadata,
            )
        )
        if delegation is not None:
            request.composition.layers.append(delegation.layer)
        return WorkflowAgentRuntimeRequest(
            request=request,
            agent_soul=agent_soul,
            node_job=node_job,
            metadata=metadata,
            delegation=delegation,
            available_tools=(
                build_runtime_tool_definitions(
                    tool_layers=tool_layers,
                    include_shell=dify_config.AGENT_SHELL_ENABLED,
                )
                if context.dify_context.capture_agent_evaluation_trace
                else ()
            ),
            tool_labels={name: label.copy() for name, label in tool_layers.tool_labels.items()},
            tool_icons={
                name: icon if isinstance(icon, str) else icon.copy() for name, icon in tool_layers.tool_icons.items()
            },
            input_text_truncations=input_text_truncations,
            _secret_prompt_redactions=secret_prompt_redactions,
        )

    @staticmethod
    def _append_output_validation_feedback(user_prompt: str, failures: Sequence[FailedOutput]) -> str:
        """Append safe checker diagnostics only, never the rejected output payload."""
        diagnostics = [
            {"field": failure.declared.name, "expected_type": failure.declared.type.value, "reason": failure.reason}
            for failure in failures
        ]
        return (
            f"{user_prompt}\n\n"
            "The previous attempt's structured output failed workflow output validation:\n"
            f"{json.dumps(diagnostics, ensure_ascii=False)}\n"
            "Use the existing conversation context and tool results to correct the failed fields and submit "
            "the complete valid structured output again. "
            "Call tools only when necessary and within their remaining limits."
        )

    @staticmethod
    def _build_user_images(
        context: WorkflowAgentRuntimeBuildContext,
        previous_node_output_refs: Sequence[WorkflowPreviousNodeOutputRef],
        context_variable_selectors: Sequence[tuple[str, ...]],
        *,
        supports_vision: bool,
    ) -> list[DifyUserPromptImageConfig]:
        """Convert uploaded and explicitly referenced images for vision models.

        Preconditions: ``context.variable_pool`` holds trusted workflow values,
        ``previous_node_output_refs`` are validated upstream node refs,
        ``context_variable_selectors`` are deduplicated workflow context
        variable selectors referenced in the task prompt, and
        ``supports_vision`` reflects the already resolved model capability.
        Postconditions: Text references remain unchanged, and each
        ``(transfer_method, reference)`` pair is sent at most once across
        ``sys.files``, previous node outputs, and referenced context variables.
        Missing/invalid previous-node refs and unsupported image transports fail
        the run; absent optional context variables are skipped. Non-vision
        models return no image content and perform no file conversion.
        """
        values: list[Any] = [get_system_value(context.variable_pool, SystemVariableKey.FILES)]
        values.extend(
            WorkflowAgentRuntimeRequestBuilder._resolve_previous_node_output(context.variable_pool, ref)[1]
            for ref in previous_node_output_refs
        )
        values.extend(
            segment.value
            for selector in context_variable_selectors
            if (segment := context.variable_pool.get(selector)) is not None
        )
        images_by_reference: dict[tuple[FileTransferMethod, str | None], File] = {}
        for value in values:
            files = value if isinstance(value, (list, tuple)) else [value]
            for file in files:
                if isinstance(file, File) and file.type == FileType.IMAGE:
                    reference = (
                        file.remote_url if file.transfer_method == FileTransferMethod.REMOTE_URL else file.reference
                    )
                    images_by_reference.setdefault((file.transfer_method, reference), file)
        images = list(images_by_reference.values())
        if not images or not supports_vision:
            return []
        result: list[DifyUserPromptImageConfig] = []
        for file in images:
            content = file_manager.to_prompt_message_content(file, image_detail_config=None)
            if not isinstance(content, ImagePromptMessageContent):
                raise WorkflowAgentRuntimeRequestBuildError(
                    "agent_user_file_unsupported",
                    f"Workflow Agent cannot send file '{file.filename or 'image'}' as vision content.",
                )
            detail = content.detail.value
            result.append(
                DifyUserPromptImageConfig(
                    filename=content.filename or file.filename or f"image.{content.format}",
                    mime_type=content.mime_type,
                    format=content.format,
                    url=content.url or None,
                    base64_data=content.base64_data or None,
                    detail=detail if detail in {"low", "high"} else None,
                )
            )
        return result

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
        # Production workflow runs intentionally keep existing plugin configs on
        # the direct `dify.plugin.tools` route. This builder emits plugin tools
        # directly and non-plugin Dify tools through `dify.core.tools`.
        return self._dify_tools_builder.build_layers(
            tenant_id=tenant_id,
            app_id=app_id,
            user_id=user_id,
            tools=tools,
            invoke_from=invoke_from,
            knowledge_fs_spaces=knowledge_fs_spaces,
        )

    @staticmethod
    def _agent_backend_agent_mode(invoke_from: InvokeFrom) -> Literal["workflow_run", "single_step"]:
        if invoke_from in {InvokeFrom.DEBUGGER, InvokeFrom.VALIDATION}:
            return "single_step"
        return "workflow_run"

    @staticmethod
    def _idempotency_key(context: WorkflowAgentRuntimeBuildContext) -> str:
        # Stage 4 §7 / D-4: retries get distinct keys (``...:retry-{attempt}``) so
        # the Agent backend's protocol-level dedup can't replay a previous run.
        return retry_idempotency_key(
            workflow_run_id=context.workflow_run_id,
            node_execution_id=context.node_execution_id,
            attempt=context.attempt,
        )

    @staticmethod
    def _build_metadata(
        context: WorkflowAgentRuntimeBuildContext,
        agent_soul: AgentSoulConfig,
        node_job: WorkflowNodeJobConfig,
    ) -> dict[str, Any]:
        return {
            "tenant_id": context.dify_context.tenant_id,
            "app_id": context.dify_context.app_id,
            "workflow_id": context.workflow_id,
            "workflow_run_id": context.workflow_run_id,
            "node_id": context.node_id,
            "node_execution_id": context.node_execution_id,
            "agent_id": context.agent.id,
            "agent_config_snapshot_id": context.snapshot.id,
            "binding_id": context.binding.id,
            "workflow_node_job_mode": node_job.mode.value,
            "runtime_support": build_runtime_feature_manifest(agent_soul),
        }

    def _build_workflow_context_prompt(
        self,
        context: WorkflowAgentRuntimeBuildContext,
        node_job: WorkflowNodeJobConfig,
        context_variable_selectors: Sequence[tuple[str, ...]],
    ) -> tuple[str, tuple[WorkflowAgentTextTruncation, ...], tuple[tuple[str, str], ...]]:
        """Render workflow context, text truncation diagnostics, and secret log redactions.

        Preconditions: ``node_job.previous_node_output_refs`` contains effective
        upstream node references and ``context_variable_selectors`` contains
        deduplicated referenced context variable selectors from the task prompt.
        Postconditions: Previous-node references must resolve before the request
        can be sent; absent optional context variables are omitted. Selectors
        already rendered under ``- User query:`` or
        ``- Uploaded workflow files:`` are not duplicated under
        ``- Workflow variables:``. Diagnostics contain only selectors and
        character counts, and ``SecretSegment`` entries return log-only line
        redaction pairs without mutating the pool or runtime prompt.
        """
        lines: list[str] = []
        query = get_system_text(context.variable_pool, SystemVariableKey.QUERY)
        uploaded_files = self._summarize_uploaded_workflow_files(context.variable_pool)
        resolved_outputs, output_text_truncations = self._resolve_previous_node_outputs(
            context.variable_pool,
            node_job.previous_node_output_refs,
        )
        skipped_selectors: set[tuple[str, ...]] = set()
        if query:
            skipped_selectors.add(system_variable_selector(SystemVariableKey.QUERY))
        if uploaded_files is not None:
            skipped_selectors.add(system_variable_selector(SystemVariableKey.FILES))
        resolved_variables, variable_text_truncations, secret_prompt_redactions = (
            self._resolve_workflow_context_variables(
                context.variable_pool,
                context_variable_selectors,
                skipped_selectors=frozenset(skipped_selectors),
            )
        )
        input_text_truncations = (*output_text_truncations, *variable_text_truncations)
        if not query and uploaded_files is None and not resolved_outputs and not resolved_variables:
            return "", (), ()

        lines.append("Workflow context loaded for this run:")
        if query:
            lines.append(f"- User query: {query}")

        if uploaded_files is not None:
            lines.extend(("- Uploaded workflow files:", f"  - sys.files: {uploaded_files}"))

        if resolved_outputs:
            lines.append("- Previous node outputs:")
            for label, value in resolved_outputs:
                lines.append(f"  - {label}: {value}")

        if resolved_variables:
            lines.append("- Workflow variables:")
            for label, value in resolved_variables:
                lines.append(f"  - {label}: {value}")

        lines.append("The above workflow context is run-specific. Do not treat it as Agent Soul or persistent memory.")
        return "\n".join(lines), input_text_truncations, tuple(secret_prompt_redactions)

    def _summarize_uploaded_workflow_files(self, variable_pool: VariablePoolReader) -> str | None:
        files = get_system_value(variable_pool, SystemVariableKey.FILES)
        if files is None:
            return None
        if isinstance(files, list | tuple) and not files:
            return None
        return self._summarize_value(files)

    def _build_workflow_task_prompt(
        self,
        context: WorkflowAgentRuntimeBuildContext,
        node_job: WorkflowNodeJobConfig,
    ) -> str:
        del context
        return expand_prompt_mentions(node_job.workflow_prompt, build_node_job_mention_resolver(node_job)).strip()

    def _effective_previous_node_output_refs(
        self,
        node_job: WorkflowNodeJobConfig,
    ) -> list[WorkflowPreviousNodeOutputRef]:
        """Derive effective refs from the current frontend task markers.

        The task text is the source of truth for previous-node context. When
        the prompt has no frontend markers, stale persisted refs are discarded
        instead of being carried forward into workflow context.
        """
        if not node_job.workflow_prompt:
            return list(node_job.previous_node_output_refs)

        return workflow_previous_node_output_refs_from_selectors(
            extract_workflow_node_output_selectors(node_job.workflow_prompt)
        )

    def _format_context_value(
        self,
        selector: tuple[str, ...],
        value: Any,
    ) -> tuple[str, WorkflowAgentTextTruncation | None]:
        """Format one workflow context value and return truncation diagnostics when clipped.

        Preconditions: ``selector`` is a non-empty canonical selector tuple.
        Postconditions: String values exceeding
        ``WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT`` are clipped with
        ``_TRUNCATION_SUFFIX`` and accompanied by a truncation record containing
        only the selector and counts; non-string values are rendered via
        ``_summarize_value`` with no truncation record. Does not mutate ``value``.
        """
        limit = WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT
        if isinstance(value, str):
            original_characters = len(value)
            if original_characters > limit:
                truncation: WorkflowAgentTextTruncation = {
                    "selector": selector,
                    "original_characters": original_characters,
                    "limit": limit,
                    "sent_characters": limit,
                }
                return value[:limit] + _TRUNCATION_SUFFIX, truncation
            return value, None
        return self._summarize_value(value), None

    def _resolve_previous_node_outputs(
        self,
        variable_pool: VariablePoolReader,
        refs: Sequence[WorkflowPreviousNodeOutputRef],
    ) -> tuple[list[tuple[str, str]], list[WorkflowAgentTextTruncation]]:
        """Resolve each reference before rendering and record each clipped text value."""
        resolved: list[tuple[str, str]] = []
        truncations: list[WorkflowAgentTextTruncation] = []
        for ref in refs:
            selector, value = self._resolve_previous_node_output(variable_pool, ref)
            rendered_value, truncation = self._format_context_value(selector, value)
            if truncation is not None:
                truncations.append(truncation)
            resolved.append((".".join(selector), rendered_value))
        return resolved, truncations

    def _resolve_workflow_context_variables(
        self,
        variable_pool: VariablePoolReader,
        selectors: Sequence[tuple[str, ...]],
        *,
        skipped_selectors: frozenset[tuple[str, ...]],
    ) -> tuple[list[tuple[str, str]], list[WorkflowAgentTextTruncation], list[tuple[str, str]]]:
        """Resolve referenced workflow context variables while skipping absent optional entries.

        Preconditions: ``selectors`` contains deduplicated context-variable
        selectors and ``skipped_selectors`` lists selectors already rendered in
        dedicated context sections.
        Postconditions: Present non-skipped selectors are formatted in input
        order using the same text truncation limit and file download-mapping
        rules as previous node outputs; absent selectors are omitted. Any
        ``SecretSegment`` produces a log-redaction pair so persisted request
        diagnostics mask the secret value. Does not mutate ``variable_pool``.
        """
        resolved: list[tuple[str, str]] = []
        truncations: list[WorkflowAgentTextTruncation] = []
        secret_redactions: list[tuple[str, str]] = []
        for selector in selectors:
            if selector not in skipped_selectors:
                segment = variable_pool.get(selector)
                if segment is not None:
                    label = ".".join(selector)
                    rendered_value, truncation = self._format_context_value(selector, segment.value)
                    if truncation is not None:
                        truncations.append(truncation)
                    if isinstance(segment, SecretSegment):
                        secret_redactions.append((f"  - {label}: {rendered_value}", f"  - {label}: [REDACTED]"))
                    resolved.append((label, rendered_value))
        return resolved, truncations, secret_redactions

    @staticmethod
    def _resolve_previous_node_output(
        variable_pool: VariablePoolReader, ref: WorkflowPreviousNodeOutputRef
    ) -> tuple[tuple[str, ...], Any]:
        """Resolve a canonical selector to its path and unmodified workflow value.

        The pool must contain the referenced segment. Invalid or missing references
        raise the existing request-build error; no pool state is changed.
        """
        selector = normalize_previous_node_output_selector(ref)
        if not selector:
            raise WorkflowAgentRuntimeRequestBuildError(
                "invalid_previous_node_output_ref",
                "Workflow Agent node has invalid previous node output ref.",
            )
        segment = variable_pool.get(selector)
        if segment is None:
            raise WorkflowAgentRuntimeRequestBuildError(
                "missing_previous_node_output",
                f"Workflow Agent node cannot resolve previous node output {'.'.join(selector)}.",
            )
        return selector, segment.value

    @staticmethod
    def _summarize_value(value: Any) -> str:
        """Render file mappings and retain the legacy preview limit for other values."""
        prompt_payload, used_download_mapping = WorkflowAgentRuntimeRequestBuilder._resolve_prompt_payload_value(value)
        if used_download_mapping:
            return json.dumps(prompt_payload, ensure_ascii=False, separators=(",", ":"))

        text = str(value)
        if len(text) > _WORKFLOW_AGENT_NON_TEXT_CONTEXT_CHARACTER_LIMIT:
            return text[:_WORKFLOW_AGENT_NON_TEXT_CONTEXT_CHARACTER_LIMIT] + _TRUNCATION_SUFFIX
        return text

    @classmethod
    def _resolve_prompt_payload_value(cls, value: Any) -> tuple[Any, bool]:
        # File-valued workflow context must surface as Agent Stub download
        # mappings so the model can materialize those inputs with
        # `dify-agent file download TRANSFER_METHOD REFERENCE_OR_URL` inside the sandbox.
        download_mapping = cls._agent_stub_download_mapping(value)
        if download_mapping is not None:
            return download_mapping, True

        if isinstance(value, list | tuple):
            changed = False
            resolved_items: list[Any] = []
            for item in value:
                resolved_item, item_changed = cls._resolve_prompt_payload_value(item)
                resolved_items.append(resolved_item)
                changed = changed or item_changed
            return resolved_items, changed

        if isinstance(value, Mapping):
            changed = False
            resolved_items_by_key: dict[str, Any] = {}
            for key, item in value.items():
                resolved_item, item_changed = cls._resolve_prompt_payload_value(item)
                resolved_items_by_key[str(key)] = resolved_item
                changed = changed or item_changed
            return resolved_items_by_key, changed

        return value, False

    @staticmethod
    def _agent_stub_download_mapping(value: Any) -> dict[str, Any] | None:
        try:
            if isinstance(value, File):
                transfer_method = _AGENT_STUB_FILE_TRANSFER_METHODS.get(value.transfer_method)
                if transfer_method is None:
                    return None
                if value.transfer_method == FileTransferMethod.REMOTE_URL:
                    url = value.remote_url
                    if not isinstance(url, str) or not url:
                        return None
                    mapping = AgentStubFileMapping(transfer_method=transfer_method, url=url)
                else:
                    reference = value.reference
                    if not isinstance(reference, str) or not reference:
                        return None
                    mapping = AgentStubFileMapping(transfer_method=transfer_method, reference=reference)
                return mapping.model_dump(mode="json", exclude_none=True)

            if isinstance(value, Mapping):
                transfer_method = value.get("transfer_method")
                if not isinstance(transfer_method, str):
                    return None
                if transfer_method == "remote_url":
                    mapping = AgentStubFileMapping(
                        transfer_method="remote_url",
                        url=value.get("url") or value.get("remote_url"),
                    )
                elif transfer_method in {"local_file", "tool_file", "datasource_file"}:
                    mapping = AgentStubFileMapping(
                        transfer_method=cast(AgentStubFileTransferMethod, transfer_method),
                        reference=value.get("reference"),
                    )
                else:
                    return None
                return mapping.model_dump(mode="json", exclude_none=True)
        except ValidationError:
            return None

        return None

    @staticmethod
    def _build_output_config(
        declared_outputs: Sequence[DeclaredOutputConfig],
        output_routes: WorkflowOutputRoutes | None = None,
        variable_pool: VariablePoolReader | None = None,
    ) -> AgentBackendOutputConfig | None:
        """Build the structured-output layer config sent to Agent backend.

        Enabled routing adds a required system ``switch``
        in the same Agent call. Omit the structured-output layer only when there
        are no custom outputs and routing is disabled.
        """
        if not declared_outputs and (output_routes is None or not output_routes.enabled):
            return None

        properties: dict[str, Any] = {"text": {"type": "string"}}
        required: list[str] = []
        if output_routes is not None and output_routes.enabled:
            if variable_pool is None:
                raise ValueError("Output route selection requires a workflow variable pool.")
            descriptions = [
                f"{route.id} ({route.label or route.id}): {convert_template(variable_pool, route.name).text}"
                for route in output_routes.routes
            ]
            properties["switch"] = {
                "type": "string",
                "enum": [route.id for route in output_routes.routes],
                "description": "Select exactly one route ID based on the task result:\n" + "\n".join(descriptions),
            }
            required.append("switch")
        for output in declared_outputs:
            properties[output.name] = WorkflowAgentRuntimeRequestBuilder._schema_for_declared_output(output)
            if output.required:
                required.append(output.name)
        schema: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return AgentBackendOutputConfig(
            json_schema=schema,
            description=WorkflowAgentRuntimeRequestBuilder._build_output_description(declared_outputs),
        )

    @staticmethod
    def _schema_for_declared_output(output: DeclaredOutputConfig) -> dict[str, Any]:
        schema = WorkflowAgentRuntimeRequestBuilder._schema_for_type(
            output.type,
            array_item=output.array_item,
            children=output.children,
        )
        if output.description:
            schema["description"] = output.description
        return schema

    @staticmethod
    def _schema_for_type(
        output_type: DeclaredOutputType,
        *,
        array_item: DeclaredArrayItem | None = None,
        children: Sequence[DeclaredOutputChildConfig] | None = None,
    ) -> dict[str, Any]:
        match output_type:
            case DeclaredOutputType.STRING:
                return {"type": "string"}
            case DeclaredOutputType.NUMBER:
                return {"type": "number"}
            case DeclaredOutputType.BOOLEAN:
                return {"type": "boolean"}
            case DeclaredOutputType.OBJECT:
                object_schema: dict[str, Any] = {"type": "object"}
                WorkflowAgentRuntimeRequestBuilder._apply_child_properties(object_schema, children or [])
                return object_schema
            case DeclaredOutputType.ARRAY:
                # Stage 4 §4.2: items shape mirrors the declared array_item.
                # Validator guarantees array_item is set when type is array.
                item_type = array_item.type if array_item else DeclaredOutputType.OBJECT
                array_schema: dict[str, Any] = {
                    "type": "array",
                    "items": WorkflowAgentRuntimeRequestBuilder._schema_for_type(
                        item_type,
                        children=array_item.children if array_item else None,
                    ),
                }
                if array_item is not None and array_item.description:
                    array_schema["items"]["description"] = array_item.description
                return array_schema
            case DeclaredOutputType.FILE:
                return WorkflowAgentRuntimeRequestBuilder._agent_stub_output_file_mapping_schema()
        assert_never(output_type)

    @staticmethod
    def _agent_stub_output_file_mapping_schema() -> dict[str, Any]:
        """JSON Schema for Agent-produced output file mappings.

        ``AgentStubFileMapping.model_json_schema()`` cannot express the model's
        ``after`` validator: only ``remote_url`` may carry ``url``; every other
        method must carry a canonical ``reference``. The structured-output model
        needs that relationship in the schema, otherwise it may emit
        ``{"transfer_method": "local_file", "url": "..."}``, which passes the
        broad generated schema but fails API-side output type checking.

        For files produced inside an Agent run, the supported persisted shape is
        narrower than the full CLI upload stdout: the sandbox must upload the
        local artifact via ``dify-agent file upload <path>``, then use the
        returned ``reference`` inside the accepted ``tool_file`` mapping shape
        for structured ``final_output``. ``local_file`` and ``datasource_file``
        are valid for existing file references in workflow context, not for
        newly produced Agent output files.
        """
        return {
            "title": "AgentStubFileMapping",
            "description": (
                "Agent output file mapping. Use `tool_file` with `reference` for files uploaded by "
                "`dify-agent file upload <path>`; use `remote_url` only for files already reachable by URL."
            ),
            "anyOf": [
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["transfer_method", "reference"],
                    "properties": {
                        "transfer_method": {
                            "type": "string",
                            "enum": ["tool_file"],
                        },
                        "reference": {
                            "type": "string",
                            "minLength": 1,
                            "pattern": _CANONICAL_DIFY_FILE_REFERENCE_PATTERN,
                            "description": (
                                "Canonical Dify file reference returned by `dify-agent file upload <path>`. "
                                "Never use a local path, filename, URL, or synthesized dify-file-ref here."
                            ),
                        },
                    },
                },
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["transfer_method", "url"],
                    "properties": {
                        "transfer_method": {
                            "type": "string",
                            "enum": ["remote_url"],
                        },
                        "url": {
                            "type": "string",
                            "minLength": 1,
                            "description": "Remote URL for a file that is already publicly reachable.",
                        },
                    },
                },
            ],
        }

    @staticmethod
    def _build_output_description(declared_outputs: Sequence[DeclaredOutputConfig]) -> str | None:
        file_output_lines: list[str] = []
        for output in declared_outputs:
            if output.type == DeclaredOutputType.FILE:
                file_output_lines.append(
                    f"- `{output.name}`: create the file in the sandbox, run `dify-agent file upload <path>`, "
                    f"then set `final_output.{output.name}` to a `tool_file` mapping using the returned "
                    f"`reference`. Do not call `final_output` before the upload command succeeds. Do not use "
                    "the local path, filename, URL, or a synthesized/base64-encoded value as the `reference`."
                )
            elif (
                output.type == DeclaredOutputType.ARRAY
                and output.array_item is not None
                and output.array_item.type == DeclaredOutputType.FILE
            ):
                file_output_lines.append(
                    f"- `{output.name}`: for every produced file, run `dify-agent file upload <path>` and set "
                    f"`final_output.{output.name}` to an array of `tool_file` mappings using the returned "
                    f"`reference` values. Do not call `final_output` before all upload commands succeed. Do not use "
                    "local paths, filenames, URLs, or synthesized/base64-encoded values as `reference` values."
                )
        if not file_output_lines:
            return None

        return "\n".join(
            [
                "When filling file outputs, do not return a local filesystem path directly.",
                "Upload each sandbox-local file through the Agent Stub CLI first. For structured `final_output`, use "
                "only the accepted file-mapping shape and the returned `reference`; never invent the `reference` "
                "value.",
                "If you are replying to the user in natural language and want them to open or download the produced "
                "file, include the returned `public_download_url` in that reply instead of copying it into structured "
                "`final_output` unless the schema explicitly asks for it.",
                *file_output_lines,
            ]
        )

    @staticmethod
    def _apply_child_properties(schema: dict[str, Any], children: Sequence[DeclaredOutputChildConfig]) -> None:
        if not children:
            return
        properties: dict[str, Any] = {}
        required: list[str] = []
        for child in children:
            child_schema = WorkflowAgentRuntimeRequestBuilder._schema_for_type(
                child.type,
                array_item=child.array_item,
                children=child.children,
            )
            if child.description:
                child_schema["description"] = child.description
            properties[child.name] = child_schema
            if child.required:
                required.append(child.name)
        schema["properties"] = properties
        if required:
            schema["required"] = required


def _apply_secret_prompt_redactions(
    redacted: dict[str, Any],
    replacements: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    """Redact rendered SecretSegment context lines inside a serialized run request copy.

    Preconditions: ``redacted`` is a fresh serialized copy produced by
    ``redact_run_request_for_log`` and ``replacements`` maps rendered
    ``- Workflow variables:`` lines to their redacted replacements.
    Postconditions: Updates only the user-prompt text field of
    ``workflow_user_prompt`` or ``user_prompt`` layers in ``redacted`` and
    returns ``redacted``; leaves unrelated layers and original ``CreateRunRequest``
    instances untouched.
    """
    composition = redacted.get("composition")
    layers = composition.get("layers") if isinstance(composition, dict) else None
    if not isinstance(layers, list):
        return redacted
    for layer in layers:
        if isinstance(layer, dict):
            layer_name = layer.get("name")
            config = layer.get("config")
            if isinstance(config, dict):
                prompt_key = (
                    "user"
                    if layer_name == WORKFLOW_USER_PROMPT_LAYER_ID
                    else "text"
                    if layer_name == "user_prompt"
                    else None
                )
                if prompt_key is not None and isinstance(config.get(prompt_key), str):
                    prompt_text = config[prompt_key]
                    for raw_line, masked_line in replacements:
                        prompt_text = prompt_text.replace(raw_line, masked_line)
                    config[prompt_key] = prompt_text
    return redacted


def build_shell_layer_config(
    agent_soul: AgentSoulConfig,
    *,
    tenant_id: str | None = None,
    difyctl_pat_encrypted: str | None = None,
    token_decryptor: Callable[[str, str], str] | None = None,
) -> DifyShellLayerConfig:
    """Map Agent Soul shell-adjacent fields into the Agent backend shell config.

    Also serves as the centralized decryption point for an Agent's optional
    ``difyctl_pat_encrypted`` across both Agent App and Workflow Agent run paths,
    keeping plaintext PATs in memory on the wire request rather than in
    ``AgentSoulConfig``, shell ``env``, or ``secret_refs``.
    Preconditions: ``agent_soul`` is validated; ``token_decryptor``, when
    provided, accepts ``(tenant_id, ciphertext)`` and returns plaintext.
    Postconditions: Returns ``DifyShellLayerConfig`` with decrypted
    ``difyctl_token`` only when both ``tenant_id`` and ``difyctl_pat_encrypted``
    are truthy.
    """
    difyctl_token: str | None = None
    if tenant_id and difyctl_pat_encrypted:
        resolved_decryptor = token_decryptor or decrypt_token
        difyctl_token = resolved_decryptor(tenant_id, difyctl_pat_encrypted)
    return DifyShellLayerConfig(
        cli_tools=[
            tool
            for tool in (_shell_cli_tool(item) for item in agent_soul.tools.cli_tools if _cli_tool_enabled(item))
            if tool is not None
        ],
        env=_shell_env_vars(agent_soul.env.variables, agent_soul.env.secret_refs),
        secret_refs=[
            secret for secret in (_shell_secret_ref(item) for item in agent_soul.env.secret_refs) if secret is not None
        ],
        difyctl_token=difyctl_token,
    )


def build_knowledge_layer_config(
    agent_soul: AgentSoulConfig, *, variable_pool: VariablePoolReader | None = None
) -> DifyKnowledgeBaseLayerConfig | None:
    """Map Agent Soul knowledge sets into one Dify knowledge-base layer.

    Agent Soul DTO validation owns malformed set rejection. Runtime mapping is
    intentionally lossless: every configured set is forwarded with its query
    policy, dataset refs, retrieval controls, and metadata-filtering controls.
    ``score_threshold=None`` means disabled threshold filtering and maps to the
    inner retrieval request's ``0.0`` default through the Agent backend DTO.
    Preconditions: ``agent_soul`` is validated. Workflow callers provide the
    current run's variable pool; ``None`` preserves standalone literal filters.
    Postconditions: Return no layer for empty sets, otherwise map every set
    without mutating the saved configuration. Missing manual-filter references
    raise ``WorkflowAgentRuntimeRequestBuildError``.
    """
    if not agent_soul.knowledge.sets:
        return None

    return DifyKnowledgeBaseLayerConfig(
        sets=[
            DifyKnowledgeSetConfig(
                id=knowledge_set.id,
                name=knowledge_set.name,
                description=knowledge_set.description,
                datasets=[
                    DifyKnowledgeDatasetConfig(
                        id=dataset.id or "",
                        name=dataset.name,
                        description=dataset.description,
                    )
                    for dataset in knowledge_set.datasets
                ],
                query=DifyKnowledgeQueryConfig(
                    mode=cast(Literal["user_query", "generated_query"], knowledge_set.query.mode.value),
                    value=knowledge_set.query.value,
                ),
                retrieval=_knowledge_retrieval_config(knowledge_set.retrieval),
                metadata_filtering=_knowledge_metadata_filtering_config(
                    knowledge_set.metadata_filtering, variable_pool=variable_pool
                ),
            )
            for knowledge_set in agent_soul.knowledge.sets
        ],
    )


def _knowledge_retrieval_config(retrieval: AgentKnowledgeRetrievalConfig) -> DifyKnowledgeRetrievalConfig:
    weights = None
    if retrieval.weights is not None:
        # The dify-agent runtime payload only consumes the nested vector/keyword
        # settings; ``weight_type`` is an API-side authoring detail and must not
        # leak into the inner request shape.
        weights = (
            cast(
                dict[str, Any],
                {
                    key: value
                    for key, value in {
                        "vector_setting": retrieval.weights.vector_setting,
                        "keyword_setting": retrieval.weights.keyword_setting,
                    }.items()
                    if value is not None
                },
            )
            or None
        )

    return DifyKnowledgeRetrievalConfig(
        mode=retrieval.mode,
        top_k=retrieval.top_k,
        score_threshold=retrieval.score_threshold or 0.0,
        reranking_mode=retrieval.reranking_mode,
        reranking_enable=retrieval.reranking_enable,
        reranking_model=DifyKnowledgeRerankingModelConfig(
            provider=retrieval.reranking_model.provider,
            model=retrieval.reranking_model.model,
        )
        if retrieval.reranking_model is not None
        else None,
        weights=weights,
        model=_knowledge_model_config(retrieval.model),
    )


def _knowledge_metadata_filtering_config(
    metadata_filtering: AgentKnowledgeMetadataFilteringConfig,
    *,
    variable_pool: VariablePoolReader | None,
) -> DifyKnowledgeMetadataFilteringConfig:
    """Map validated metadata settings to the runtime DTO.

    Preconditions: A supplied pool belongs to the current workflow run.
    Postconditions: Resolve only value-taking manual filters with a pool,
    preserving saved settings and stripping editor-only fields. Value-free
    operators ignore retained templates. Missing required references raise
    ``WorkflowAgentRuntimeRequestBuildError`` without changing the settings.
    """
    conditions = metadata_filtering.conditions
    if conditions is not None and metadata_filtering.mode == "manual" and variable_pool is not None:
        try:
            conditions = conditions.model_copy(
                update={
                    "conditions": [
                        condition.model_copy(update={"value": resolve_template_value(condition.value, variable_pool)})
                        if condition.comparison_operator not in ("empty", "not empty")
                        else condition
                        for condition in conditions.conditions
                    ]
                }
            )
        except ValueError as error:
            raise WorkflowAgentRuntimeRequestBuildError(
                "agent_metadata_filter_variable_not_found", str(error)
            ) from error

    return DifyKnowledgeMetadataFilteringConfig(
        mode=metadata_filtering.mode,
        model_config=_knowledge_model_config(metadata_filtering.metadata_model_config),
        conditions=DifyKnowledgeMetadataConditions.model_validate(
            conditions.model_dump(mode="json", exclude={"conditions": {"__all__": {"id", "metadata_id"}}}),
        )
        if conditions is not None
        else None,
    )


def _knowledge_model_config(model: AgentKnowledgeModelConfig | None) -> DifyKnowledgeModelConfig | None:
    if model is None:
        return None
    return DifyKnowledgeModelConfig(
        provider=model.provider,
        name=model.name,
        mode=model.mode,
        completion_params=model.completion_params,
    )


def append_runtime_warnings(metadata: dict[str, Any], warnings: list[dict[str, str]]) -> None:
    """Merge build-time warnings into the metadata runtime-support manifest."""
    if not warnings:
        return
    manifest = metadata.setdefault("runtime_support", {})
    if isinstance(manifest, dict):
        existing = manifest.setdefault("unsupported_runtime_warnings", [])
        if isinstance(existing, list):
            existing.extend(warnings)


def build_config_aware_soul_mention_resolver(
    agent_soul: AgentSoulConfig,
    *,
    runtime_config_skills: Sequence[DifyConfigSkillConfig] = (),
):
    """Resolve config skill/file mentions and delegate the rest to Agent Soul."""

    base_resolver = build_soul_mention_resolver(agent_soul)
    skill_names = {item.name for item in agent_soul.config_skills if not item.is_missing}
    skill_names.update(item.name for item in runtime_config_skills)
    file_names = {item.name for item in agent_soul.config_files if not item.is_missing}

    def _resolve(mention: object) -> str | None:
        if not hasattr(mention, "kind") or not hasattr(mention, "ref_id"):
            return None
        kind = cast(MentionKind, mention.kind)
        ref_id = cast(str, mention.ref_id)
        label = cast(str | None, getattr(mention, "label", None))
        if kind == MentionKind.SKILL:
            return ref_id if ref_id in skill_names else label or ref_id
        if kind == MentionKind.FILE:
            return ref_id if ref_id in file_names else label or ref_id
        return base_resolver(cast(Any, mention))

    return _resolve


def load_runtime_agent_skill_configs(
    *, tenant_id: str, agent_id: str, config_snapshot_id: str | None
) -> list[DifyConfigSkillConfig]:
    """Describe Skills for the selected snapshot. Pass None for shared and personal Build Draft runs."""
    from services.skill_management_service import SkillManagementService

    try:
        runtime_skills = SkillManagementService().list_runtime_agent_skills(
            tenant_id=tenant_id,
            agent_id=agent_id,
            include_draft=config_snapshot_id is None,
            config_snapshot_id=config_snapshot_id,
        )
    except OperationalError as exc:
        if "no such table: agent_skill_bindings" not in str(exc.orig):
            raise
        runtime_skills = []
    return [
        ResolvedRuntimeSkill(
            name=str(item["name"]),
            archive_id=str(item["file_id"]),
            description=str(item.get("description") or ""),
            size=cast(int | None, item.get("size")),
            mime_type=cast(str | None, item.get("mime_type")),
        )
        for item in runtime_skills
    ]


def build_config_layer_config(
    agent_soul: AgentSoulConfig,
    *,
    agent_id: str | None = None,
    config_version_id: str | None = None,
    config_version_kind: Literal["snapshot", "draft", "build_draft"] = "snapshot",
    runtime_config_skills: Sequence[DifyConfigSkillConfig] = (),
) -> tuple[DifyConfigLayerConfig, list[dict[str, str]]]:
    """Build the always-present Agent config layer from Agent Soul state.

    The ``dify.config`` layer must exist for every Agent v2 runtime request so
    the backend can expose the config CLI/help surface even when the current
    Agent Soul has no config assets, note, or prompt mentions.
    """

    ordered_mentions = list(
        dict.fromkeys(
            mention.ref_id
            for mention in parse_prompt_mentions(agent_soul.prompt.system_prompt)
            if mention.kind in {MentionKind.SKILL, MentionKind.FILE} and mention.ref_id
        )
    )
    available_skills = [skill for skill in agent_soul.config_skills if not skill.is_missing]
    skill_configs = [
        DifyConfigSkillConfig(
            name=skill.name,
            description=skill.description,
            size=skill.size,
            mime_type=skill.mime_type,
        )
        for skill in available_skills
    ]
    seen_skill_names = {skill.name for skill in skill_configs}
    for skill in runtime_config_skills:
        if skill.name in seen_skill_names:
            continue
        seen_skill_names.add(skill.name)
        skill_configs.append(skill)
    available_files = [file_ref for file_ref in agent_soul.config_files if not file_ref.is_missing]
    skill_names = {skill.name for skill in skill_configs}
    file_names = {file_ref.name for file_ref in available_files}
    warnings: list[dict[str, str]] = [
        {
            "section": "agent_soul.config",
            "code": "config_asset_missing",
            "message": f"config {kind} '{item.name}' is unavailable and was excluded from runtime.",
        }
        for kind, items in (("skill", agent_soul.config_skills), ("file", agent_soul.config_files))
        for item in items
        if item.is_missing
    ]
    mentioned_skill_names: list[str] = []
    mentioned_file_names: list[str] = []
    for name in ordered_mentions:
        if name in skill_names:
            mentioned_skill_names.append(name)
            continue
        if name in file_names:
            mentioned_file_names.append(name)
            continue
        warnings.append(
            {
                "section": "agent_soul.prompt.system_prompt",
                "code": "mention_target_missing",
                "message": f"config mention '{name}' has no matching config asset.",
            }
        )

    return (
        DifyConfigLayerConfig(
            agent_id=agent_id,
            config_version=DifyConfigVersionConfig(
                id=config_version_id,
                kind=config_version_kind,
                writable=config_version_kind == "build_draft",
            ),
            skills=skill_configs,
            files=[
                DifyConfigFileConfig(
                    name=file_ref.name,
                    size=file_ref.size,
                    mime_type=file_ref.mime_type,
                )
                for file_ref in available_files
            ],
            env_keys=_agent_soul_config_env_keys(agent_soul),
            note=agent_soul.config_note,
            mentioned_skill_names=mentioned_skill_names,
            mentioned_file_names=mentioned_file_names,
        ),
        warnings,
    )


def _agent_soul_config_env_keys(agent_soul: AgentSoulConfig) -> list[str]:
    keys = [item.key or item.name or item.env_name or item.variable for item in agent_soul.env.variables]
    return [key for key in keys if key]


def _cli_tool_enabled(item: object) -> bool:
    """A CLI tool is bootstrapped unless explicitly disabled (default is enabled)."""
    data = _plain_mapping(item)
    if data.get("enabled") is False:
        return False
    if data.get("pre_authorized") is False or _permission_denied(data):
        return False
    return not _dangerous_without_acknowledgement(data)


def _shell_cli_tool(item: object) -> DifyShellCliToolConfig | None:
    data = _plain_mapping(item)
    commands: list[str] = []
    raw_commands = data.get("install_commands")
    if isinstance(raw_commands, list):
        commands.extend(str(command) for command in raw_commands if str(command).strip())
    # ``command`` is the typed AgentCliToolConfig field; the rest are accepted aliases.
    for key in ("install_command", "install", "setup_command", "command"):
        raw_command = data.get(key)
        if isinstance(raw_command, str) and raw_command.strip():
            commands.append(raw_command)
    name = data.get("name") or data.get("tool_name") or data.get("label")
    if not commands and not isinstance(name, str):
        return None
    tool_env = data.get("env") if isinstance(data.get("env"), Mapping) else {}
    env = _shell_env_vars(_env_entries(tool_env, "variables"), _env_entries(tool_env, "secret_refs"))
    secret_refs = [
        secret_ref
        for secret_ref in (_shell_secret_ref(item) for item in _env_entries(tool_env, "secret_refs"))
        if secret_ref is not None
    ]
    return DifyShellCliToolConfig(
        name=name if isinstance(name, str) else None,
        install_commands=commands,
        env=env,
        secret_refs=secret_refs,
    )


def _env_entries(env: object, key: str) -> list[object]:
    if not isinstance(env, Mapping):
        return []
    entries = env.get(key)
    if not isinstance(entries, list):
        return []
    return entries


def _shell_env_vars(variables: Sequence[object], secret_refs: Sequence[object]) -> list[DifyShellEnvVarConfig]:
    env_vars = [_shell_env_var(item) for item in variables]
    secret_env_vars = [_shell_env_var(item) for item in secret_refs if _has_secret_value(item)]
    return [env for env in [*env_vars, *secret_env_vars] if env is not None]


def _shell_env_var(item: object) -> DifyShellEnvVarConfig | None:
    data = _plain_mapping(item)
    name = _name_from_mapping(data)
    if name is None:
        return None
    value = data.get("value", data.get("default", ""))
    if not isinstance(value, str):
        value = str(value)
    return DifyShellEnvVarConfig(name=name, value=value)


def _shell_secret_ref(item: object) -> DifyShellSecretRefConfig | None:
    data = _plain_mapping(item)
    name = _name_from_mapping(data)
    if name is None:
        return None
    # Inline Composer values are passed as env vars because the agent-backend
    # secret ref schema only accepts short backend-managed reference IDs.
    if _has_secret_value(item):
        return None
    ref = data.get("ref") or data.get("credential_id") or data.get("provider_credential_id")
    if ref is None:
        ref = data.get("id")
    if ref is None:
        return None
    return DifyShellSecretRefConfig(name=name, ref=str(ref) if ref is not None else None)


def _plain_mapping(item: object) -> dict[str, Any]:
    if isinstance(item, BaseModel):
        return item.model_dump(mode="python", exclude_none=True, exclude_defaults=True)
    if isinstance(item, Mapping):
        return dict(item)
    return {}


def _has_secret_value(item: object) -> bool:
    data = _plain_mapping(item)
    value = data.get("value")
    return isinstance(value, str) and bool(value)


def _name_from_mapping(item: Mapping[str, Any]) -> str | None:
    for key in ("name", "key", "env_name", "variable"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _permission_denied(data: Mapping[str, Any]) -> bool:
    permission = data.get("permission")
    if isinstance(permission, Mapping):
        allowed = permission.get("allowed")
        if allowed is False:
            return True
        status = permission.get("status") or permission.get("state")
        if isinstance(status, str) and status in _DENIED_PERMISSION_STATUSES:
            return True

    for key in ("authorization_status", "permission_status", "status"):
        status = data.get(key)
        if isinstance(status, str) and status in _DENIED_PERMISSION_STATUSES:
            return True
    return False


def _dangerous_without_acknowledgement(data: Mapping[str, Any]) -> bool:
    dangerous = any(data.get(key) is True for key in _DANGEROUS_FLAG_KEYS)
    risk_level = data.get("risk_level")
    if isinstance(risk_level, str) and risk_level == "dangerous":
        dangerous = True
    if not dangerous:
        return False
    return not any(data.get(key) is True for key in _DANGEROUS_ACK_KEYS)
