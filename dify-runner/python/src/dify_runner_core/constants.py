"""Shared runtime/runner constants and enums. Reuses Graphon enums; no API imports."""

from __future__ import annotations

from enum import StrEnum

from graphon.enums import BuiltinNodeTypes
from graphon.variables.input_entities import VariableEntityType

# Graph & DSL structural markers
CUSTOM_NOTE_NODE_TYPE = "custom-note"
DEFAULT_ENVIRONMENT_ID = "default"
ENV_VARIABLE_NAMESPACE = "env"
KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE = "knowledge-retrieval-v2"
AGENT_V2_EDITOR_NODE_TYPE = "agent-v2"
AGENT_LOOP_NODE_TYPE = "agent-loop"
AGENT_LOOP_START_NODE_TYPE = "agent-loop-start"
AGENT_LOOP_END_NODE_TYPE = "agent-loop-end"
INTENT_EXECUTOR_NODE_TYPE = "intent-executor"

# Reserved variable keys scoped under an enclosing AgentLoop node ID.
AGENT_CONTEXT_VAR_KEY = "__agent_context__"
AGENT_TOOLSET_VAR_KEY = "__agent_toolset__"
AGENT_LOOP_OWNER_VAR_KEY = "__agent_loop_id__"
AGENT_SANDBOX_PROVIDER_ID = "agent_loop_sandbox"

# gRPC transport metadata headers & values
INNER_API_KEY_HEADER = "x-inner-api-key"
EVENT_FORMAT_HEADER = "x-dify-event-format"
EVENT_FORMAT_TYPED = "typed"


class RuntimeExecutionMode(StrEnum):
    NORMAL = "normal"
    DRAFT = "draft"
    RESUME = "resume"
    SINGLE_STEP = "single_step"
    SINGLE_ITERATION = "single_iteration"
    SINGLE_LOOP = "single_loop"


SINGLE_CONTAINER_EXECUTION_MODES: frozenset[str] = frozenset(
    {
        RuntimeExecutionMode.SINGLE_ITERATION,
        RuntimeExecutionMode.SINGLE_LOOP,
    }
)


class RunnerInvokeFrom(StrEnum):
    SERVICE_API = "service-api"
    WEB_APP = "web-app"
    EXPLORE = "explore"
    OPENAPI = "openapi"
    DEBUGGER = "debugger"
    TRIGGER = "trigger"
    PLUGIN = "plugin"
    WORKFLOW_TOOL = "workflow-tool"
    PIPELINE = "pipeline"
    PREVIEW = "preview"
    FREE_NODE = "free-node"


PUBLISHED_INVOKE_FROM: frozenset[str] = frozenset(
    {
        RunnerInvokeFrom.SERVICE_API,
        RunnerInvokeFrom.WEB_APP,
        RunnerInvokeFrom.EXPLORE,
        RunnerInvokeFrom.OPENAPI,
        RunnerInvokeFrom.PLUGIN,
        RunnerInvokeFrom.WORKFLOW_TOOL,
    }
)


class PauseType(StrEnum):
    SCHEDULED_PAUSE = "scheduled_pause"
    HITL_REQUIRED = "hitl_required"


class ToolProviderKind(StrEnum):
    BUILTIN = "builtin"
    PLUGIN = "plugin"
    API = "api"
    MCP = "mcp"
    WORKFLOW = "workflow"
    SANDBOX = "sandbox"


EXTERNAL_TOOL_PROVIDER_TYPES: frozenset[str] = frozenset(
    {
        ToolProviderKind.BUILTIN,
        ToolProviderKind.PLUGIN,
        ToolProviderKind.API,
        ToolProviderKind.MCP,
        ToolProviderKind.SANDBOX,
    }
)
ALL_TOOL_PROVIDER_TYPES: frozenset[str] = EXTERNAL_TOOL_PROVIDER_TYPES | {
    ToolProviderKind.WORKFLOW
}


class CredentialSource(StrEnum):
    WORKSPACE = "workspace"
    END_USER = "end_user"
    REUSE_NODE = "reuse_node"


class HttpAuthMode(StrEnum):
    NO_AUTH = "no-auth"
    API_KEY = "api-key"


class HttpApiKeyAuthType(StrEnum):
    BEARER = "bearer"
    BASIC = "basic"
    CUSTOM = "custom"


class EnvVarValueType(StrEnum):
    LLM = "llm"


class RetrievalMode(StrEnum):
    MULTIPLE = "multiple"
    SINGLE = "single"


class MetadataFilteringMode(StrEnum):
    DISABLED = "disabled"
    AUTOMATIC = "automatic"
    MANUAL = "manual"


class WorkflowEventName(StrEnum):
    """Canonical event names on ApplicationEvent.event_type / wire protocol."""

    PING = "ping"
    ERROR = "error"
    MESSAGE = "message"
    MESSAGE_END = "message_end"
    MESSAGE_REPLACE = "message_replace"
    MESSAGE_FILE = "message_file"
    AGENT_MESSAGE = "agent_message"
    AGENT_THOUGHT = "agent_thought"
    TTS_MESSAGE = "tts_message"
    TTS_MESSAGE_END = "tts_message_end"
    WORKFLOW_STARTED = "workflow_started"
    WORKFLOW_PAUSED = "workflow_paused"
    WORKFLOW_FINISHED = "workflow_finished"
    WORKFLOW_FAILED = "workflow_failed"
    WORKFLOW_STOPPED = "workflow_stopped"
    NODE_STARTED = "node_started"
    NODE_FINISHED = "node_finished"
    NODE_FAILED = "node_failed"
    NODE_RETRY = "node_retry"
    ITERATION_STARTED = "iteration_started"
    ITERATION_NEXT = "iteration_next"
    ITERATION_COMPLETED = "iteration_completed"
    LOOP_STARTED = "loop_started"
    LOOP_NEXT = "loop_next"
    LOOP_COMPLETED = "loop_completed"
    TEXT_CHUNK = "text_chunk"
    TEXT_REPLACE = "text_replace"
    REASONING_CHUNK = "reasoning_chunk"
    HUMAN_INPUT_REQUIRED = "human_input_required"
    HUMAN_INPUT_FORM_FILLED = "human_input_form_filled"
    HUMAN_INPUT_FORM_TIMEOUT = "human_input_form_timeout"
    AGENT_LOG = "agent_log"


MODEL_NODE_TYPES: frozenset[str] = frozenset(
    {
        BuiltinNodeTypes.LLM,
        BuiltinNodeTypes.QUESTION_CLASSIFIER,
        BuiltinNodeTypes.PARAMETER_EXTRACTOR,
    }
)

TEXT_INPUT_VARIABLE_TYPES: frozenset[str] = frozenset(
    {
        VariableEntityType.TEXT_INPUT,
        VariableEntityType.PARAGRAPH,
    }
)

SCALAR_START_VARIABLE_TYPES: frozenset[str] = frozenset(
    {
        VariableEntityType.TEXT_INPUT,
        VariableEntityType.PARAGRAPH,
        VariableEntityType.NUMBER,
        VariableEntityType.SELECT,
        VariableEntityType.CHECKBOX,
        *(
            (VariableEntityType.JSON_OBJECT,)
            if hasattr(VariableEntityType, "JSON_OBJECT")
            else ()
        ),
    }
)

FILE_START_VARIABLE_TYPES: frozenset[str] = frozenset(
    {
        VariableEntityType.FILE,
        VariableEntityType.FILE_LIST,
    }
)
