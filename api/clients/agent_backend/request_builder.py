"""Build ``dify-agent`` run requests from API-side product concepts.

This module is intentionally an adapter, not a wire DTO package. The emitted
object is always ``dify_agent.protocol.CreateRunRequest`` so the Agent backend
protocol has a single owner. API-only context such as Agent Soul vs workflow job
prompt is preserved in registered module names. Execution identifiers live in
execution_context Config; model, tool and resource references are explicit Config
fields. The wire request contains current Config and optional state-only snapshot.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import ClassVar, Literal

from dify_agent.layers.config import DifyConfigLayerConfig
from dify_agent.layers.dify_core_tools import DifyCoreToolsLayerConfig
from dify_agent.layers.dify_plugin import (
    DifyModelModality,
    DifyPluginLLMLayerConfig,
    DifyPluginToolsLayerConfig,
)
from dify_agent.layers.execution_context import (
    DifyExecutionContextLayerConfig,
)
from dify_agent.layers.knowledge import DifyKnowledgeBaseLayerConfig
from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.output import DifyOutputLayerConfig
from dify_agent.layers.prompt import Config as PromptConfig
from dify_agent.layers.read_media import DifyReadMediaLayerConfig
from dify_agent.layers.runtime import DifyRuntimeLayerConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from dify_agent.layers.transcript import DifyTranscriptLayerConfig
from dify_agent.layers.user_prompt import (
    DifyUserPromptFileConfig,
    DifyUserPromptImageConfig,
    DifyUserPromptLayerConfig,
)
from dify_agent.protocol import (
    DIFY_AGENT_HISTORY_LAYER_ID,
    DIFY_AGENT_MODEL_LAYER_ID,
    DIFY_AGENT_OUTPUT_LAYER_ID,
    CreateRunRequest,
    RunComposition,
    RunLayerSpec,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator
from pydantic_ai.settings import ModelSettings

from models.agent_config_entities import AgentHarnessCompactionMode, AgentHarnessProfile, AgentSoulHarnessConfig

AGENT_SOUL_PROMPT_LAYER_ID = "agent_soul_prompt"
WORKFLOW_NODE_JOB_PROMPT_LAYER_ID = "workflow_node_job_prompt"
WORKFLOW_USER_PROMPT_LAYER_ID = "workflow_user_prompt"
AGENT_APP_USER_PROMPT_LAYER_ID = "agent_app_user_prompt"
DIFY_EXECUTION_CONTEXT_LAYER_ID = "execution_context"
DIFY_RUNTIME_LAYER_ID = "runtime"
DIFY_CONFIG_LAYER_ID = "config"
DIFY_PLUGIN_TOOLS_LAYER_ID = "tools"
DIFY_CORE_TOOLS_LAYER_ID = "core_tools"
DIFY_KNOWLEDGE_BASE_LAYER_ID = "knowledge"
DIFY_KNOWLEDGE_FS_LAYER_ID = "knowledge_fs"
DIFY_SHELL_LAYER_ID = "shell"
DIFY_READ_MEDIA_LAYER_ID = "read_media"
DIFY_TRANSCRIPT_LAYER_ID = "transcript"
type AgentConfigVersionKind = Literal["snapshot", "draft", "build_draft"]


def _knowledge_fs_spec(run_input: AgentBackendWorkflowNodeRunInput | AgentBackendAgentAppRunInput) -> RunLayerSpec:
    if not run_input.include_shell or run_input.knowledge_fs is None:
        raise ValueError("KnowledgeFS requires shell and a KnowledgeFS binding")
    return RunLayerSpec(
        name=DIFY_KNOWLEDGE_FS_LAYER_ID,
        config=run_input.knowledge_fs.model_dump(mode="json"),
    )


def _markdown_backtick_fence(text: str) -> str:
    """Choose a fence that will not terminate inside the prompt body."""
    longest_backtick_run = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest_backtick_run + 1)


_BUILD_DRAFT_AGENT_SOUL_PROMPT = """You are running in build mode.

