"""Internal gRPC transport. The service key admits callers; database checks scope each operation."""

import hashlib
import hmac
import json
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Literal, override
from urllib.parse import urlsplit
from uuid import UUID

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from dify_runner_core.constants import (
    AGENT_V2_EDITOR_NODE_TYPE,
    DEFAULT_ENVIRONMENT_ID,
    INNER_API_KEY_HEADER,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    PUBLISHED_INVOKE_FROM,
    SINGLE_CONTAINER_EXECUTION_MODES,
    EnvVarValueType,
    PauseType,
    RunnerInvokeFrom,
    RuntimeExecutionMode,
)
from pydantic import BaseModel, Field, JsonValue, TypeAdapter

from libs.kms import JWKSRunTokenVerifier, RunTokenVerificationError
from services.app_runtime import (
    AgentNodeEventData,
    ChatModel,
    CountTokensFn,
    ExecuteCode,
    HttpProxy,
    HttpProxyRequestData,
    ListMetadataFieldsFn,
    LoadAttachmentsFn,
    Message,
    MissingPublicationError,
    ModelChunkData,
    ModerateInputFn,
    ModerateOutputFn,
    NodeResult,
    OnNewConversationFn,
    OnRunFinishedFn,
    Publication,
    ReadRemoteUrlFn,
    ReadStorage,
    RenderTemplate,
    Result,
    RetrieveKnowledge,
    RetrieveKnowledgeV2Fn,
    Revision,
    Run,
    RunConflictError,
    RunEnvData,
    RunnerOwner,
    RuntimeExecutionError,
    RuntimePolicy,
    StreamAgentNodeFn,
    StreamModel,
    StreamTool,
    Terminal,
    ToolOutputEvent,
    UnsupportedWorkflowError,
    Upload,
    UsageSummary,
    WriteToolFileFn,
    code_node_spec,
    expand_secret_handles,
    expand_secret_handles_in_json,
    http_node_spec,
    is_supported_agent_node,
    redact_secrets_in_json_to_handles,
    redact_secrets_to_handles,
    resolve_http_auth_header,
    scrub_secrets,
    secret_handle,
    selected_model,
    template_node_spec,
)


def _bundle(revision: Revision, publication: Publication) -> bytes:
    """Encode the same admitted snapshot deterministically for cache fetch and run authorization."""
    return rt.RevisionBundle(
        revision_id=revision.revision_id,
        dsl=publication.dsl,
        workflow_tools={
            provider: rt.WorkflowTemplate(app_id=t.app_id, workflow_id=t.workflow_id, version=t.version, dsl=t.dsl)
            for provider, t in publication.tools.items()
        },
    ).SerializeToString(deterministic=True)


class _Scope(BaseModel):
    tenant_id: UUID
    app_id: UUID
    environment_id: Literal["default"]
    revision_id: UUID
    generation: int = Field(ge=0, le=2**63 - 1, strict=True)

    def revision(self) -> Revision:
        """Normalize validated identifiers to the database representation."""
        return Revision(str(self.tenant_id), str(self.app_id), str(self.revision_id), self.generation)


_object = TypeAdapter(dict[str, JsonValue])


class _DeniedError(Exception):
    """The caller did not supply exactly one matching key."""


@contextmanager
def _boundary(context: grpc.ServicerContext) -> Generator[None]:
    """Translate expected failures without exposing claims, SQL statements or user inputs."""
    try:
        yield
    except _DeniedError:
        context.abort(grpc.StatusCode.UNAUTHENTICATED, "Unauthenticated runtime caller")
    except MissingPublicationError as error:
        context.abort(grpc.StatusCode.NOT_FOUND, str(error))
    except RunConflictError as error:
        context.abort(grpc.StatusCode.ALREADY_EXISTS, str(error))
    except UnsupportedWorkflowError as error:
        context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(error))
    except RuntimeExecutionError as error:
        context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(error))
    except (ValueError, TypeError):
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid runtime payload")
    except Exception:
        context.abort(grpc.StatusCode.INTERNAL, "Runtime operation failed")


def _json_object(raw: bytes) -> str:
    """Reject malformed/non-object payloads and canonicalize terminal retries."""
    return json.dumps(_object.validate_json(raw or b"{}"), sort_keys=True, allow_nan=False)


def _runner_owner(raw: rt.RunnerOwner | None) -> RunnerOwner | None:
    """Validate optional runner ownership metadata without trusting malformed endpoints or negative epochs."""
    if raw is None or (not raw.runner_id and not raw.endpoint and not raw.runner_epoch):
        return None
    if len(raw.runner_id) > 255 or len(raw.endpoint) > 255 or not 0 <= raw.runner_epoch < 2**63:
        raise ValueError("Invalid runner ownership metadata")
    if raw.endpoint:
        address = urlsplit("//" + raw.endpoint)
        if not address.hostname or not address.port or address.netloc != raw.endpoint or "@" in raw.endpoint:
            raise ValueError("Invalid runner endpoint")
    return RunnerOwner(
        runner_id=raw.runner_id,
        endpoint=raw.endpoint,
        runner_epoch=raw.runner_epoch,
        timeout_seconds=raw.timeout_seconds,
    )


if TYPE_CHECKING:
    from repositories.app_runtime.agent_contexts import SQLAgentContextStore
    from repositories.app_runtime.pauses import SQLWorkflowPauseStore
    from repositories.app_runtime.publications import SQLWorkflowPublicationStore
    from repositories.app_runtime.runs import SQLWorkflowRunStore
    from repositories.conversation_variable_repository import ConversationVariableRepository
    from repositories.file.file_grant_repository import FileGrantRepository
    from repositories.message_repository import MessageRepository
    from repositories.sqlalchemy_api_workflow_node_execution_repository import (
        DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
    )
    from repositories.workflow.draft_variable_repository import SQLAlchemyDraftVariableRepository