Objective:
- Improve this agent's working environment, configuration, tools, files, notes,
  and context so it can handle the intended task well.

Guidance:
- Treat the intended task as context for setup work, validation, and configuration decisions.
- Perform concrete investigative or setup steps when they help improve or verify the agent configuration.
- Use the installed `dify-agent` CLI when you need to inspect or persist Agent configuration."""


def _wrap_build_draft_agent_soul_prompt(prompt: str | None) -> str:
    """Reframe build-draft Agent Soul prompts as preparation work for a future run."""
    prompt_body = (prompt or "").strip()
    if not prompt_body:
        return _BUILD_DRAFT_AGENT_SOUL_PROMPT + "\n\nIntended task for later normal runs:\nNo task prompt was provided."
    fence = _markdown_backtick_fence(prompt_body)
    return (
        _BUILD_DRAFT_AGENT_SOUL_PROMPT
        + f"\n\nIntended task for later normal runs:\n{fence}text\n{prompt_body}\n{fence}"
    )


def _agent_soul_prompt_for_layer(
    prompt: str | None,
    *,
    config_version_kind: AgentConfigVersionKind,
) -> str | None:
    """Preserve normal snapshot/draft prompts and only wrap build-draft prompts.

    The API-side layer adapter is the product boundary where Agent Soul text
    becomes the model-facing system-prompt layer. ``snapshot`` and normal
    ``draft`` runs pass through the original effective prompt unchanged, while
    ``build_draft`` always emits a setup prompt. When an original prompt is
    present, it is reframed as future-run context and embedded in a fenced
    block; when it is blank, the setup instruction is still kept.
    """
    if config_version_kind != "build_draft":
        if prompt is None:
            return None
        if not prompt.strip():
            return None
        return prompt
    return _wrap_build_draft_agent_soul_prompt(prompt)


class AgentBackendModelConfig(BaseModel):
    """API-side model/plugin selection before it is converted to Dify Agent layers."""

    plugin_id: str
    model_provider: str
    model: str
    model_settings: dict[str, JsonValue] = Field(default_factory=dict)
    context_window_tokens: int | None = Field(default=None, gt=0)
    supported_modalities: list[DifyModelModality] = Field(default_factory=list)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


# ``DifyPluginLLMLayerConfig.model_settings`` is pydantic_ai's ``ModelSettings``
# TypedDict (closed: unknown keys are rejected, explicit ``None`` values fail the
# per-field type checks). Agent Soul model settings carry a wider, nullable shape
# (``stop`` / ``response_format`` plus null-padded fields, plus arbitrary
# plugin-declared parameters such as Qwen's ``enable_thinking``), so the layer
# config only receives the keys the runtime contract accepts directly; anything
# else is forwarded through ``extra_body``, the TypedDict's own escape hatch for
# provider-specific parameters (see
# ``dify_agent.adapters.llm.model._map_model_settings_to_parameters``).
_AGENT_MODEL_SETTINGS_PASSTHROUGH_KEYS = (
    "temperature",
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    "max_tokens",
)
# response_format uses extra_body so both plugin strings and saved native objects reach the plugin unchanged.
_AGENT_MODEL_SETTINGS_KNOWN_KEYS = frozenset({*_AGENT_MODEL_SETTINGS_PASSTHROUGH_KEYS, "stop"})


def _agent_model_settings(settings: Mapping[str, JsonValue]) -> ModelSettings | None:
    result: ModelSettings = {}

    max_tokens = settings.get("max_tokens")
    if isinstance(max_tokens, int) and not isinstance(max_tokens, bool):
        result["max_tokens"] = max_tokens

    temperature = settings.get("temperature")
    if isinstance(temperature, (int, float)) and not isinstance(temperature, bool):
        result["temperature"] = temperature

    top_p = settings.get("top_p")
    if isinstance(top_p, (int, float)) and not isinstance(top_p, bool):
        result["top_p"] = top_p

    presence_penalty = settings.get("presence_penalty")
    if isinstance(presence_penalty, (int, float)) and not isinstance(presence_penalty, bool):
        result["presence_penalty"] = presence_penalty

    frequency_penalty = settings.get("frequency_penalty")
    if isinstance(frequency_penalty, (int, float)) and not isinstance(frequency_penalty, bool):
        result["frequency_penalty"] = frequency_penalty

    stop = settings.get("stop")
    if isinstance(stop, list):
        sequences = [item for item in stop if isinstance(item, str)]
        if sequences:
            result["stop_sequences"] = sequences

    extra_body: dict[str, JsonValue] = {
        key: value
        for key, value in settings.items()
        if key not in _AGENT_MODEL_SETTINGS_KNOWN_KEYS and value is not None
    }
    if extra_body:
        result["extra_body"] = extra_body

    return result or None


class AgentBackendOutputConfig(BaseModel):
    """API-side structured output declaration for the conventional output layer.

    The structured-output tool name is fixed to ``final_output`` inside
    ``dify_agent.layers.output`` so callers only control the JSON Schema plus
    optional description/strictness metadata.
    """

    json_schema: dict[str, JsonValue]
    description: str | None = None
    strict: bool | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class AgentBackendWorkflowNodeRunInput(BaseModel):
    """Inputs for one Agent backend attempt within a workflow node execution."""

    model: AgentBackendModelConfig
    execution_context: DifyExecutionContextLayerConfig
    backend_binding_ref: str = Field(min_length=1)
    workflow_node_job_prompt: str
    user_prompt: str
    user_images: list[DifyUserPromptImageConfig] = Field(default_factory=list)
    agent_soul_prompt: str | None = None
    agent_config_version_kind: AgentConfigVersionKind = "snapshot"
    idempotency_key: str | None = None
    output: AgentBackendOutputConfig | None = None
    tools: DifyPluginToolsLayerConfig | None = None
    core_tools: DifyCoreToolsLayerConfig | None = None
    knowledge: DifyKnowledgeBaseLayerConfig | None = None
    knowledge_fs: DifyKnowledgeFsLayerConfig | None = None
    config_layer_config: DifyConfigLayerConfig | None = None
    include_shell: bool = False
    shell_config: DifyShellLayerConfig | None = None
    session_snapshot: SessionSnapshot | None = None
    initial_tool_call_limits: dict[str, ToolCallLimitSnapshot] = Field(default_factory=dict)
    include_history: bool = True
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    @field_validator("workflow_node_job_prompt", "user_prompt")
    @classmethod
    def _reject_blank_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must not be blank")
        return value


class AgentBackendAgentAppRunInput(BaseModel):
    """Inputs to build one Agent App conversation-turn run request.

    Unlike the workflow-node input there is no workflow-node-job prompt and no
    previous-node context: the user prompt is the chat message, optionally
    prefixed with declared app inputs. Multi-turn continuity comes from
    ``session_snapshot`` + the history layer keyed by the conversation.
    """

    model: AgentBackendModelConfig
    execution_context: DifyExecutionContextLayerConfig
    backend_binding_ref: str = Field(min_length=1)
    user_prompt: str
    user_files: list[DifyUserPromptFileConfig] = Field(default_factory=list)
    agent_soul_prompt: str | None = None
    agent_config_version_kind: AgentConfigVersionKind = "snapshot"
    idempotency_key: str | None = None
    output: AgentBackendOutputConfig | None = None
    tools: DifyPluginToolsLayerConfig | None = None
    core_tools: DifyCoreToolsLayerConfig | None = None
    knowledge: DifyKnowledgeBaseLayerConfig | None = None
    knowledge_fs: DifyKnowledgeFsLayerConfig | None = None
    config_layer_config: DifyConfigLayerConfig | None = None
    include_shell: bool = False
    shell_config: DifyShellLayerConfig | None = None
    harness: AgentSoulHarnessConfig = Field(default_factory=AgentSoulHarnessConfig)
    session_snapshot: SessionSnapshot | None = None
    include_history: bool = True
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    @field_validator("user_prompt")
    @classmethod
    def _reject_blank_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must not be blank")
        return value


def _shell_layer_spec(shell_config: DifyShellLayerConfig | None) -> RunLayerSpec:
    resolved = shell_config or DifyShellLayerConfig()
    return RunLayerSpec(
        name=DIFY_SHELL_LAYER_ID,
        # Omit ``difyctl_token`` when unset so rolling upgrades remain compatible with
        # older ``dify-agent`` builds whose ``DifyShellLayerConfig(extra="forbid")``
        # would reject ``"difyctl_token": null`` with HTTP 422.
        config=resolved.model_dump(
            mode="json",
            exclude={"difyctl_token"} if resolved.difyctl_token is None else set(),
        ),
    )


class AgentBackendRunRequestBuilder:
    """Converts API product state into the public ``dify-agent`` run protocol."""

    def build_for_agent_app(self, run_input: AgentBackendAgentAppRunInput) -> CreateRunRequest:
        """Build an Agent App conversation-turn run request.

        Layer graph: optional Agent Soul system prompt → user prompt →
        execution context → optional shell / config / history
        (multi-turn) → LLM → read_media → optional plugin-direct tools / core-routed tools /
        knowledge search / structured output. Mirrors the
        workflow-node layer ordering minus the workflow-job / previous-node
        prompt.
        """
        layers: list[RunLayerSpec] = []
        # The minimal harness profile keeps the same capability layers as the
        # standard profile; it only changes shell/config instruction exposure,
        # compaction, and the per-turn receipt.
        minimal = run_input.harness.profile is AgentHarnessProfile.MINIMAL
        agent_soul_prompt = _agent_soul_prompt_for_layer(
            run_input.agent_soul_prompt,
            config_version_kind=run_input.agent_config_version_kind,
        )
        if agent_soul_prompt:
            layers.append(
                RunLayerSpec(
                    name=AGENT_SOUL_PROMPT_LAYER_ID,
                    config=(PromptConfig(prefix=agent_soul_prompt)).model_dump(mode="json"),
                )
            )

        layers.extend(
            [
                RunLayerSpec(
                    name=AGENT_APP_USER_PROMPT_LAYER_ID,
                    config=(
                        DifyUserPromptLayerConfig(text=run_input.user_prompt, files=run_input.user_files)
                    ).model_dump(mode="json"),
                ),
                RunLayerSpec(
                    name=DIFY_EXECUTION_CONTEXT_LAYER_ID,
                    config=run_input.execution_context.model_dump(
                        mode="json", exclude={"tracing"} if run_input.execution_context.tracing is None else set()
                    ),
                ),
            ]
        )

        shell_config = run_input.shell_config or DifyShellLayerConfig()
        config_layer_config = run_input.config_layer_config
        if minimal:
            # Minimal harness: single shell tool without the tool guide; the
            # config layer keeps only its manifest, no CLI help or skill tool.
            shell_config = shell_config.model_copy(update={"expose_shell_run_only": True})
            if config_layer_config is not None:
                config_layer_config = config_layer_config.model_copy(update={"expose_cli_help": False})

        include_shell = run_input.include_shell or config_layer_config is not None
        if include_shell:
            layers.extend(
                [
                    RunLayerSpec(
                        name=DIFY_RUNTIME_LAYER_ID,
                        config=(DifyRuntimeLayerConfig(backend_binding_ref=run_input.backend_binding_ref)).model_dump(
                            mode="json"
                        ),
                    ),
                    # Sandboxed bash workspace (dify.shell). It enters before config so
                    # eager pulls materialize content in the same filesystem used by model commands.
                    _shell_layer_spec(shell_config),
                ]
            )

        if config_layer_config is not None:
            layers.append(
                RunLayerSpec(
                    name=DIFY_CONFIG_LAYER_ID,
                    config=config_layer_config.model_dump(mode="json"),
                )
            )

        if run_input.include_history:
            layers.append(
                RunLayerSpec(
                    name=DIFY_AGENT_HISTORY_LAYER_ID,
                )
            )

        if minimal and include_shell:
            layers.append(
                RunLayerSpec(
                    name=DIFY_TRANSCRIPT_LAYER_ID,
                    config=DifyTranscriptLayerConfig(shell=DIFY_SHELL_LAYER_ID).model_dump(mode="json"),
                )
            )

        layers.extend(
            [
                RunLayerSpec(
                    name=DIFY_AGENT_MODEL_LAYER_ID,
                    config=DifyPluginLLMLayerConfig(
                        plugin_id=run_input.model.plugin_id,
                        model_provider=run_input.model.model_provider,
                        model=run_input.model.model,
                        model_settings=_agent_model_settings(run_input.model.model_settings),
                        context_window_tokens=run_input.model.context_window_tokens,
                        # The minimal harness owns compaction itself (warn at 90%,
                        # then hard-truncate), so it never runs the auto compactor.
                        # Derive it here too so legacy souls saved as {profile: minimal}
                        # without an explicit compaction value still get the fallback.
                        compaction=(
                            AgentHarnessCompactionMode.OFF.value if minimal else run_input.harness.compaction.value
                        ),
                        enable_receipt=minimal,
                        supported_modalities=run_input.model.supported_modalities,
                    ).model_dump(mode="json"),
                ),
            ]
        )

        layers.append(
            RunLayerSpec(
                name=DIFY_READ_MEDIA_LAYER_ID,
                config=DifyReadMediaLayerConfig(shell=DIFY_SHELL_LAYER_ID if include_shell else None).model_dump(
                    mode="json"
                ),
            )
        )

        if run_input.tools is not None and run_input.tools.tools:
            layers.append(
                RunLayerSpec(
                    name=DIFY_PLUGIN_TOOLS_LAYER_ID,
                    config=(
                        run_input.tools.model_copy(update={"shell": DIFY_SHELL_LAYER_ID if include_shell else None})
                    ).model_dump(mode="json"),
                )
            )

        if run_input.core_tools is not None and run_input.core_tools.tools:
            layers.append(
                RunLayerSpec(
                    name=DIFY_CORE_TOOLS_LAYER_ID,
                    config=(run_input.core_tools).model_dump(mode="json"),
                )
            )

        if run_input.knowledge_fs is not None:
            layers.append(_knowledge_fs_spec(run_input))
        if run_input.knowledge is not None and run_input.knowledge.sets:
            layers.append(
                RunLayerSpec(
                    name=DIFY_KNOWLEDGE_BASE_LAYER_ID,
                    config=(run_input.knowledge).model_dump(mode="json"),
                )
            )

        if run_input.output is not None:
            layers.append(
                RunLayerSpec(
                    name=DIFY_AGENT_OUTPUT_LAYER_ID,
                    config=(
                        DifyOutputLayerConfig(
                            json_schema=run_input.output.json_schema,
                            description=run_input.output.description,
                            strict=run_input.output.strict,
                        )
                    ).model_dump(mode="json"),
                )
            )

        return CreateRunRequest(
            composition=RunComposition(layers=layers),
            idempotency_key=run_input.idempotency_key,
            metadata=run_input.metadata,
            session_snapshot=run_input.session_snapshot,
        )

    def build_for_workflow_node(self, run_input: AgentBackendWorkflowNodeRunInput) -> CreateRunRequest:
        """Build a workflow Agent Node run request without defining another wire schema.

        Layer graph mirrors the workflow surface: prompts → execution context →
        optional shell / config / history → LLM → read_media → optional
        plugin-direct tools / core-routed tools / knowledge search /
        structured output.
        """
        layers: list[RunLayerSpec] = []
        agent_soul_prompt = _agent_soul_prompt_for_layer(
            run_input.agent_soul_prompt,
            config_version_kind=run_input.agent_config_version_kind,
        )
        if agent_soul_prompt:
            layers.append(
                RunLayerSpec(
                    name=AGENT_SOUL_PROMPT_LAYER_ID,
                    config=(PromptConfig(prefix=agent_soul_prompt)).model_dump(mode="json"),
                )
            )

        layers.extend(
            [
                RunLayerSpec(
                    name=WORKFLOW_NODE_JOB_PROMPT_LAYER_ID,
                    config=(PromptConfig(user=run_input.workflow_node_job_prompt)).model_dump(mode="json"),
                ),
                RunLayerSpec(
                    name="user_prompt" if run_input.user_images else WORKFLOW_USER_PROMPT_LAYER_ID,
                    config=(
                        DifyUserPromptLayerConfig(text=run_input.user_prompt, files=run_input.user_images).model_dump(
                            mode="json"
                        )
                        if run_input.user_images
                        else PromptConfig(user=run_input.user_prompt).model_dump(mode="json")
                    ),
                ),
                RunLayerSpec(
                    name=DIFY_EXECUTION_CONTEXT_LAYER_ID,
                    config=run_input.execution_context.model_dump(
                        mode="json", exclude={"tracing"} if run_input.execution_context.tracing is None else set()
                    ),
                ),
            ]
        )

        include_shell = run_input.include_shell or run_input.config_layer_config is not None
        if include_shell:
            layers.extend(
                [
                    RunLayerSpec(
                        name=DIFY_RUNTIME_LAYER_ID,
                        config=(DifyRuntimeLayerConfig(backend_binding_ref=run_input.backend_binding_ref)).model_dump(
                            mode="json"
                        ),
                    ),
                    # Sandboxed bash workspace (dify.shell). It enters before config so
                    # eager pulls materialize content in the same filesystem used by model commands.
                    _shell_layer_spec(run_input.shell_config),
                ]
            )

        if run_input.config_layer_config is not None:
            layers.append(
                RunLayerSpec(
                    name=DIFY_CONFIG_LAYER_ID,
                    config=(run_input.config_layer_config).model_dump(mode="json"),
                )
            )

        if run_input.include_history:
            layers.append(
                RunLayerSpec(
                    name=DIFY_AGENT_HISTORY_LAYER_ID,
                )
            )

        layers.extend(
            [
                RunLayerSpec(
                    name=DIFY_AGENT_MODEL_LAYER_ID,
                    config=(
                        DifyPluginLLMLayerConfig(
                            plugin_id=run_input.model.plugin_id,
                            model_provider=run_input.model.model_provider,
                            model=run_input.model.model,
                            model_settings=_agent_model_settings(run_input.model.model_settings),
                            context_window_tokens=run_input.model.context_window_tokens,
                            supported_modalities=run_input.model.supported_modalities,
                        )
                    ).model_dump(mode="json"),
                ),
                RunLayerSpec(
                    name=DIFY_READ_MEDIA_LAYER_ID,
                    config=DifyReadMediaLayerConfig(shell=DIFY_SHELL_LAYER_ID if include_shell else None).model_dump(
                        mode="json"
                    ),
                ),
            ]
        )

        if run_input.tools is not None and run_input.tools.tools:
            layers.append(
                RunLayerSpec(
                    name=DIFY_PLUGIN_TOOLS_LAYER_ID,
                    config=(
                        run_input.tools.model_copy(update={"shell": DIFY_SHELL_LAYER_ID if include_shell else None})
                    ).model_dump(mode="json"),
                )
            )

        if run_input.core_tools is not None and run_input.core_tools.tools:
            layers.append(
                RunLayerSpec(
                    name=DIFY_CORE_TOOLS_LAYER_ID,
                    config=(run_input.core_tools).model_dump(mode="json"),
                )
            )

        if run_input.knowledge_fs is not None:
            layers.append(_knowledge_fs_spec(run_input))
        if run_input.knowledge is not None and run_input.knowledge.sets:
            layers.append(
                RunLayerSpec(
                    name=DIFY_KNOWLEDGE_BASE_LAYER_ID,
                    config=(run_input.knowledge).model_dump(mode="json"),
                )
            )

        if run_input.output is not None:
            layers.append(
                RunLayerSpec(
                    name=DIFY_AGENT_OUTPUT_LAYER_ID,
                    config=(
                        DifyOutputLayerConfig(
                            json_schema=run_input.output.json_schema,
                            description=run_input.output.description,
                            strict=run_input.output.strict,
                        )
                    ).model_dump(mode="json"),
                )
            )

        return CreateRunRequest(
            composition=RunComposition(layers=layers),
            idempotency_key=run_input.idempotency_key,
            metadata=run_input.metadata,
            session_snapshot=run_input.session_snapshot,
            initial_tool_call_limits=run_input.initial_tool_call_limits,
        )


_SENSITIVE_KEY_PARTS = ("secret", "credential", "token", "password", "api_key", "base64_data")


def _redact_shell_env_entries(entries: object) -> None:
    if not isinstance(entries, list):
        return
    for entry in entries:
        if isinstance(entry, dict) and "value" in entry:
            entry["value"] = "[REDACTED]"


def _redact_shell_config_env(config: dict[object, object]) -> None:
    # Inline secret_refs are forwarded as plain DifyShellEnvVarConfig(name, value)
    # entries without a secret marker, so mask every shell env value fail-closed
    # while keeping `name` visible for diagnostics.
    _redact_shell_env_entries(config.get("env"))
    cli_tools = config.get("cli_tools")
    if isinstance(cli_tools, list):
        for tool in cli_tools:
            if isinstance(tool, dict):
                _redact_shell_env_entries(tool.get("env"))


def redact_for_agent_backend_log(value: object) -> object:
    """Return a JSON-like copy with sensitive fields redacted for logs and tests.

    Recursively normalizes Pydantic models to JSON-like containers without mutating
    the input and replaces the following with ``"[REDACTED]"``:
    - keys matching ``_SENSITIVE_KEY_PARTS`` (credentials, tokens, secrets, base64 data)
    - ``url`` fields on multimodal image entries
    - non-null ``tracing`` payloads
    - ``value`` fields of shell layer ``env`` and ``cli_tools[*].env`` entries

    Inline shell ``secret_refs`` are forwarded as plain ``DifyShellEnvVarConfig(name, value)``
    entries without a secret marker, so all shell ``env`` values are masked fail-closed
    while preserving ``name`` for diagnostic visibility.
    """
    if isinstance(value, BaseModel):
        return redact_for_agent_backend_log(value.model_dump(mode="json", warnings=False))
    if isinstance(value, dict):
        redacted: dict[object, object] = {}
        is_multimodal_file = value.get("type") == "image" and "filename" in value and "mime_type" in value
        is_shell_layer = value.get("name") == DIFY_SHELL_LAYER_ID
        for key, item in value.items():
            key_text = str(key).lower()
            if (
                any(part in key_text for part in _SENSITIVE_KEY_PARTS)
                or (is_multimodal_file and key_text == "url")
                or (key_text == "tracing" and item is not None)
            ):
                redacted[key] = "[REDACTED]"
            else:
                redacted_item = redact_for_agent_backend_log(item)
                if is_shell_layer and key_text == "config" and isinstance(redacted_item, dict):
                    _redact_shell_config_env(redacted_item)
                redacted[key] = redacted_item
        return redacted
    if isinstance(value, list):
        return [redact_for_agent_backend_log(item) for item in value]
    return value