class RuntimeHost(
    rpc.RuntimeDiscoveryServiceServicer,
    rpc.RevisionServiceServicer,
    rpc.ExecutionStateServiceServicer,
    rpc.PauseServiceServicer,
    rpc.ModelServiceServicer,
    rpc.KnowledgeServiceServicer,
    rpc.ToolAndComputeServiceServicer,
):
    def __init__(
        self,
        key: str,
        stream_model: StreamModel,
        read_storage: ReadStorage,
        max_depth: int,
        stream_tool: StreamTool | None,
        retrieve: RetrieveKnowledge | None,
        allow_approval: bool,
        *,
        runs: "SQLWorkflowRunStore",
        publications: "SQLWorkflowPublicationStore",
        files: "FileGrantRepository",
        drafts: "SQLAlchemyDraftVariableRepository",
        messages: "MessageRepository",
        variables: "ConversationVariableRepository",
        policy: RuntimePolicy,
        nodes: "DifyAPISQLAlchemyWorkflowNodeExecutionRepository",
        pauses: "SQLWorkflowPauseStore",
        execute_code: ExecuteCode | None = None,
        render_template: RenderTemplate | None = None,
        http_proxy: HttpProxy | None = None,
        count_tokens: CountTokensFn | None = None,
        moderate_input: ModerateInputFn | None = None,
        moderate_output: ModerateOutputFn | None = None,
        list_metadata_fields: ListMetadataFieldsFn | None = None,
        load_attachments: LoadAttachmentsFn | None = None,
        write_tool_file: WriteToolFileFn | None = None,
        read_remote_url: ReadRemoteUrlFn | None = None,
        on_new_conversation: OnNewConversationFn | None = None,
        on_run_finished: OnRunFinishedFn | None = None,
        retrieve_v2: RetrieveKnowledgeV2Fn | None = None,
        stream_agent_node: StreamAgentNodeFn | None = None,
        evaluation_cancelled: Callable[[str], bool] | None = None,
        pipeline_handler: Callable[[Run, str, str, dict], Iterator[bytes]] | None = None,
        agent_contexts: "SQLAgentContextStore | None" = None,
        run_token_verifier: JWKSRunTokenVerifier | None = None,
        auth_mode: Literal["legacy", "dual", "enforce"] | None = None,
    ) -> None:
        """Fail closed on a missing key or characters invalid for gRPC metadata."""
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("INNER_API_KEY must be nonempty printable ASCII without whitespace")
        resolved_mode: Literal["legacy", "dual", "enforce"] = (
            auth_mode if auth_mode is not None else ("enforce" if run_token_verifier is not None else "legacy")
        )
        if resolved_mode == "enforce" and run_token_verifier is None:
            raise ValueError("KMS run_token_verifier is required when auth_mode is enforce")
        self._runs = runs
        self._publications = publications
        self._files = files
        self._drafts = drafts
        self._messages = messages
        self._variables = variables
        self._policy = policy
        self._nodes = nodes
        self._pauses = pauses
        self._key = key
        self._run_token_verifier = run_token_verifier
        self._auth_mode = resolved_mode
        self._stream_model = stream_model
        self._stream_tool = stream_tool
        self._retrieve = retrieve
        self._retrieve_v2 = retrieve_v2
        self._stream_agent_node = stream_agent_node
        self._evaluation_cancelled = evaluation_cancelled
        self._pipeline_handler = pipeline_handler
        self._agent_contexts = agent_contexts
        self._allow_approval = allow_approval
        self._execute_code = execute_code
        self._render_template = render_template
        self._http_proxy = http_proxy
        self._count_tokens = count_tokens
        self._moderate_input = moderate_input
        self._moderate_output = moderate_output
        self._list_metadata_fields = list_metadata_fields
        self._load_attachments = load_attachments
        self._write_tool_file = write_tool_file
        self._read_remote_url = read_remote_url
        self._on_new_conversation = on_new_conversation
        self._on_run_finished = on_run_finished
        self._read_storage = read_storage
        self._max_depth = max_depth

    def _uploads(self, run: Run, task_id: str, ids: list[str], path: tuple[str, ...], node_id: str) -> list[Upload]:
        """Only a scoped Runner extractor may request an upload grant."""
        if (
            task_id
            or not node_id
            or len(ids) != 1
            or len(path) > min(32, self._max_depth)
            or any(not part or len(part) > 255 for part in (*path, node_id))
        ):
            raise ValueError("Invalid extractor scope")
        return [self._files.extractor_file(run, path, node_id, str(UUID(ids[0])), policy=self._policy)]

    @override
    def AuthorizeFiles(self, request: rt.AuthorizeFilesRequest, context: grpc.ServicerContext) -> rt.RunFileContext:
        """Validate the entire set and return sizes only. No storage identifiers leave the host."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            files = self._uploads(
                run, request.local_task_id, list(request.file_ids), tuple(request.workflow_tool_path), request.node_id
            )
            return rt.RunFileContext(
                grants=[
                    rt.FileGrant(
                        file_id=f.file_id,
                        size_bytes=f.size,
                        filename=f.filename,
                        mime_type=f.mime_type,
                        extension=f.extension,
                    )
                    for f in files
                ]
            )

    @override
    def ReadFileStream(self, request: rt.ReadFileRequest, context: grpc.ServicerContext) -> Iterator[rt.FileChunk]:
        """Recheck ownership per read and bound bytes to the admitted size. Abort incomplete reads."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if (
                request.transfer_method
                and not request.local_task_id
                and not request.node_id
                and not request.workflow_tool_path
            ):
                max_bytes = 32 << 20
                if request.transfer_method == "remote_url":
                    if not request.remote_url or len(request.remote_url) > 8192:
                        raise ValueError("Invalid remote_url")
                    self._files.runtime_file(
                        run,
                        "",
                        transfer_method="remote_url",
                        remote_url=request.remote_url,
                        policy=self._policy,
                    )
                    if self._read_remote_url is None:
                        raise UnsupportedWorkflowError("Remote URL file reads disabled")
                    sent = 0
                    for block in self._read_remote_url(run, request.remote_url):
                        sent += len(block)
                        if sent > max_bytes:
                            raise UnsupportedWorkflowError("Remote file too large")
                        for offset in range(0, len(block), 65536):
                            if not context.is_active():
                                return
                            yield rt.FileChunk(data=block[offset : offset + 65536])
                    return
                if request.transfer_method not in ("local_file", "tool_file"):
                    raise ValueError("Unsupported file transfer_method")
                upload = self._files.runtime_file(
                    run,
                    str(UUID(request.file_id)),
                    transfer_method=request.transfer_method,
                    policy=self._policy,
                )
                expected = upload.size
                sent = 0
                for block in self._read_storage(upload.key):
                    sent += len(block)
                    if sent > max_bytes or (expected >= 0 and sent > expected):
                        raise ValueError("Unexpected file size")
                    for offset in range(0, len(block), 65536):
                        if not context.is_active():
                            return
                        yield rt.FileChunk(data=block[offset : offset + 65536])
                if expected >= 0 and sent != expected:
                    raise ValueError("Incomplete file")
                return

            (upload,) = self._uploads(
                run, request.local_task_id, [request.file_id], tuple(request.workflow_tool_path), request.node_id
            )
            remaining = upload.size
            for block in self._read_storage(upload.key):
                remaining -= len(block)
                if remaining < 0:
                    raise ValueError("Unexpected file size")
                for offset in range(0, len(block), 65536):
                    if not context.is_active():
                        return
                    yield rt.FileChunk(data=block[offset : offset + 65536])
            if remaining:
                raise ValueError("Incomplete file")

    def _save_nodes(self, run: Run, entries: list[rt.NodeExecution]) -> rt.Empty:
        """Validate batch size and optional bounded execution details before opening a write transaction."""
        if not 1 <= len(entries) <= 128:
            raise ValueError("Invalid node batch")
        allowed_detail_keys = frozenset(
            {"inputs", "outputs", "process_data", "execution_metadata", "elapsed_time", "error"}
        )
        parsed: list[NodeResult] = []
        for entry in entries:
            detail: dict[str, JsonValue] | None = None
            if entry.detail_json:
                if len(entry.detail_json) > 262144:
                    raise ValueError("Node detail payload too large")
                raw_detail = _object.validate_json(entry.detail_json)
                if not raw_detail.keys() <= allowed_detail_keys:
                    raise ValueError("Invalid node detail keys")
                detail = raw_detail
            node = NodeResult.model_validate(entry, from_attributes=True)
            if detail is not None:
                node = node.model_copy(update={"detail": detail})
            parsed.append(node)
        self._nodes.save_nodes(run, parsed, policy=self._policy)
        return rt.Empty()

    @override
    def SaveNodeExecution(self, request: rt.SaveNodeExecutionRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Save one terminal result for an active standalone run."""
        with _boundary(context):
            return self._save_nodes(self._run(context, request.run_id, request.identity), [request.execution])

    @override
    def BatchSaveNodeExecutions(
        self, request: rt.BatchSaveNodeExecutionsRequest, context: grpc.ServicerContext
    ) -> rt.Empty:
        """Save one atomic batch under a single authenticated run."""
        with _boundary(context):
            return self._save_nodes(self._run(context, request.run_id, request.identity), list(request.executions))

    @override
    def LoadNodeExecutions(
        self, request: rt.LoadNodeExecutionsRequest, context: grpc.ServicerContext
    ) -> rt.NodeExecutionList:
        """Return a bounded page ordered by start index, without node inputs or outputs."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            after = int(request.page_token or "0")
            size = request.page_size or 64
            if size > 128 or not 0 <= after < 2**31:
                raise ValueError("Invalid page")
            rows = self._nodes.load_nodes(run, after, size + 1)
            return rt.NodeExecutionList(
                executions=[rt.NodeExecution(**n.model_dump()) for n in rows[:size]],
                next_page_token=str(rows[size - 1].index) if len(rows) > size else "",
            )

    def _secret_maps(self, run: Run, run_env: RunEnvData) -> tuple[dict[str, str], dict[str, str], list[str]]:
        """Derive per-run handle->plaintext, plaintext->handle, and plaintext list strictly inside the host."""
        if not run_env.secret_env:
            return {}, {}, []
        handle_to_plain = {
            secret_handle(self._key, run.run_id, name): val for name, val in run_env.secret_env.items() if val
        }
        plain_to_handle = {val: h for h, val in handle_to_plain.items()}
        return handle_to_plain, plain_to_handle, list(plain_to_handle.keys())

    @override
    def InvokeModelStream(
        self, request: rt.InvokeModelRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.ModelChunk]:
        """Admit text prompts only for the pinned model of an active node."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if request.local_task_id:
                raise UnsupportedWorkflowError("Local model invocation is retired")
            path = tuple(request.workflow_tool_path)
            if len(path) > min(32, self._max_depth) or any(not node or len(node) > 256 for node in path):
                raise ValueError("Invalid Workflow Tool path")
            graph = self._publications.active_graph(run, tool_path=path)
            run_env = self._runs.active_run_env(run)
            model = selected_model(graph, request.node_id, llm_env_vars=run_env.llm_vars)
            if request.model != rt.ModelRef(provider=model.provider, model=model.name, model_type=EnvVarValueType.LLM):
                raise UnsupportedWorkflowError("Model configuration mismatch")
            if request.parameters_json:
                if len(request.parameters_json) > 1 << 20:
                    raise ValueError("Model parameters too large")
                runtime_options = _object.validate_json(request.parameters_json)
                allowed_option_keys = frozenset(
                    {
                        "model_parameters",
                        "stop",
                        "tools",
                        "json_schema",
                        "tool_choice",
                        "parallel_tool_calls",
                        "prompt_cache_key",
                    }
                )
                if not runtime_options.keys() <= allowed_option_keys:
                    raise UnsupportedWorkflowError("Unsupported model runtime options")
                model = model.model_copy(update={"runtime_options": runtime_options})
            handle_to_plain, _, plaintexts = self._secret_maps(run, run_env)
            if handle_to_plain and model.runtime_options:
                model = model.model_copy(
                    update={"runtime_options": expand_secret_handles_in_json(model.runtime_options, handle_to_plain)}
                )
            raw_messages = TypeAdapter(list[JsonValue]).validate_json(request.input_json)
            if handle_to_plain:
                raw_messages = [expand_secret_handles_in_json(m, handle_to_plain) for m in raw_messages]
            messages = TypeAdapter(list[Message]).validate_python(raw_messages)
            if not messages:
                raise ValueError("Empty prompt")
            for item in self._stream_model(run, model, messages):
                if not context.is_active():
                    return
                if isinstance(item, ModelChunkData):
                    safe_text = scrub_secrets(item.text, plaintexts)
                    delta: dict[str, object] = {"text": safe_text}
                    if item.tool_calls:
                        delta["tool_calls"] = [
                            redact_secrets_in_json_to_handles(call, dict.fromkeys(plaintexts, "***"))
                            for call in item.tool_calls
                        ]
                    if item.opaque_body is not None:
                        delta["opaque_body"] = redact_secrets_in_json_to_handles(
                            item.opaque_body, dict.fromkeys(plaintexts, "***")
                        )
                    yield rt.ModelChunk(
                        delta_json=json.dumps(delta, ensure_ascii=False).encode(),
                        usage_json=json.dumps(item.usage, ensure_ascii=False).encode() if item.usage else b"",
                    )
                else:
                    yield rt.ModelChunk(delta_json=json.dumps({"text": scrub_secrets(item, plaintexts)}).encode())

    @override
    def CountTokens(self, request: rt.CountTokensRequest, context: grpc.ServicerContext) -> rt.CountTokensResponse:
        """Estimate token count for prompt messages under an active run's tenant model."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            self._publications.active_graph(run, tool_path=())
            messages = TypeAdapter(list[Message]).validate_json(request.input_json)
            model = ChatModel(provider=request.model.provider, name=request.model.model, mode="chat")
            if self._count_tokens is not None:
                tokens = max(0, int(self._count_tokens(run, model, messages)))
            else:
                tokens = max(1, len(request.input_json) // 4)
            return rt.CountTokensResponse(tokens=tokens)

    @override
    def ModerateInput(self, request: rt.ModerateRequest, context: grpc.ServicerContext) -> rt.ModerateResponse:
        """Apply configured host input moderation for an active run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            self._publications.active_graph(run, tool_path=())
            if self._moderate_input is None:
                return rt.ModerateResponse(blocked=False)
            inputs = _object.validate_json(request.inputs_json or b"{}")
            result = self._moderate_input(run, request.text, inputs)
            return rt.ModerateResponse(
                blocked=result.blocked,
                reason=result.reason,
                replacement=result.replacement,
            )

    @override
    def ModerateOutput(self, request: rt.ModerateRequest, context: grpc.ServicerContext) -> rt.ModerateResponse:
        """Apply configured host output moderation for an active run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            self._publications.active_graph(run, tool_path=())
            if self._moderate_output is None:
                return rt.ModerateResponse(blocked=False)
            result = self._moderate_output(run, request.text)
            return rt.ModerateResponse(
                blocked=result.blocked,
                reason=result.reason,
                replacement=result.replacement,
            )

    @override
    def LoadAgentContext(
        self, request: rt.LoadAgentContextRequest, context: grpc.ServicerContext
    ) -> rt.AgentContextSnapshot:
        """Load the latest persisted AgentLoop context ledger for a Chatflow conversation."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._agent_contexts is None or not request.conversation_id or not request.context_id:
                return rt.AgentContextSnapshot(found=False)
            record = self._agent_contexts.load(
                run=run,
                conversation_id=request.conversation_id,
                context_id=request.context_id,
            )
            if record is None:
                return rt.AgentContextSnapshot(found=False)
            return rt.AgentContextSnapshot(
                found=True,
                context_id=record.context_id,
                epoch=record.epoch,
                system_prompt_sha256=record.system_prompt_sha256,
                canonical_tools_digest=record.canonical_tools_digest,
                entries_json=record.entries_json,
                committed_entry_count=record.committed_entry_count,
                estimated_tokens=record.estimated_tokens,
            )

    @override
    def SaveAgentContext(self, request: rt.SaveAgentContextRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Persist updated append-only entries or compaction epoch for a Chatflow AgentLoop context."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._agent_contexts is None:
                raise UnsupportedWorkflowError("Agent context persistence disabled")
            if len(request.entries_json) > 4 << 20:
                raise ValueError("Agent context entries too large")
            # Validate JSON array shape before persistence.
            parsed_entries = TypeAdapter(list[JsonValue]).validate_json(request.entries_json or b"[]")
            self._agent_contexts.save(
                run=run,
                conversation_id=request.conversation_id,
                context_id=request.context_id,
                epoch=int(request.epoch),
                expected_epoch=int(request.expected_epoch),
                system_prompt_sha256=request.system_prompt_sha256,
                canonical_tools_digest=request.canonical_tools_digest,
                entries_json=json.dumps(parsed_entries, ensure_ascii=False).encode("utf-8"),
                committed_entry_count=int(request.committed_entry_count),
                estimated_tokens=int(request.estimated_tokens),
                message_id=request.message_id or None,
            )
            return rt.Empty()

    @override
    def InvokeTool(self, request: rt.InvokeToolRequest, context: grpc.ServicerContext) -> Iterator[rt.ToolEvent]:
        """Require exact snapshot selectors before dispatch; support text and structured tool events."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._stream_tool is None:
                raise UnsupportedWorkflowError("Tool execution disabled")
            path = tuple(request.workflow_tool_path)
            if len(path) > min(32, self._max_depth) or any(not node or len(node) > 256 for node in path):
                raise ValueError("Invalid Workflow Tool path")
            spec, bound_parameters = self._publications.active_tool(
                run,
                path,
                request.node_id,
                tool_binding_id=request.tool_binding_id,
            )
            run_env = self._runs.active_run_env(run)
            handle_to_plain, plain_to_handle, _ = self._secret_maps(run, run_env)
            if (request.node_id, request.provider_type, request.provider, request.tool_name) != (
                spec.node_id,
                spec.provider_type,
                spec.provider_id,
                spec.tool_name,
            ):
                raise UnsupportedWorkflowError("Tool binding mismatch")
            parameters: dict[str, JsonValue]
            if spec.allow_dynamic_params:
                if len(request.parameters_json) > 262144:
                    raise ValueError("Tool parameters too large")
                raw_params: dict[str, JsonValue] = _object.validate_json(request.parameters_json or b"{}")
                parameters = (
                    {k: expand_secret_handles_in_json(v, handle_to_plain) for k, v in raw_params.items()}
                    if handle_to_plain
                    else dict(raw_params)
                )
                # Enforce host-bound parameters for pinned IntentExecutor tool bindings so
                # model-generated arguments can never override fixed or secret parameters.
                if request.tool_binding_id and bound_parameters:
                    for b_key, b_val in bound_parameters.items():
                        if not (isinstance(b_val, str) and "{{" in b_val):
                            parameters[b_key] = (
                                expand_secret_handles_in_json(b_val, handle_to_plain) if handle_to_plain else b_val
                            )
            else:
                if (
                    len(request.parameters_json) > 65536
                    or TypeAdapter(dict[str, str]).validate_json(request.parameters_json) != bound_parameters
                ):
                    raise UnsupportedWorkflowError("Tool binding mismatch")
                parameters = dict(bound_parameters or {})
            remaining = 2 << 20
            for item in self._stream_tool(run, spec, parameters):
                if not context.is_active():
                    return
                if isinstance(item, ToolOutputEvent):
                    safe_text = redact_secrets_to_handles(item.text, plain_to_handle)
                    safe_payload = (
                        redact_secrets_in_json_to_handles(item.payload, plain_to_handle)
                        if item.payload is not None
                        else None
                    )
                    payload_bytes = (
                        json.dumps(safe_payload, ensure_ascii=False, allow_nan=False).encode()
                        if safe_payload is not None
                        else b""
                    )
                    remaining -= len(safe_text.encode()) + len(payload_bytes)
                    if remaining < 0:
                        raise UnsupportedWorkflowError("Tool output too large")
                    yield rt.ToolEvent(event_type=item.event_type, text=safe_text, payload_json=payload_bytes)
                else:
                    safe_item = redact_secrets_to_handles(item, plain_to_handle)
                    remaining -= len(safe_item.encode())
                    if remaining < 0:
                        raise UnsupportedWorkflowError("Tool output too large")
                    yield rt.ToolEvent(event_type="text", text=safe_item)

    @override
    def WriteToolFileStream(
        self, request_iterator: Iterator[rt.WriteToolFileChunk], context: grpc.ServicerContext
    ) -> rt.StoredFile:
        """Accept a bounded header-first file stream from an active run and persist via the host."""
        with _boundary(context):
            if self._write_tool_file is None:
                raise UnsupportedWorkflowError("Tool file upload disabled")
            first = next(request_iterator, None)
            if first is None or first.WhichOneof("part") != "header":
                raise ValueError("Expected ToolFileHeader as first chunk")
            header = first.header
            run = self._run(context, header.run_id, header.identity)
            self._publications.active_graph(run, tool_path=())
            if not header.name or len(header.name) > 255 or len(header.mime_type) > 255:
                raise ValueError("Invalid tool file header")
            buf = bytearray()
            max_bytes = 15 << 20
            for chunk in request_iterator:
                if chunk.WhichOneof("part") != "data":
                    raise ValueError("Unexpected chunk after header")
                if len(buf) + len(chunk.data) > max_bytes:
                    raise UnsupportedWorkflowError("Tool file too large")
                buf.extend(chunk.data)
            stored = self._write_tool_file(run, header.name, header.mime_type or "application/octet-stream", bytes(buf))
            return rt.StoredFile(
                file_id=stored.file_id,
                name=stored.name,
                mime_type=stored.mime_type,
                size_bytes=stored.size_bytes,
                extension=stored.extension,
                url=stored.url,
                transfer_method=stored.transfer_method,
                file_type=stored.file_type,
            )

    @override
    def InvokeAgentNode(
        self, request: rt.InvokeAgentNodeRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.AgentNodeEvent]:
        """Authorize Agent calls against the active graph before resolving variables."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._stream_agent_node is None:
                raise UnsupportedWorkflowError("Agent execution disabled")
            if (
                not request.node_id
                or len(request.node_id) > 255
                or not request.node_execution_id
                or len(request.node_execution_id) > 255
                or len(request.frame_id) > 255
                or len(request.iteration_branch_path_json) > 16384
                or len(request.resolved_variables_json) > 2 << 20
                or len(request.granted_upload_file_ids) > 64
                or len(request.granted_tool_file_ids) > 64
            ):
                raise ValueError("Invalid Agent invocation request")
            path = tuple(request.workflow_tool_path)
            if len(path) > min(32, self._max_depth) or any(not node or len(node) > 256 for node in path):
                raise ValueError("Invalid Workflow Tool path")
            graph = self._publications.active_graph(run, tool_path=path)
            nodes = _object.validate_json(graph).get("nodes")
            node_cfg: dict[str, JsonValue] | None = None
            if isinstance(nodes, list):
                for entry in nodes:
                    if (
                        isinstance(entry, dict)
                        and entry.get("id") == request.node_id
                        and isinstance(entry.get("data"), dict)
                    ):
                        node_cfg = entry["data"]
                        break
            if node_cfg is None or node_cfg.get("type") not in ("agent", AGENT_V2_EDITOR_NODE_TYPE):
                raise MissingPublicationError("Agent node unavailable")
            if not is_supported_agent_node(node_cfg):
                raise UnsupportedWorkflowError("Unsupported Agent configuration")
            run_env = self._runs.active_run_env(run)
            handle_to_plain, plain_to_handle, plaintexts = self._secret_maps(run, run_env)
            raw_vars_doc = _object.validate_json(request.resolved_variables_json or b"{}")
            raw_entries = raw_vars_doc.get("entries")
            entries: list[JsonValue] = raw_entries if isinstance(raw_entries, list) else []
            if handle_to_plain and entries:
                entries = [expand_secret_handles_in_json(item, handle_to_plain) for item in entries]
            branch_path = (
                TypeAdapter(list[JsonValue]).validate_json(request.iteration_branch_path_json)
                if request.iteration_branch_path_json
                else []
            )
            upload_ids = tuple(str(UUID(fid)) for fid in request.granted_upload_file_ids)
            tool_ids = tuple(str(UUID(fid)) for fid in request.granted_tool_file_ids)
            # Worker hints are not grants. Reapply the same active-run checks as ReadFileStream.
            for file_id in set(upload_ids):
                self._files.runtime_file(run, file_id, "local_file", policy=self._policy)
            for file_id in set(tool_ids):
                self._files.runtime_file(run, file_id, "tool_file", policy=self._policy)
            remaining = 4 << 20
            try:
                for ev in self._stream_agent_node(
                    run,
                    graph,
                    request.node_id,
                    request.node_execution_id,
                    request.frame_id or "root",
                    branch_path,
                    path,
                    entries,
                    upload_ids,
                    tool_ids,
                ):
                    if not context.is_active():
                        return
                    if not isinstance(ev, AgentNodeEventData):
                        continue
                    safe_text = redact_secrets_to_handles(ev.text, plain_to_handle)
                    safe_payload = (
                        redact_secrets_in_json_to_handles(ev.payload, plain_to_handle)
                        if ev.payload is not None
                        else None
                    )
                    payload_bytes = (
                        json.dumps(safe_payload, ensure_ascii=False, allow_nan=False).encode()
                        if safe_payload is not None
                        else b""
                    )
                    remaining -= len(safe_text.encode()) + len(payload_bytes)
                    if remaining < 0:
                        raise UnsupportedWorkflowError("Agent output too large")
                    yield rt.AgentNodeEvent(
                        event_type=ev.event_type,
                        text=safe_text,
                        payload_json=payload_bytes,
                    )
            except RuntimeExecutionError as err:
                raise RuntimeExecutionError(scrub_secrets(str(err), plaintexts)) from None

    @override
    def ExecuteSandboxCode(
        self, request: rt.ExecuteCodeRequest, context: grpc.ServicerContext
    ) -> rt.ExecuteCodeResponse:
        """Execute only the exact Code node from an active standalone run's saved graph."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._execute_code is None:
                raise UnsupportedWorkflowError("Sandbox code execution disabled")
            if not request.node_id or len(request.node_id) > 255 or len(request.inputs_json) > 1 << 20:
                raise ValueError("Invalid code execution request")
            graph = self._publications.active_graph(run, tool_path=())
            run_env = self._runs.active_run_env(run)
            handle_to_plain, plain_to_handle, plaintexts = self._secret_maps(run, run_env)
            spec = code_node_spec(graph, request.node_id)
            if request.language != spec.language or request.code != spec.code:
                raise UnsupportedWorkflowError("Code node mismatch")
            raw_inputs = _object.validate_json(request.inputs_json or b"{}")
            if not raw_inputs.keys() <= spec.variable_names:
                raise UnsupportedWorkflowError("Undeclared code input")
            inputs = (
                {k: expand_secret_handles_in_json(v, handle_to_plain) for k, v in raw_inputs.items()}
                if handle_to_plain
                else raw_inputs
            )
            try:
                raw_outputs = _object.validate_python(self._execute_code(run, spec.language, spec.code, inputs))
            except RuntimeExecutionError as err:
                raise RuntimeExecutionError(scrub_secrets(str(err), plaintexts)) from None
            outputs = (
                {k: redact_secrets_in_json_to_handles(v, plain_to_handle) for k, v in raw_outputs.items()}
                if plain_to_handle
                else raw_outputs
            )
            encoded = json.dumps(outputs, ensure_ascii=False, allow_nan=False).encode()
            if len(encoded) > 2 << 20:
                raise UnsupportedWorkflowError("Code output too large")
            return rt.ExecuteCodeResponse(outputs_json=encoded)

    @override
    def RenderSandboxTemplate(
        self, request: rt.RenderTemplateRequest, context: grpc.ServicerContext
    ) -> rt.RenderTemplateResponse:
        """Render only the exact Template Transform node from an active standalone run's saved graph."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._render_template is None:
                raise UnsupportedWorkflowError("Sandbox template rendering disabled")
            if not request.node_id or len(request.node_id) > 255 or len(request.inputs_json) > 1 << 20:
                raise ValueError("Invalid template request")
            graph = self._publications.active_graph(run, tool_path=())
            run_env = self._runs.active_run_env(run)
            handle_to_plain, plain_to_handle, plaintexts = self._secret_maps(run, run_env)
            spec = template_node_spec(graph, request.node_id)
            if request.template != spec.template:
                raise UnsupportedWorkflowError("Template node mismatch")
            raw_inputs = _object.validate_json(request.inputs_json or b"{}")
            if not raw_inputs.keys() <= spec.variable_names:
                raise UnsupportedWorkflowError("Undeclared template input")
            inputs = (
                {k: expand_secret_handles_in_json(v, handle_to_plain) for k, v in raw_inputs.items()}
                if handle_to_plain
                else raw_inputs
            )
            try:
                raw_output = self._render_template(run, spec.template, inputs)
            except RuntimeExecutionError as err:
                raise RuntimeExecutionError(scrub_secrets(str(err), plaintexts)) from None
            if not isinstance(raw_output, str) or len(raw_output.encode()) > 1 << 20:
                raise UnsupportedWorkflowError("Template output too large")
            output = redact_secrets_to_handles(raw_output, plain_to_handle)
            return rt.RenderTemplateResponse(output=output)

    @override
    def HttpProxyRequest(self, request: rt.HttpProxyReq, context: grpc.ServicerContext) -> rt.HttpProxyResp:
        """Forward an active HTTP Request node through the host's SSRF-protected HTTP proxy."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._http_proxy is None:
                raise UnsupportedWorkflowError("HTTP proxy disabled")
            if (
                not request.node_id
                or len(request.node_id) > 255
                or not request.url
                or len(request.url) > 8192
                or "\r" in request.url
                or "\n" in request.url
                or len(request.headers) > 64
                or len(request.body) > 1 << 20
            ):
                raise ValueError("Invalid HTTP proxy request")
            parsed = urlsplit(request.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("Invalid HTTP URL")
            graph = self._publications.active_graph(run, tool_path=())
            run_env = self._runs.active_run_env(run)
            handle_to_plain, _, plaintexts = self._secret_maps(run, run_env)
            spec = http_node_spec(graph, request.node_id)
            method = request.method.lower()
            if method != spec.method:
                raise UnsupportedWorkflowError("HTTP method mismatch")
            header_bytes = 0
            headers: list[tuple[str, str]] = []
            for header in request.headers:
                if (
                    not header.name
                    or not header.name.isascii()
                    or any(ch in header.name for ch in "\r\n:")
                    or any(ch in header.value for ch in "\r\n")
                ):
                    raise ValueError("Invalid HTTP header")
                expanded_val = expand_secret_handles(header.value, handle_to_plain)
                if "\r" in expanded_val or "\n" in expanded_val:
                    raise ValueError("Invalid HTTP header")
                header_bytes += len(header.name) + len(expanded_val)
                if header_bytes > 32768:
                    raise ValueError("HTTP headers too large")
                headers.append((header.name, expanded_val))
            resolved_url = expand_secret_handles(request.url, handle_to_plain)
            if "\r" in resolved_url or "\n" in resolved_url or len(resolved_url) > 8192:
                raise ValueError("Invalid HTTP URL")
            resolved_body = request.body
            if handle_to_plain and resolved_body:
                try:
                    decoded_body = resolved_body.decode("utf-8")
                except UnicodeDecodeError:
                    pass
                else:
                    expanded_body = expand_secret_handles(decoded_body, handle_to_plain)
                    resolved_body = expanded_body.encode("utf-8")
            auth_plaintexts: list[str] = list(plaintexts)
            if spec.auth is not None:
                all_env = {**run_env.plain_env, **run_env.secret_env}
                auth_name, auth_value = resolve_http_auth_header(spec.auth, all_env)
                headers = [(n, v) for n, v in headers if n.lower() != auth_name.lower()]
                headers.append((auth_name, auth_value))
                auth_plaintexts.append(auth_value)
                raw_token = auth_value.split(" ", 1)[-1] if " " in auth_value else auth_value
                if raw_token:
                    auth_plaintexts.append(raw_token)
            timeout = (
                float(min(max(request.connect_timeout_seconds or 10, 1), 60)),
                float(min(max(request.read_timeout_seconds or 60, 1), 120)),
                float(min(max(request.write_timeout_seconds or 20, 1), 60)),
            )
            ssl_verify = True if spec.ssl_verify else request.ssl_verify
            try:
                response = self._http_proxy(
                    run,
                    HttpProxyRequestData(
                        method=method,
                        url=resolved_url,
                        headers=tuple(headers),
                        body=resolved_body,
                        timeout=timeout,
                        ssl_verify=ssl_verify,
                        max_retries=max(0, min(request.max_retries, 3)),
                    ),
                )
            except RuntimeExecutionError as err:
                raise RuntimeExecutionError(scrub_secrets(str(err), auth_plaintexts)) from None
            if not 100 <= response.status_code <= 599 or len(response.body) > 2 << 20:
                raise UnsupportedWorkflowError("Invalid HTTP proxy response")
            safe_headers = [(name, scrub_secrets(value, auth_plaintexts)) for name, value in response.headers]
            safe_body = response.body
            if auth_plaintexts and safe_body:
                try:
                    decoded_resp = safe_body.decode("utf-8")
                except UnicodeDecodeError:
                    pass
                else:
                    safe_body = scrub_secrets(decoded_resp, auth_plaintexts).encode("utf-8")
            return rt.HttpProxyResp(
                status_code=response.status_code,
                headers=[rt.HttpHeader(name=name, value=value) for name, value in safe_headers],
                body=safe_body,
            )

    @override
    def InvokeDatasource(
        self, request: rt.PipelineNodeRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.PipelineNodeResult]:
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if not self._pipeline_handler or request.inputs_json or not request.node_execution_id:
                raise UnsupportedWorkflowError("Invalid datasource operation")
            for payload in self._pipeline_handler(run, request.node_id, "datasource", {}):
                if not context.is_active():
                    return
                yield rt.PipelineNodeResult(outputs_json=payload)

    @override
    def IndexKnowledgeNode(
        self, request: rt.PipelineNodeRequest, context: grpc.ServicerContext
    ) -> rt.PipelineNodeResult:
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            inputs = _object.validate_json(request.inputs_json)
            if not self._pipeline_handler or not request.node_execution_id or set(inputs) != {"chunks"}:
                raise UnsupportedWorkflowError("Invalid pipeline index operation")
            (payload,) = self._pipeline_handler(run, request.node_id, "knowledge-index", inputs)
            return rt.PipelineNodeResult(outputs_json=payload)

    @override
    def RetrieveKnowledge(self, request: rt.KnowledgeQuery, context: grpc.ServicerContext) -> rt.KnowledgeResult:
        """Require host-pinned datasets and config; never accept dataset overrides or provider config."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._retrieve is None or request.dataset_ids or request.retrieval_config_json:
                raise UnsupportedWorkflowError("Unsupported knowledge query")
            if not request.node_id or len(request.node_id) > 255:
                raise ValueError("Invalid knowledge node_id")
            try:
                spec, expected_query = self._publications.active_search(run, request.node_id)
            except UnsupportedWorkflowError:
                raise UnsupportedWorkflowError("Knowledge query mismatch") from None
            if request.node_id != spec.node_id:
                raise UnsupportedWorkflowError("Knowledge query mismatch")
            if request.file_ids:
                if not spec.query_attachment_selector or len(request.file_ids) > 32:
                    raise UnsupportedWorkflowError("Unsupported knowledge query attachments")
                file_ids = tuple(str(UUID(fid)) for fid in request.file_ids)
                for file_id in set(file_ids):
                    self._files.runtime_file(run, file_id, "local_file", policy=self._policy)
                spec = spec.model_copy(update={"attachment_ids": file_ids})
            if expected_query is not None:
                if request.query != expected_query:
                    raise UnsupportedWorkflowError("Knowledge query mismatch")
                query = expected_query
            else:
                query = request.query
                if not query or not query.strip() or len(query.encode()) > 16384:
                    raise ValueError("Invalid knowledge query")
            hits = self._retrieve(run, spec, query)
            allowed = {str(uid) for uid in spec.dataset_ids}
            if len(hits) > spec.effective_top_k or any(hit.dataset_id not in allowed for hit in hits):
                raise UnsupportedWorkflowError("Invalid knowledge response")
            result = rt.KnowledgeResult(
                records=[
                    rt.KnowledgeRecord(
                        dataset_id=h.dataset_id,
                        document_id=h.document_id,
                        segment_id=h.segment_id,
                        content=h.content,
                        score=h.score,
                        metadata_json=json.dumps(h.metadata, ensure_ascii=False).encode()
                        if h.metadata is not None
                        else b"",
                        title=h.title,
                        dataset_name=h.dataset_name,
                        document_name=h.document_name,
                        data_source_type=h.data_source_type,
                        summary=h.summary,
                    )
                    for h in hits
                ]
            )
            if result.ByteSize() > 1 << 20:
                raise UnsupportedWorkflowError("Knowledge result too large")
            return result

    @override
    def ListMetadataFields(
        self, request: rt.ListMetadataRequest, context: grpc.ServicerContext
    ) -> rt.MetadataFieldsResponse:
        """List metadata field definitions for a dataset bound to the active run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            dataset_id = str(UUID(request.dataset_id))
            self._publications.verify_dataset_binding(run, dataset_id)
            if self._list_metadata_fields is None:
                return rt.MetadataFieldsResponse()
            fields = self._list_metadata_fields(run, dataset_id)
            return rt.MetadataFieldsResponse(
                fields=[rt.MetadataField(id=f.id, name=f.name, type=f.type) for f in fields]
            )

    @override
    def LoadRetrieverAttachments(
        self, request: rt.LoadAttachmentsRequest, context: grpc.ServicerContext
    ) -> rt.AttachmentList:
        """Return authorized attachment descriptors for retrieved segment IDs."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            self._publications.active_graph(run, tool_path=())
            if self._load_attachments is None or not request.segment_ids:
                return rt.AttachmentList()
            if len(request.segment_ids) > 64:
                raise ValueError("Too many segment IDs")
            files = self._load_attachments(run, list(request.segment_ids))
            return rt.AttachmentList(
                files=[
                    rt.StoredFile(
                        file_id=f.file_id,
                        name=f.name,
                        mime_type=f.mime_type,
                        size_bytes=f.size_bytes,
                        extension=f.extension,
                        url=f.url,
                        transfer_method=f.transfer_method,
                        file_type=f.file_type,
                    )
                    for f in files
                ]
            )

    @override
    def RetrieveKnowledgeV2(
        self, request: rt.RetrieveKnowledgeV2Request, context: grpc.ServicerContext
    ) -> rt.RetrieveKnowledgeV2Response:
        """Execute Knowledge Retrieval V2 (KnowledgeFS) against the active run's saved graph."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if self._retrieve_v2 is None:
                raise UnsupportedWorkflowError("Knowledge Retrieval V2 disabled")
            if (
                not request.node_id
                or len(request.node_id) > 255
                or len(request.query.encode()) > 65536
                or len(request.query_files_json) > 262144
                or len(request.manual_filter_vars_json) > 262144
            ):
                raise ValueError("Invalid Knowledge Retrieval V2 request")
            path = tuple(request.workflow_tool_path)
            if len(path) > min(32, self._max_depth) or any(not node or len(node) > 256 for node in path):
                raise ValueError("Invalid Workflow Tool path")
            graph = self._publications.active_graph(run, tool_path=path)
            nodes = _object.validate_json(graph).get("nodes")
            matched = False
            if isinstance(nodes, list):
                for entry in nodes:
                    if (
                        isinstance(entry, dict)
                        and entry.get("id") == request.node_id
                        and isinstance(entry.get("data"), dict)
                    ):
                        matched = entry["data"].get("type") == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
                        break
            if not matched:
                raise MissingPublicationError("Knowledge Retrieval V2 node unavailable")
            run_env = self._runs.active_run_env(run)
            handle_to_plain, plain_to_handle, plaintexts = self._secret_maps(run, run_env)
            query = expand_secret_handles(request.query, handle_to_plain)
            query_files = (
                TypeAdapter(list[JsonValue]).validate_json(request.query_files_json) if request.query_files_json else []
            )
            if handle_to_plain and query_files:
                query_files = [expand_secret_handles_in_json(f, handle_to_plain) for f in query_files]
            manual_vars = (
                _object.validate_json(request.manual_filter_vars_json) if request.manual_filter_vars_json else {}
            )
            if handle_to_plain and manual_vars:
                manual_vars = {k: expand_secret_handles_in_json(v, handle_to_plain) for k, v in manual_vars.items()}
            try:
                res = self._retrieve_v2(run, graph, request.node_id, path, query, query_files, manual_vars)
            except RuntimeExecutionError as err:
                raise RuntimeExecutionError(scrub_secrets(str(err), plaintexts)) from None
            safe_inputs = (
                {k: redact_secrets_in_json_to_handles(v, plain_to_handle) for k, v in res.inputs.items()}
                if plain_to_handle
                else res.inputs
            )
            safe_items = (
                [redact_secrets_in_json_to_handles(item, plain_to_handle) for item in res.result_items]
                if plain_to_handle
                else res.result_items
            )
            safe_metrics = (
                {k: redact_secrets_in_json_to_handles(v, plain_to_handle) for k, v in res.metrics.items()}
                if plain_to_handle
                else res.metrics
            )
            resp = rt.RetrieveKnowledgeV2Response(
                inputs_json=json.dumps(safe_inputs, ensure_ascii=False, allow_nan=False).encode(),
                result_items_json=json.dumps(safe_items, ensure_ascii=False, allow_nan=False).encode(),
                metrics_json=json.dumps(safe_metrics, ensure_ascii=False, allow_nan=False).encode(),
                llm_usage_json=json.dumps(res.llm_usage, ensure_ascii=False, allow_nan=False).encode()
                if res.llm_usage
                else b"",
            )
            if resp.ByteSize() > 4 << 20:
                raise UnsupportedWorkflowError("Knowledge Retrieval V2 result too large")
            return resp

    def _authenticate(self, context: grpc.ServicerContext) -> None:
        """Require one matching service key; ignore unrelated headers."""
        headers = [value for key, value in context.invocation_metadata() if key == INNER_API_KEY_HEADER]
        if len(headers) != 1 or not isinstance(headers[0], str) or not hmac.compare_digest(headers[0], self._key):
            raise _DeniedError

    def _extract_bearer_token(self, context: grpc.ServicerContext) -> str | None:
        headers = [value for key, value in context.invocation_metadata() if key == "authorization"]
        if not headers:
            return None
        if len(headers) != 1 or not isinstance(headers[0], str):
            raise _DeniedError
        raw = headers[0]
        if len(raw) <= 7 or raw[:7].lower() != "bearer ":
            raise _DeniedError
        token = raw[7:].strip()
        if not token:
            raise _DeniedError
        return token

    def _run(self, context: grpc.ServicerContext, run_id: str, identity: rt.RunIdentity) -> Run:
        """Admit the internal caller and validate CE selectors before querying the owner chain."""
        claims = None
        if self._auth_mode == "enforce":
            token = self._extract_bearer_token(context)
            if token is None or self._run_token_verifier is None:
                raise _DeniedError
            try:
                claims = self._run_token_verifier.verify_run_token(token)
            except RunTokenVerificationError as exc:
                raise _DeniedError from exc
        elif self._auth_mode == "dual":
            token = self._extract_bearer_token(context)
            if token is not None:
                if self._run_token_verifier is None:
                    raise _DeniedError
                try:
                    claims = self._run_token_verifier.verify_run_token(token)
                except RunTokenVerificationError as exc:
                    raise _DeniedError from exc
            else:
                self._authenticate(context)
        else:
            self._authenticate(context)

        scope = _Scope.model_validate(identity.scope, from_attributes=True)
        if identity.scope.deployment_id:
            raise UnsupportedWorkflowError("Deployments are unsupported")
        attempt = str(UUID(identity.attempt_id)) if identity.attempt_id else ""
        task = str(UUID(identity.evaluation_task_id)) if identity.evaluation_task_id else ""
        if (task and attempt) or (identity.capture_agent_evaluation_trace and not task):
            raise ValueError("Invalid evaluation identity")
        if identity.internal_source or identity.internal_actor_role:
            if (
                task
                or attempt
                or identity.internal_source
                not in (
                    RunnerInvokeFrom.PLUGIN,
                    RunnerInvokeFrom.WORKFLOW_TOOL,
                    RunnerInvokeFrom.PIPELINE,
                    RunnerInvokeFrom.PREVIEW,
                    RunnerInvokeFrom.FREE_NODE,
                )
                or identity.internal_actor_role not in ("account", "end-user")
            ):
                raise ValueError("Invalid internal actor")
        run = Run(
            scope.revision(),
            str(UUID(run_id)),
            str(UUID(identity.end_user_id)),
            attempt,
            task,
            identity.capture_agent_evaluation_trace,
            identity.internal_source,
            identity.internal_actor_role,
        )
        if claims is not None:
            if (
                claims.run_id != run.run_id
                or claims.tenant_id != run.revision.tenant_id
                or claims.app_id != run.revision.app_id
                or claims.revision_id != run.revision.revision_id
                or claims.generation != run.revision.generation
                or claims.user_id != run.end_user_id
                or claims.environment_id != scope.environment_id
            ):
                raise _DeniedError
        return run

    @override
    def Describe(self, request: rt.DescribeRuntimeRequest, context: grpc.ServicerContext) -> rt.RuntimeDescriptor:
        """Return implemented capabilities only, without any tenant data."""
        with _boundary(context):
            self._authenticate(context)
        return rt.RuntimeDescriptor(
            protocol_version="dify.runtime.v1",
            runtime_flavor="dify_api",
            supported_services=[
                "revision",
                "execution_state",
                "pause",
                "model",
                "tool_and_compute",
                *(["knowledge"] if (self._retrieve or self._retrieve_v2) else []),
            ],
            features={
                "start_run": True,
                "scheduled_pause": True,
                "human_input_v2_approval": self._allow_approval,
                "invoke_tool": self._stream_tool is not None,
                "invoke_agent_v1": self._stream_agent_node is not None,
                "invoke_agent_v2": self._stream_agent_node is not None,
                "retrieve_knowledge": self._retrieve is not None,
                "retrieve_knowledge_v2": self._retrieve_v2 is not None,
                "execute_sandbox_code": self._execute_code is not None,
                "render_sandbox_template": self._render_template is not None,
                "http_proxy_request": self._http_proxy is not None,
                "finish_run": True,
                "invoke_model_stream": True,
                "node_execution_metadata": True,
            },
            limits={"bundle_bytes": 4 << 20},
        )

    @override
    def FetchRevisionBundle(
        self, request: rt.FetchRevisionBundleRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.BundleChunk]:
        """Stream a bounded graph for the owner's current publication."""
        with _boundary(context):
            self._authenticate(context)
            revision = _Scope.model_validate(request, from_attributes=True).revision()
            user = str(UUID(request.verify_for_end_user_id)) if request.verify_for_end_user_id else None
            if request.internal_source:
                if (
                    user
                    or request.evaluation_account_id
                    or request.internal_source
                    not in (
                        RunnerInvokeFrom.PLUGIN,
                        RunnerInvokeFrom.WORKFLOW_TOOL,
                        RunnerInvokeFrom.PIPELINE,
                        RunnerInvokeFrom.PREVIEW,
                        RunnerInvokeFrom.FREE_NODE,
                    )
                ):
                    raise ValueError("Invalid internal revision scope")
                data = _bundle(
                    revision, self._publications.publication(revision, internal_source=request.internal_source)
                )
            elif request.evaluation_account_id:
                if user:
                    raise ValueError("Conflicting revision actors")
                data = _bundle(
                    revision,
                    self._publications.publication(
                        revision, evaluation_account_id=str(UUID(request.evaluation_account_id))
                    ),
                )
            elif user:
                graph = self._publications.graph(revision, user)
                bundle = rt.RevisionBundle(revision_id=revision.revision_id)
                bundle.graph_sha256 = hashlib.sha256(graph.encode()).digest()
                data = bundle.SerializeToString()
            else:
                data = _bundle(revision, self._publications.publication(revision))
            if len(data) > 4 << 20:
                raise UnsupportedWorkflowError("Bundle exceeds runner limit")
            for offset in range(0, len(data), 65536):
                yield rt.BundleChunk(data=data[offset : offset + 65536])

    @override
    def PauseRun(self, request: rt.PauseRunRequest, context: grpc.ServicerContext) -> rt.PauseRunResponse:
        """Persist a bounded scheduling or approval checkpoint for the authenticated running attempt.

        The cursor includes the pause event. Only the host can select a form and its recipients.
        """
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            paused_nids = list(request.paused_node_ids)
            has_hitl = bool(request.node_id or paused_nids)
            if (
                request.pause_type != (PauseType.HITL_REQUIRED if has_hitl else PauseType.SCHEDULED_PAUSE)
                or request.payload_json
                or request.expire_at_unix
                or len(paused_nids) > 32
                or any(not nid or len(nid) > 255 for nid in paused_nids)
                or not 0 < request.last_seq < 2**63
                or not 0 < len(request.checkpoint) <= 1 << 20
                or len(request.partial_answer.encode()) > 2 << 20
                or len(request.response_stream_filter_state.encode()) > 1 << 20
            ):
                raise UnsupportedWorkflowError("Unsupported pause")
            trigger_delivery_id = str(UUID(request.trigger_delivery_id)) if request.trigger_delivery_id else ""
            primary_nid = request.node_id or (paused_nids[0] if paused_nids else "")
            pause_id, form_ids = self._pauses.pause(
                run,
                request.checkpoint,
                request.last_seq,
                primary_nid,
                paused_node_ids=paused_nids,
                trigger_delivery_id=trigger_delivery_id,
                partial_answer=request.partial_answer,
                response_stream_filter_state=request.response_stream_filter_state,
            )
            form_id = form_ids[0] if form_ids else ""
            return rt.PauseRunResponse(pause_id=pause_id, form_id=form_id, form_ids=form_ids)

    @override
    def CancelPause(self, request: rt.CancelPauseRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Cancel one standalone pause by exact owner and ID; stale requests cannot stop a successor."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            self._pauses.cancel_pause(run, str(UUID(request.pause_id)))
            return rt.Empty()

    @override
    def LoadResumeContext(self, request: rt.LoadResumeRequest, context: grpc.ServicerContext) -> rt.ResumeContext:
        """Claim a Runner checkpoint for the exact paused owner."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if request.local_task_id:
                raise UnsupportedWorkflowError("Local resume is retired")
            pause_id = str(UUID(request.pause_id))
            owner = _runner_owner(request.runner if request.HasField("runner") else None)
            resume = self._pauses.claim_pause(
                run,
                pause_id,
                request.pause_type or PauseType.SCHEDULED_PAUSE,
                owner=owner,
                secret_handle_fn=lambda name: secret_handle(self._key, run.run_id, name),
            )
            outcome = resume.approval
            all_outcomes = resume.approvals or ((outcome,) if outcome else ())
            bundle = _bundle(run.revision, resume.publication)

            def _to_form_pb(item) -> rt.FormOutcome:
                return rt.FormOutcome(
                    node_id=item.node_id,
                    execution_id=item.execution_id,
                    content=item.content,
                    action_id=item.action_id,
                    action_title=item.action_title,
                    timeout_unix=item.timeout_unix,
                    form_data_json=json.dumps(item.form_data, ensure_ascii=False).encode() if item.form_data else b"",
                )

            return rt.ResumeContext(
                form=_to_form_pb(outcome) if outcome else None,
                forms=[_to_form_pb(item) for item in all_outcomes],
                revision_id=run.revision.revision_id,
                generation=run.revision.generation,
                pause_id=pause_id,
                checkpoint=resume.checkpoint,
                last_seq=resume.last_seq,
                previous_answer=resume.previous_answer,
                response_stream_filter_state=resume.response_stream_filter_state,
                revision_bundle=bundle,
                identity=rt.RunIdentity(
                    scope=request.identity.scope, end_user_id=run.end_user_id, attempt_id=resume.run.attempt_id
                ),
                context=rt.StartRunContext(
                    task_id=resume.run.task_id,
                    conversation_id=resume.conversation_id,
                    message_id=resume.message_id,
                    authorized_scope=request.identity.scope,
                    bundle_sha256=hashlib.sha256(bundle).digest(),
                    persist_node_executions=True,
                    environment_variables_json=resume.environment,
                    system_variables_json=resume.system_variables,
                ),
            )

    @override
    def StartRun(self, request: rt.StartRunRequest, context: grpc.ServicerContext) -> rt.StartRunContext:
        """Commit a published workflow start before returning host-authorized variables and scope."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            rev = run.revision
            if run.attempt_id:
                raise ValueError("StartRun cannot select a resume attempt")
            if request.revision_id and request.revision_id != rev.revision_id:
                raise ValueError("Conflicting revision selectors")
            if (
                request.execution_mode
                not in (
                    "",
                    RuntimeExecutionMode.NORMAL,
                    RuntimeExecutionMode.DRAFT,
                    RuntimeExecutionMode.SINGLE_STEP,
                    *SINGLE_CONTAINER_EXECUTION_MODES,
                )
                or request.file_ids
            ):
                raise UnsupportedWorkflowError("Only published and draft workflow/chatflow runs are supported")
            trigger_delivery_id = str(UUID(request.trigger_delivery_id)) if request.trigger_delivery_id else ""
            invoke_from = request.invoke_from
            pipeline = run.internal_source == RunnerInvokeFrom.PIPELINE
            preview = run.internal_source in (RunnerInvokeFrom.PREVIEW, RunnerInvokeFrom.FREE_NODE)
            if preview:
                if (
                    invoke_from != run.internal_source
                    or run.internal_actor_role != "account"
                    or request.execution_mode != RuntimeExecutionMode.SINGLE_STEP
                    or request.call_depth
                    or trigger_delivery_id
                    or request.connection_context_json
                    or request.conversation_id
                ):
                    raise ValueError("Invalid isolated preview")
            elif pipeline:
                if (
                    invoke_from != run.internal_source
                    or run.internal_actor_role != "account"
                    or trigger_delivery_id
                    or request.call_depth
                    or request.connection_context_json
                    or request.execution_mode == ""
                ):
                    raise ValueError("Invalid pipeline scope")
            elif run.internal_source or invoke_from in (RunnerInvokeFrom.PLUGIN, RunnerInvokeFrom.WORKFLOW_TOOL):
                if (
                    invoke_from != run.internal_source
                    or trigger_delivery_id
                    or request.connection_context_json
                    or request.execution_mode != RuntimeExecutionMode.NORMAL
                    or not 0 <= request.call_depth <= min(self._max_depth, 32)
                    or (invoke_from == RunnerInvokeFrom.WORKFLOW_TOOL and not request.call_depth)
                ):
                    raise ValueError("Invalid internal workflow scope")
            elif request.call_depth:
                raise ValueError("Unexpected workflow call depth")
            single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
            if run.evaluation_task_id and (
                request.execution_mode != RuntimeExecutionMode.NORMAL
                or invoke_from != RunnerInvokeFrom.SERVICE_API
                or trigger_delivery_id
                or request.connection_context_json
            ):
                raise ValueError("Invalid evaluation invocation")
            if single_step:
                if not request.target_node_id or len(request.target_node_id) > 255 or request.root_node_id:
                    raise ValueError("Invalid single step target")
            elif request.target_node_id:
                raise ValueError("Only single step accepts a target")
            if pipeline or preview:
                if not single_step and not request.root_node_id:
                    raise ValueError("Missing pipeline root")
            elif single_step or request.execution_mode in (
                RuntimeExecutionMode.DRAFT,
                *SINGLE_CONTAINER_EXECUTION_MODES,
            ):
                if trigger_delivery_id:
                    raise UnsupportedWorkflowError("Draft execution does not support trigger_delivery_id")
                if invoke_from not in ("", RunnerInvokeFrom.DEBUGGER):
                    raise UnsupportedWorkflowError("Draft execution requires debugger invoke_from")
                if request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES and not request.root_node_id:
                    raise ValueError("Single container execution requires root_node_id")
                if request.root_node_id and len(request.root_node_id) > 255:
                    raise ValueError("Invalid root_node_id")
                invoke_from = RunnerInvokeFrom.DEBUGGER
            elif trigger_delivery_id:
                if invoke_from not in ("", RunnerInvokeFrom.TRIGGER):
                    raise UnsupportedWorkflowError("Trigger delivery requires trigger invoke_from")
                if not request.root_node_id or len(request.root_node_id) > 255:
                    raise UnsupportedWorkflowError("Trigger delivery requires root_node_id")
                invoke_from = RunnerInvokeFrom.TRIGGER
            else:
                if request.root_node_id:
                    raise UnsupportedWorkflowError("root_node_id requires draft or trigger execution")
                if invoke_from and invoke_from not in PUBLISHED_INVOKE_FROM:
                    raise UnsupportedWorkflowError("Unsupported invoke_from")
                invoke_from = invoke_from or RunnerInvokeFrom.SERVICE_API
            if (
                len(request.files_json) > 262144
                or len(request.connection_context_json) > 65536
                or len(request.extras_json) > 65536
            ):
                raise ValueError("StartRun auxiliary payload too large")
            files_str = request.files_json.decode("utf-8") if request.files_json else "[]"
            conn_ctx_str = request.connection_context_json.decode("utf-8") if request.connection_context_json else ""
            extras_str = _json_object(request.extras_json) if request.extras_json else "{}"
            owner = _runner_owner(request.runner if request.HasField("runner") else None)
            conv_id = str(UUID(request.conversation_id)) if request.conversation_id else ""
            parent_msg_id = str(UUID(request.parent_message_id)) if request.parent_message_id else ""
            started = self._runs.start(
                run,
                _json_object(request.inputs_json),
                owner=owner,
                conversation_id=conv_id,
                parent_message_id=parent_msg_id,
                query=request.query,
                execution_mode=request.execution_mode,
                root_node_id=request.target_node_id if single_step else request.root_node_id,
                invoke_from=invoke_from,
                trigger_delivery_id=trigger_delivery_id,
                secret_handle_fn=lambda name: secret_handle(self._key, run.run_id, name),
                files_json=files_str,
                connection_context_json=conn_ctx_str,
                extras_json=extras_str,
            )
            # Check after route commit so cancellation during admission cannot miss both the flag and the route.
            if run.evaluation_task_id and self._evaluation_cancelled is not None:
                try:
                    cancelled = self._evaluation_cancelled(run.task_id)
                except Exception:
                    self._runs.finish(run, Result(Terminal.FAILED, "{}", "Evaluation cancellation check failed"))
                    raise
                if cancelled:
                    self._runs.finish(run, Result(Terminal.STOPPED, "{}", "Evaluation cancelled"))
                    raise RunConflictError("Evaluation cancelled")
            if (
                self._on_new_conversation is not None
                and started.is_new_conversation
                and started.auto_generate_name
                and started.conversation_id
                and request.query
            ):
                self._on_new_conversation(
                    run, started.conversation_id, started.message_id, request.query, started.extras
                )
            return rt.StartRunContext(
                conversation_id=started.conversation_id,
                message_id=started.message_id,
                files=rt.RunFileContext(
                    grants=[
                        rt.FileGrant(
                            file_id=f.file_id,
                            signed_url=f.signed_url,
                            size_bytes=f.size,
                            filename=f.filename,
                            mime_type=f.mime_type,
                            extension=f.extension,
                            transfer_method=f.transfer_method,
                            file_type=f.file_type,
                            remote_url=f.remote_url,
                        )
                        for f in started.uploads
                    ]
                ),
                history=rt.ConversationHistory(
                    messages=[
                        rt.ChatMessage(
                            message_id=turn.message_id,
                            query=turn.query,
                            answer=turn.answer,
                            metadata_json=turn.metadata.encode(),
                        )
                        for turn in started.history
                    ]
                )
                if started.history
                else None,
                bundle_sha256=hashlib.sha256(_bundle(rev, started.publication)).digest(),
                workflow_call_max_depth=max(1, min(self._max_depth, 32) - request.call_depth),
                persist_node_executions=not preview,
                persist_workflow_tool_nodes=bool(started.publication.tools),
                task_id=run.task_id,
                environment_variables_json=started.environment,
                conversation_variables_json=started.conversation_variables,
                system_variables_json=started.system_variables,
                prepopulated_variables_json=started.prepopulated_variables,
                short_circuit_response_json=started.short_circuit_response,
                moderation_policy_json=started.moderation_policy,
                authorized_scope=rt.RuntimeScope(
                    tenant_id=rev.tenant_id,
                    app_id=rev.app_id,
                    environment_id=DEFAULT_ENVIRONMENT_ID,
                    revision_id=rev.revision_id,
                    generation=rev.generation,
                ),
            )

    @override
    def UpdateConversationVariable(self, request: rt.UpdateConvVarRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Persist a single conversation variable update for an active chatflow run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            conv_id = str(UUID(request.conversation_id))
            if not request.variable_id or len(request.variable_id) > 255 or len(request.value_json) > 1 << 20:
                raise ValueError("Invalid conversation variable update")
            value = TypeAdapter(JsonValue).validate_json(request.value_json or b"null")
            self._variables.update_conversation_variable(run, conv_id, request.variable_id, value)
            return rt.Empty()

    @override
    def SaveChatMessage(self, request: rt.SaveChatMessageRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Persist the final assistant message answer for an active chatflow run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            conv_id = str(UUID(request.conversation_id))
            msg_id = str(UUID(request.message.message_id))
            if len(request.message.answer.encode()) > 2 << 20:
                raise UnsupportedWorkflowError("Chat answer too large")
            metadata = _json_object(request.message.metadata_json)
            self._messages.save_chat_message(run, conv_id, msg_id, request.message.answer, metadata)
            return rt.Empty()

    @override
    def LoadConversationHistory(
        self, request: rt.LoadHistoryRequest, context: grpc.ServicerContext
    ) -> rt.ConversationHistory:
        """Return bounded chronological history for an active chatflow run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            conv_id = str(UUID(request.conversation_id))
            before = str(UUID(request.before_message_id)) if request.before_message_id else ""
            turns = self._messages.load_conversation_history(run, conv_id, before, request.limit)
            return rt.ConversationHistory(
                messages=[
                    rt.ChatMessage(
                        message_id=turn.message_id,
                        query=turn.query,
                        answer=turn.answer,
                        metadata_json=turn.metadata.encode(),
                    )
                    for turn in turns
                ]
            )

    @override
    def LoadDraftVariables(self, request: rt.LoadDraftVarsRequest, context: grpc.ServicerContext) -> rt.DraftVariables:
        """Load persisted Studio draft variables for an active draft run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            if len(request.node_ids) > 128 or any(not nid or len(nid) > 255 for nid in request.node_ids):
                raise ValueError("Invalid draft variable node_ids")
            loaded = self._drafts.load_draft_variables(
                run, list(request.node_ids), issue_handle=lambda name: secret_handle(self._key, run.run_id, name)
            )
            return rt.DraftVariables(
                variables_json_by_node={
                    node_id: json.dumps(values, ensure_ascii=False, allow_nan=False).encode()
                    for node_id, values in loaded.items()
                }
            )

    @override
    def SaveDraftVariables(self, request: rt.SaveDraftVarsRequest, context: grpc.ServicerContext) -> rt.Empty:
        """Persist Studio draft variables produced by an active draft run."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            raw_map = request.variables.variables_json_by_node
            if len(raw_map) > 128:
                raise ValueError("Too many draft variable nodes")
            parsed: dict[str, dict[str, JsonValue]] = {}
            total_bytes = 0
            for node_id, raw_bytes in raw_map.items():
                if not node_id or len(node_id) > 255 or len(raw_bytes) > 262144:
                    raise ValueError("Invalid draft variable entry")
                total_bytes += len(raw_bytes)
                if total_bytes > 2 << 20:
                    raise ValueError("Draft variables payload too large")
                parsed[node_id] = _object.validate_json(raw_bytes or b"{}")
            secrets: dict[str, str] = {}
            if any(b"__DIFY_SECRET_HANDLE__:" in value for value in raw_map.values()):
                secrets, _, _ = self._secret_maps(run, self._runs.active_run_env(run))
            self._drafts.save_draft_variables(run, parsed, secrets=secrets)
            return rt.Empty()

    @override
    def PublishReplay(self, request: rt.ReplayUpdate, context: grpc.ServicerContext) -> rt.Empty:
        """Commit one ordered delta from the trusted runner."""
        from adapters.app_runner.replay import publish

        with _boundary(context):
            self._authenticate(context)
            publish(request)
            return rt.Empty()

    @override
    def ReadReplay(self, request: rt.ReplayQuery, context: grpc.ServicerContext) -> rt.ReplayPage:
        """Resolve the SQL owner on attachment; subsequent pages remain on the same attempt."""
        from dify_app_proto.application.v1 import application_pb2 as application
        from redis.exceptions import RedisError

        from adapters.app_runner.replay import read
        from services.app_runtime.events import run_state

        with _boundary(context):
            self._authenticate(context)
            key = request.key
            if not key.task_id or request.status_only:
                key.task_id, durable = self._runs.replay_owner(key.tenant_id, key.app_id, key.run_id)
                if request.status_only:
                    try:
                        page = read(request)
                        if application.RunStatusResponse.FromString(page.status).status == durable:
                            return page
                    except (MissingPublicationError, RedisError):
                        pass
                    row = self._runs.durable_status(key.tenant_id, key.app_id, key.run_id, key.task_id)
                    status = application.RunStatusResponse(
                        run_id=row.id,
                        task_id=key.task_id,
                        workflow_id=row.workflow_id,
                        state=run_state(row.status),
                        status=row.status.name,
                        outputs_json=(row.outputs or "").encode(),
                        error=row.error or "",
                    )
                    return rt.ReplayPage(task_id=key.task_id, status=status.SerializeToString())
            return read(request)

    @override
    def RequestStop(self, request: rt.ReplayStop, context: grpc.ServicerContext) -> rt.CheckStopResponse:
        """Any replica can persist a stop for the matching attempt."""
        from adapters.app_runner.coordination import signal_stop

        with _boundary(context):
            self._authenticate(context)
            key = request.key
            if not key.task_id:
                key.task_id, _ = self._runs.replay_owner(key.tenant_id, key.app_id, key.run_id)
            requested = self._runs.request_stop(
                key.tenant_id, key.app_id, key.run_id, key.task_id, request.expected_runner_epoch
            )
            if requested:
                signal_stop(key.tenant_id, key.app_id, key.run_id, key.task_id)
            return rt.CheckStopResponse(requested=requested)

    @override
    def CheckStop(self, request: rt.CheckStopRequest, context: grpc.ServicerContext) -> rt.CheckStopResponse:
        """Let the executing runner observe durable cancellation across service boundaries."""
        from adapters.app_runner.coordination import check_stop

        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            return rt.CheckStopResponse(
                requested=check_stop(
                    run.revision.tenant_id,
                    run.revision.app_id,
                    run.run_id,
                    run.task_id,
                    lambda: self._runs.stop_requested(run),
                )
            )

    @override
    def FinishRun(self, request: rt.FinishRunRequest, context: grpc.ServicerContext) -> rt.FinishRunResponse:
        """Persist a matching terminal result and optional token usage; identical deliveries are safe to repeat."""
        with _boundary(context):
            run = self._run(context, request.run_id, request.identity)
            terminal = Terminal(request.status)
            trigger_delivery_id = str(UUID(request.trigger_delivery_id)) if request.trigger_delivery_id else ""
            if terminal == Terminal.SUCCEEDED and request.error:
                raise ValueError("Successful run cannot contain an error")
            usage: UsageSummary | None = None
            if request.usage_json:
                raw_usage = _object.validate_json(request.usage_json)
                usage = UsageSummary(
                    total_tokens=max(0, int(raw_usage.get("total_tokens") or 0)),  # type: ignore[arg-type]
                    prompt_tokens=max(0, int(raw_usage.get("prompt_tokens") or 0)),  # type: ignore[arg-type]
                    completion_tokens=max(0, int(raw_usage.get("completion_tokens") or 0)),  # type: ignore[arg-type]
                    total_price=str(raw_usage.get("total_price") or "0"),
                    currency=str(raw_usage.get("currency") or "USD")[:16],
                    latency=max(0.0, float(raw_usage.get("latency") or 0.0)),  # type: ignore[arg-type]
                )
            settlement = self._runs.finish(
                run,
                Result(
                    terminal,
                    _json_object(request.outputs_json),
                    request.error,
                    usage=usage,
                    exceptions_count=max(0, int(request.exceptions_count)),
                ),
                trigger_delivery_id=trigger_delivery_id,
            )
            if self._on_run_finished is not None and settlement is not None and settlement.trace is not None:
                self._on_run_finished(
                    run,
                    settlement.conversation_id,
                    settlement.message_id,
                    usage.total_tokens if usage is not None else 0,
                    settlement.trace,
                )
            return rt.FinishRunResponse(stopped=settlement is not None and settlement.stopped)
