from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast, overload, override

from flask import current_app
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
from core.app.file_access import (
    DatabaseFileAccessController,
    grant_upload_file_access,
    is_retriever_segment_access_granted,
)
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.db.session_factory import session_factory
from core.helper.trace_id_helper import ParentTraceContext
from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.output_parser.structured_output import invoke_llm_with_structured_output
from core.model_context import use_credit_usage_metadata
from core.model_manager import ModelInstance, QuotaManagedModelInstance
from core.plugin.impl.exc import PluginDaemonClientSideError, PluginInvokeError
from core.plugin.impl.plugin import PluginInstaller
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from core.repositories.human_input_repository import (
    FormCreateParams,
    HumanInputFormEntity,
    HumanInputFormRepository,
    HumanInputFormRepositoryImpl,
)
from core.tools.entities.tool_entities import ToolProviderType as CoreToolProviderType
from core.tools.errors import ToolInvokeError
from core.tools.tool_engine import ToolEngine
from core.tools.tool_file_manager import ToolFileManager
from core.tools.tool_manager import ToolManager
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow.file_reference import build_file_reference
from core.workflow.nodes.human_input.entities import (
    FileInputConfig,
    FileListInputConfig,
    FormInputConfig,
    HumanInputNodeData,
)
from extensions.ext_database import db
from factories import file_factory
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities import LLMMode
from graphon.model_runtime.entities.llm_entities import (
    LLMPollingResult,
    LLMPollingStatus,
    LLMResult,
    LLMResultChunk,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import PromptMessage, PromptMessageTool
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelFeature
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.nodes.llm.runtime_protocols import (
    LLMPollingCapableProtocol,
    LLMProtocol,
    PromptMessageSerializerProtocol,
    RetrieverAttachmentLoaderProtocol,
)
from graphon.nodes.protocols import FileReferenceFactoryProtocol, HttpClientProtocol, ToolFileManagerProtocol
from graphon.nodes.runtime import ToolNodeRuntimeProtocol
from graphon.nodes.tool.exc import ToolNodeError, ToolRuntimeInvocationError, ToolRuntimeResolutionError
from graphon.nodes.tool_runtime_entities import (
    ToolRuntimeHandle,
    ToolRuntimeMessage,
    ToolRuntimeParameter,
)
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from models.dataset import SegmentAttachmentBinding
from models.model import UploadFile
from models.tools import ToolFile
from services.file_adapters import build_file_service
from services.file_service import UploadFileCreator
from services.tools.builtin_tools_manage_service import BuiltinToolManageService

from .human_input_adapter import (
    BoundRecipient,
    DeliveryChannelConfig,
    DeliveryMethodType,
    EmailDeliveryMethod,
    EmailRecipients,
    is_human_input_webapp_enabled,
    parse_human_input_delivery_methods,
)
from .system_variables import SystemVariableKey, get_system_text
from .workflow_tool_container_types import WorkflowToolContainerPayload


class PollingLLMRuntimeProtocol(Protocol):
    """Runtime capability required by the workflow polling adapter."""

    def start_llm_polling(
        self,
        *,
        provider: str,
        model: str,
        credentials: dict[str, Any],
        model_parameters: dict[str, Any],
        prompt_messages: Sequence[PromptMessage],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        json_schema: dict[str, Any] | None,
    ) -> LLMPollingResult: ...

    def check_llm_polling(
        self,
        *,
        provider: str,
        model: str,
        credentials: dict[str, Any],
        plugin_state: dict[str, JsonValue],
    ) -> LLMPollingResult: ...


if TYPE_CHECKING:
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from core.tools.__base.tool import Tool
    from core.tools.entities.tool_entities import ToolInvokeMessage as CoreToolInvokeMessage
    from core.tools.workflow_as_tool.tool import WorkflowTool
    from graphon.nodes.llm.file_saver import LLMFileSaver
    from graphon.nodes.tool.entities import ToolNodeData
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


_file_access_controller = DatabaseFileAccessController()
_file_mapping_adapter = TypeAdapter(file_factory.FileMapping)


def build_knowledge_index_files() -> UploadFileCreator:
    """Build the upload capability used by knowledge index nodes."""
    return build_file_service(session_factory=session_factory.get_session_maker())


def resolve_dify_run_context(run_context: Mapping[str, Any] | DifyRunContext) -> DifyRunContext:
    if isinstance(run_context, DifyRunContext):
        return run_context

    raw_ctx = run_context.get(DIFY_RUN_CONTEXT_KEY)
    if raw_ctx is None:
        raise ValueError(f"run_context missing required key: {DIFY_RUN_CONTEXT_KEY}")
    if isinstance(raw_ctx, DifyRunContext):
        return raw_ctx
    return DifyRunContext.model_validate(raw_ctx)


def apply_dify_debug_email_recipient(
    method: DeliveryChannelConfig,
    *,
    enabled: bool,
    actor_id: str | None,
) -> DeliveryChannelConfig:
    """Apply the Dify debugger-specific email recipient override outside `graphon`."""
    if not enabled:
        return method
    if not isinstance(method, EmailDeliveryMethod):
        return method
    if not method.config.debug_mode:
        return method

    if actor_id is None:
        debug_recipients = EmailRecipients(include_bound_group=False, items=[])
    else:
        debug_recipients = EmailRecipients(
            include_bound_group=False,
            items=[BoundRecipient(reference_id=actor_id)],
        )
    debug_config = method.config.with_recipients(debug_recipients)
    return method.model_copy(update={"config": debug_config})


class DifyFileReferenceFactory(FileReferenceFactoryProtocol):
    def __init__(
        self,
        run_context: Mapping[str, Any] | DifyRunContext,
        *,
        signed_file_url_generator: file_factory.SignedFileUrlGenerator | None = None,
    ) -> None:
        """Create a tenant-scoped factory with the default or injected URL generator.

        Preconditions: ``run_context`` contains a valid Dify context. A supplied
        signed URL generator returns an absolute URL for persisted upload files.
        Postconditions: subsequent mappings are validated against ``FileMapping``
        and resolved for the context tenant; no state is mutated by construction.
        """
        self._run_context = resolve_dify_run_context(run_context)
        self._signed_file_url_generator = signed_file_url_generator

    @override
    def build_from_mapping(self, *, mapping: Mapping[str, Any]) -> File:
        """Resolve a workflow file mapping into the graph-layer ``File``.

        Preconditions: ``mapping`` is a mapping payload and
        ``self._run_context.tenant_id`` names the owning tenant. The payload is
        validated against the product ``FileMapping`` union before file resolution.
        Postconditions: the result is a ``File`` rebuilt from the persisted record
        for that tenant, so callers never receive the raw mapping back.
        Failure behavior: an invalid mapping raises ``ValidationError``; a valid
        mapping with an unknown or inaccessible record raises ``ValueError``. No
        state is mutated on either path.
        """
        parsed_mapping = _file_mapping_adapter.validate_python(mapping)
        return file_factory.build_from_mapping(
            mapping=parsed_mapping,
            tenant_id=self._run_context.tenant_id,
            access_controller=_file_access_controller,
            signed_file_url_generator=self._signed_file_url_generator,
        )


class DifyPreparedLLM(LLMProtocol):
    """Workflow-layer adapter that hides the full `ModelInstance` API from `graphon` nodes."""

    def __init__(self, model_instance: ModelInstance, request_metadata: Mapping[str, object] | None = None) -> None:
        self._model_instance = model_instance
        self._request_metadata = request_metadata

    @property
    @override
    def provider(self) -> str:
        return self._model_instance.provider

    @property
    @override
    def model_name(self) -> str:
        return self._model_instance.model_name

    @property
    @override
    def parameters(self) -> Mapping[str, Any]:
        return self._model_instance.parameters

    @parameters.setter
    @override
    def parameters(self, value: Mapping[str, Any]) -> None:
        self._model_instance.parameters = value

    @property
    @override
    def stop(self) -> Sequence[str] | None:
        return self._model_instance.stop

    @override
    def get_model_schema(self) -> AIModelEntity:
        model_schema = self._get_provider_model_schema()
        if model_schema.features is None or ModelFeature.STRUCTURED_OUTPUT in model_schema.features:
            return model_schema
        # Graphon checks this adapter's capabilities before invocation. Dify can
        # supply structured output through a schema prompt without native support.
        # Copy the schema so provider metadata still selects the correct path.
        return model_schema.model_copy(update={"features": [*model_schema.features, ModelFeature.STRUCTURED_OUTPUT]})

    def _get_provider_model_schema(self) -> AIModelEntity:
        model_schema = cast(LargeLanguageModel, self._model_instance.model_type_instance).get_model_schema(
            self._model_instance.model_name,
            self._model_instance.credentials,
        )
        if model_schema is None:
            raise ValueError(f"Model schema not found for {self._model_instance.model_name}")
        return model_schema

    @override
    def get_llm_num_tokens(self, prompt_messages: Sequence[PromptMessage]) -> int:
        return self._model_instance.get_llm_num_tokens(prompt_messages)

    @overload
    def invoke_llm(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        stream: Literal[False],
    ) -> LLMResult: ...

    @overload
    def invoke_llm(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        stream: Literal[True],
    ) -> Generator[LLMResultChunk]: ...

    @override
    def invoke_llm(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        stream: bool,
    ) -> LLMResult | Generator[LLMResultChunk]:
        return self._model_instance.invoke_llm(
            prompt_messages=list(prompt_messages),
            model_parameters=dict(model_parameters),
            tools=list(tools or []),
            stop=list(stop or []),
            stream=stream,
            request_metadata=self._request_metadata,
        )

    @overload
    def invoke_llm_with_structured_output(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        json_schema: Mapping[str, Any],
        model_parameters: Mapping[str, Any],
        stop: Sequence[str] | None,
        stream: Literal[False],
    ) -> LLMResultWithStructuredOutput: ...

    @overload
    def invoke_llm_with_structured_output(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        json_schema: Mapping[str, Any],
        model_parameters: Mapping[str, Any],
        stop: Sequence[str] | None,
        stream: Literal[True],
    ) -> Generator[LLMResultChunkWithStructuredOutput]: ...

    @override
    def invoke_llm_with_structured_output(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        json_schema: Mapping[str, Any],
        model_parameters: Mapping[str, Any],
        stop: Sequence[str] | None,
        stream: bool,
    ) -> LLMResultWithStructuredOutput | Generator[LLMResultChunkWithStructuredOutput]:
        return invoke_llm_with_structured_output(
            provider=self.provider,
            model_schema=self._get_provider_model_schema(),
            model_instance=self._model_instance,
            prompt_messages=prompt_messages,
            json_schema=json_schema,
            model_parameters=model_parameters,
            stop=list(stop or []),
            stream=stream,
            request_metadata=self._request_metadata,
        )

    @override
    def is_structured_output_parse_error(self, error: Exception) -> bool:
        return isinstance(error, OutputParserError)

    def finalize_llm_polling(self) -> None:
        """Finalize resources held by a polling invocation, if any."""


class DifyPreparedPollingLLM(DifyPreparedLLM, LLMPollingCapableProtocol):
    """Prepared workflow LLM adapter that exposes Graphon's polling protocol."""

    @override
    def get_model_schema(self) -> AIModelEntity:
        # Polling passes the schema directly to the plugin and has no prompt fallback.
        return self._get_provider_model_schema()

    def __init__(self, model_instance: ModelInstance, request_metadata: Mapping[str, object] | None = None) -> None:
        super().__init__(model_instance, request_metadata=request_metadata)
        model_type_instance = cast(LargeLanguageModel, model_instance.model_type_instance)
        self._polling_runtime = cast(PollingLLMRuntimeProtocol, model_type_instance.model_runtime)
        self._polling_quota_reservation = None

    @override
    def finalize_llm_polling(self) -> None:
        reservation = self._polling_quota_reservation
        self._polling_quota_reservation = None
        if reservation is not None:
            QuotaManagedModelInstance.release_quota_safely(reservation)

    def _finalize_polling_result(self, polling_result: LLMPollingResult) -> LLMPollingResult:
        """Settle terminal usage before moderating successful output, including immediate success.

        RUNNING results remain unchanged. Rejected successful output is never
        delivered, but already consumed quota remains committed. Non-quota models
        use the same policy, and backend failures propagate without approval.
        """
        reservation = self._polling_quota_reservation
        if polling_result.status == LLMPollingStatus.RUNNING:
            return polling_result

        try:
            if polling_result.status == LLMPollingStatus.SUCCEEDED:
                if polling_result.result is None:
                    raise ValueError("A successful LLM polling result must include a model result.")
                if reservation is not None:
                    reservation.commit(polling_result.result.usage)
                if self._model_instance.moderation is not None:
                    self._model_instance.moderation.check_result(polling_result.result)
            elif reservation is not None:
                reservation.release()
        except Exception:
            if reservation is not None:
                QuotaManagedModelInstance.release_quota_safely(reservation)
            raise
        finally:
            self._polling_quota_reservation = None

        return polling_result

    @override
    def start_llm_polling(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        json_schema: Mapping[str, Any] | None,
    ) -> LLMPollingResult:
        """Check assembly-bound input policy before reserving quota or submitting a polling task.

        Previous task resources are finalized first. Rejected input submits no
        new task and creates no new reservation; terminal output is checked after
        accounting and before delivery. Submission and moderation failures propagate.
        """
        self.finalize_llm_polling()

        if self._model_instance.moderation is not None:
            self._model_instance.moderation.check_inputs(prompt_messages)

        if isinstance(self._model_instance, QuotaManagedModelInstance):
            self._polling_quota_reservation = self._model_instance._reserve_quota_for_request(self._request_metadata)

        try:
            polling_result = self._polling_runtime.start_llm_polling(
                provider=self.provider,
                model=self.model_name,
                credentials=self._model_instance.credentials,
                prompt_messages=prompt_messages,
                model_parameters=dict(model_parameters),
                tools=tools,
                stop=stop,
                json_schema=dict(json_schema) if json_schema is not None else None,
            )
            return self._finalize_polling_result(polling_result)
        except Exception:
            self.finalize_llm_polling()
            raise

    @override
    def check_llm_polling(
        self,
        *,
        plugin_state: Mapping[str, JsonValue],
    ) -> LLMPollingResult:
        """Poll an existing task and deliver only approved successful results after quota settlement.

        RUNNING results pass through unchanged. Polling and moderation failures
        propagate, releasing only outstanding quota rather than refunding a
        successful model invocation whose output was rejected.
        """
        try:
            polling_result = self._polling_runtime.check_llm_polling(
                provider=self.provider,
                model=self.model_name,
                credentials=self._model_instance.credentials,
                plugin_state=dict(plugin_state),
            )
            return self._finalize_polling_result(polling_result)
        except Exception:
            self.finalize_llm_polling()
            raise


class DifyPromptMessageSerializer(PromptMessageSerializerProtocol):
    @override
    def serialize(
        self,
        *,
        model_mode: LLMMode,
        prompt_messages: Sequence[PromptMessage],
    ) -> Any:
        return PromptMessageUtil.prompt_messages_to_prompt_for_saving(
            model_mode=model_mode,
            prompt_messages=prompt_messages,
        )


class DifyRetrieverAttachmentLoader(RetrieverAttachmentLoaderProtocol):
    """Resolve retriever attachments through Dify persistence and return graph file references."""

    _segment_access_checker: Callable[[str], bool] | None

    def __init__(
        self,
        *,
        file_reference_factory: FileReferenceFactoryProtocol,
        segment_access_checker: Callable[[str], bool] | None = None,
    ) -> None:
        self._file_reference_factory = file_reference_factory
        self._segment_access_checker = segment_access_checker

    @override
    def load(self, *, segment_id: str) -> Sequence[File]:
        if not is_retriever_segment_access_granted(segment_id):
            return []
        if self._segment_access_checker is not None and not self._segment_access_checker(segment_id):
            return []

        with Session(db.engine, expire_on_commit=False) as session:
            attachments_with_bindings = session.execute(
                select(SegmentAttachmentBinding, UploadFile)
                .join(UploadFile, UploadFile.id == SegmentAttachmentBinding.attachment_id)
                .where(SegmentAttachmentBinding.segment_id == segment_id)
            ).all()

        grant_upload_file_access(str(upload_file.id) for _, upload_file in attachments_with_bindings)
        return [
            self._file_reference_factory.build_from_mapping(
                mapping={
                    "id": upload_file.id,
                    "filename": upload_file.name,
                    "extension": "." + upload_file.extension,
                    "mime_type": upload_file.mime_type,
                    "type": FileType.IMAGE,
                    "transfer_method": FileTransferMethod.LOCAL_FILE,
                    "remote_url": upload_file.source_url,
                    "reference": build_file_reference(record_id=str(upload_file.id)),
                    "size": upload_file.size,
                }
            )
            for _, upload_file in attachments_with_bindings
        ]


class ToolFileStore(Protocol):
    """Tool-file storage capabilities required by :class:`DifyToolFileManager`.

    Production passes the storage owner (:class:`core.tools.tool_file_manager.ToolFileManager`).
    Tests pass an in-memory implementation of this protocol instead of patching
    the production class, so the adapter is exercised through its real seam.
    """

    def create_file_by_raw(
        self,
        *,
        user_id: str,
        tenant_id: str,
        conversation_id: str | None,
        file_binary: bytes,
        mimetype: str,
        filename: str | None = None,
    ) -> ToolFile: ...

    def get_file_generator_by_tool_file_id(self, tool_file_id: str) -> tuple[Generator[bytes] | None, File | None]: ...


class DifyToolFileManager(ToolFileManagerProtocol):
    """Workflow adapter that resolves conversation scope outside `graphon`."""

    _conversation_id_getter: Callable[[], str | None] | None

    def __init__(
        self,
        run_context: Mapping[str, Any] | DifyRunContext,
        *,
        conversation_id_getter: Callable[[], str | None] | None = None,
        tool_file_store: ToolFileStore | None = None,
    ) -> None:
        self._run_context = resolve_dify_run_context(run_context)
        self._store: ToolFileStore = tool_file_store if tool_file_store is not None else ToolFileManager()
        self._conversation_id_getter = conversation_id_getter

    @override
    def create_file_by_raw(
        self,
        *,
        file_binary: bytes,
        mimetype: str,
        filename: str | None = None,
    ) -> Any:
        conversation_id = self._conversation_id_getter() if self._conversation_id_getter is not None else None
        return self._store.create_file_by_raw(
            user_id=self._run_context.user_id,
            tenant_id=self._run_context.tenant_id,
            conversation_id=conversation_id,
            file_binary=file_binary,
            mimetype=mimetype,
            filename=filename,
        )

    @override
    def get_file_generator_by_tool_file_id(self, tool_file_id: str) -> tuple[Generator[bytes] | None, File | None]:
        return self._store.get_file_generator_by_tool_file_id(tool_file_id)


@dataclass(frozen=True, slots=True)
class _WorkflowToolRuntimeSpec:
    provider_type: CoreToolProviderType
    provider_id: str
    tool_name: str
    tool_configurations: dict[str, Any]
    credential_id: str | None = None


@dataclass(frozen=True, slots=True)
class _WorkflowToolRuntimeBinding:
    """Workflow-private runtime state stored inside the opaque graph handle.

    The binding keeps conversation scope in `core.workflow` while `graphon`
    continues to treat the handle as an opaque token.
    """

    tool: Tool
    conversation_id: str | None = None
    parent_trace_context: ParentTraceContext | None = None
    trace_session_id: str | None = None


class DifyToolNodeRuntime(ToolNodeRuntimeProtocol):
    def __init__(
        self,
        run_context: Mapping[str, Any] | DifyRunContext,
        *,
        knowledge_retrieval: KnowledgeRetriever,
        session_maker: sessionmaker[Session] | None = None,
        execution_driver: WorkflowRunDriver | None = None,
        workflow_tools: Mapping[str, WorkflowTool] | None = None,
        signed_file_url_generator: file_factory.SignedFileUrlGenerator | None = None,
        graph: Mapping[str, Any] | None = None,
        workflow_id: str | None = None,
    ) -> None:
        """Build a tool runtime with its tenant-scoped file-reference factory.

        Preconditions: ``run_context`` is a valid Dify run context; an optional
        signed URL generator returns an absolute URL for persisted upload files.
        Postconditions: file mappings validate and resolve within the run tenant;
        existing runtime dependencies retain their default behavior when omitted.
        """
        self._run_context = resolve_dify_run_context(run_context)
        self._file_reference_factory = DifyFileReferenceFactory(
            self._run_context,
            signed_file_url_generator=signed_file_url_generator,
        )
        self._session_maker = session_maker
        self._graph = deepcopy(graph) if graph is not None else None
        self._workflow_id = workflow_id
        self._execution_driver = execution_driver
        self._knowledge_retrieval = knowledge_retrieval
        self._workflow_tools = workflow_tools if workflow_tools is not None else {}

    @property
    def file_reference_factory(self) -> FileReferenceFactoryProtocol:
        return self._file_reference_factory

    @override
    def build_file_reference(self, *, mapping: Mapping[str, Any]) -> File:
        """Delegate a tool-produced file mapping to the file reference factory.

        Preconditions and postconditions are those of
        ``DifyFileReferenceFactory.build_from_mapping``: the returned value is a
        ``File``, never the mapping itself; invalid mapping shapes raise
        ``ValidationError`` and unresolved records raise ``ValueError``.
        """
        return self._file_reference_factory.build_from_mapping(mapping=mapping)

    @override
    def get_runtime(
        self,
        *,
        node_id: str,
        node_data: ToolNodeData,
        variable_pool,
        node_execution_id: str | None = None,
    ) -> ToolRuntimeHandle:
        source = node_data.get("credential_source", "workspace")
        if source == "workspace":
            try:
                tool_runtime = ToolManager.get_workflow_tool_runtime(
                    self._run_context.tenant_id,
                    self._run_context.app_id,
                    node_id,
                    self._build_tool_runtime_spec(node_data),
                    self._run_context.user_id,
                    self._run_context.invoke_from,
                    variable_pool,
                    execution_driver=self._execution_driver,
                    knowledge_retrieval=self._knowledge_retrieval,
                    workflow_tool_definition=(
                        self._workflow_tools.get(node_data.provider_id)
                        if self._is_workflow_tool_provider(node_data)
                        else None
                    ),
                )
            except ToolNodeError:
                raise
            except Exception as exc:
                raise ToolRuntimeResolutionError(str(exc)) from exc
        else:
            from extensions.application_services.end_user_connections import get_tool_runtime

            if source not in ("end_user", "reuse_node") or self._graph is None or self._workflow_id is None:
                raise ToolRuntimeResolutionError("Tool authentication requires its execution graph.")
            tool_runtime = get_tool_runtime(
                run_context=self._run_context,
                workflow_id=self._workflow_id,
                graph=self._graph,
                node_id=node_id,
                spec=self._build_tool_runtime_spec(node_data),
                variable_pool=variable_pool,
                execution_driver=self._execution_driver,
                workflow_tool_definition=(
                    self._workflow_tools.get(node_data.provider_id)
                    if self._is_workflow_tool_provider(node_data)
                    else None
                ),
                knowledge_retrieval=self._knowledge_retrieval,
            )

        tool_runtime.runtime.dify_run_context = self._run_context

        conversation_id = (
            None if variable_pool is None else get_system_text(variable_pool, SystemVariableKey.CONVERSATION_ID)
        )
        parent_trace_context: ParentTraceContext | None = None
        trace_session_id: str | None = None
        if self._is_workflow_tool_provider(node_data):
            outer_workflow_run_id = (
                None
                if variable_pool is None
                else get_system_text(variable_pool, SystemVariableKey.WORKFLOW_EXECUTION_ID)
            )
            if isinstance(outer_workflow_run_id, str) and isinstance(node_execution_id, str):
                parent_trace_context = ParentTraceContext(
                    parent_workflow_run_id=outer_workflow_run_id,
                    parent_node_execution_id=node_execution_id,
                )
            if isinstance(self._run_context.trace_session_id, str) and self._run_context.trace_session_id:
                trace_session_id = self._run_context.trace_session_id
        return ToolRuntimeHandle(
            raw=_WorkflowToolRuntimeBinding(
                tool=tool_runtime,
                conversation_id=conversation_id,
                parent_trace_context=parent_trace_context,
                trace_session_id=trace_session_id,
            )
        )

    @override
    def get_runtime_parameters(
        self,
        *,
        tool_runtime: ToolRuntimeHandle,
    ) -> Sequence[ToolRuntimeParameter]:
        tool = self._tool_from_handle(tool_runtime)
        return [
            ToolRuntimeParameter(name=parameter.name, required=parameter.required)
            for parameter in (tool.get_merged_runtime_parameters() or [])
        ]

    @override
    def invoke(
        self,
        *,
        tool_runtime: ToolRuntimeHandle,
        tool_parameters: Mapping[str, Any],
        workflow_call_depth: int,
        provider_name: str,
    ) -> Generator[ToolRuntimeMessage]:
        runtime_binding = self._binding_from_handle(tool_runtime)
        tool = runtime_binding.tool
        callback = DifyWorkflowCallbackHandler()
        if runtime_binding.parent_trace_context and hasattr(tool, "set_parent_trace_context"):
            tool.set_parent_trace_context(
                parent_workflow_run_id=runtime_binding.parent_trace_context.parent_workflow_run_id,
                parent_node_execution_id=runtime_binding.parent_trace_context.parent_node_execution_id,
            )
        elif hasattr(tool, "clear_parent_trace_context"):
            tool.clear_parent_trace_context()
        if runtime_binding.trace_session_id and hasattr(tool, "set_trace_session_id"):
            tool.set_trace_session_id(runtime_binding.trace_session_id)
        elif hasattr(tool, "clear_trace_session_id"):
            tool.clear_trace_session_id()

        try:
            request_metadata = (
                {"app_type": self._run_context.app_type} if self._run_context.app_type is not None else None
            )
            with use_credit_usage_metadata(request_metadata):
                session_maker = self._session_maker or session_factory.get_session_maker()
                with session_maker.begin() as session:
                    messages = ToolEngine.generic_invoke(
                        session=session,
                        tool=tool,
                        tool_parameters=dict(tool_parameters),
                        user_id=self._run_context.user_id,
                        workflow_tool_callback=callback,
                        workflow_call_depth=workflow_call_depth,
                        app_id=self._run_context.app_id,
                        conversation_id=runtime_binding.conversation_id,
                    )
                    transformed_messages = ToolFileMessageTransformer.transform_tool_invoke_messages(
                        messages=messages,
                        user_id=self._run_context.user_id,
                        tenant_id=self._run_context.tenant_id,
                        conversation_id=runtime_binding.conversation_id,
                    )
                    yield from self._adapt_messages(transformed_messages, provider_name=provider_name)
        except Exception as exc:
            raise self._map_invocation_exception(exc, provider_name=provider_name) from exc

    @override
    def get_usage(
        self,
        *,
        tool_runtime: ToolRuntimeHandle,
    ) -> LLMUsage:
        latest = getattr(self._binding_from_handle(tool_runtime).tool, "latest_usage", None)
        if isinstance(latest, LLMUsage):
            return latest
        if isinstance(latest, dict):
            return LLMUsage.model_validate(latest)
        return LLMUsage.empty_usage()

    def build_workflow_tool_container_payload(
        self,
        *,
        tool_runtime: ToolRuntimeHandle,
        tool_parameters: Mapping[str, Any],
        inputs_for_log: Mapping[str, Any],
        workflow_call_depth: int,
    ) -> WorkflowToolContainerPayload:
        """Prepare a serializable request for Engine-owned Workflow Tool execution."""
        from core.tools.workflow_as_tool.tool import WorkflowTool

        tool = self._binding_from_handle(tool_runtime).tool
        if not isinstance(tool, WorkflowTool):
            raise ToolRuntimeResolutionError("resolved tool is not a Workflow Tool")

        inputs, system_files = tool.prepare_container_inputs(tool_parameters)
        json_inputs = WorkflowRuntimeTypeConverter().to_json_encodable(
            {
                "inputs": inputs,
                "system_files": system_files,
                "inputs_for_log": dict(inputs_for_log),
            }
        )
        return WorkflowToolContainerPayload(
            source_app_id=tool.workflow_app_id,
            source_workflow_id=tool.workflow_id,
            source_workflow_version=tool.version,
            inputs=json_inputs["inputs"],
            system_files=json_inputs["system_files"],
            inputs_for_log=json_inputs["inputs_for_log"],
            call_depth=workflow_call_depth + 1,
        )

    def resolve_provider_icons(
        self,
        *,
        provider_name: str,
        default_icon: str | None = None,
    ) -> tuple[str | Mapping[str, str] | None, str | Mapping[str, str] | None]:
        icon: str | Mapping[str, str] | None = default_icon
        icon_dark: str | Mapping[str, str] | None = None

        manager = PluginInstaller()
        plugins = manager.list_plugins(self._run_context.tenant_id)
        try:
            current_plugin = next(plugin for plugin in plugins if f"{plugin.plugin_id}/{plugin.name}" == provider_name)
            icon = current_plugin.declaration.icon
        except StopIteration:
            pass

        try:
            builtin_tool = next(
                provider
                for provider in BuiltinToolManageService.list_builtin_tools(
                    self._run_context.user_id,
                    self._run_context.tenant_id,
                )
                if provider.name == provider_name
            )
            icon = builtin_tool.icon
            icon_dark = builtin_tool.icon_dark
        except StopIteration:
            pass

        return icon, icon_dark

    @staticmethod
    def _tool_from_handle(tool_runtime: ToolRuntimeHandle) -> Tool:
        return DifyToolNodeRuntime._binding_from_handle(tool_runtime).tool

    @staticmethod
    def _binding_from_handle(tool_runtime: ToolRuntimeHandle) -> _WorkflowToolRuntimeBinding:
        if isinstance(tool_runtime.raw, _WorkflowToolRuntimeBinding):
            return tool_runtime.raw
        return _WorkflowToolRuntimeBinding(tool=cast("Tool", tool_runtime.raw))

    @staticmethod
    def _build_tool_runtime_spec(node_data: ToolNodeData) -> _WorkflowToolRuntimeSpec:
        tool_configurations = dict(node_data.tool_configurations)
        tool_configurations.update(
            {name: tool_input.model_dump(mode="python") for name, tool_input in node_data.tool_parameters.items()}
        )
        return _WorkflowToolRuntimeSpec(
            provider_type=CoreToolProviderType(node_data.provider_type.value),
            provider_id=node_data.provider_id,
            tool_name=node_data.tool_name,
            tool_configurations=tool_configurations,
            credential_id=node_data.credential_id,
        )

    @staticmethod
    def _is_workflow_tool_provider(node_data: ToolNodeData) -> bool:
        return node_data.provider_type.value == CoreToolProviderType.WORKFLOW.value

    def _adapt_messages(
        self,
        messages: Generator[CoreToolInvokeMessage],
        *,
        provider_name: str,
    ) -> Generator[ToolRuntimeMessage]:
        try:
            for message in messages:
                yield self._convert_message(message)
        except Exception as exc:
            raise self._map_invocation_exception(exc, provider_name=provider_name) from exc

    def _convert_message(self, message: CoreToolInvokeMessage) -> ToolRuntimeMessage:
        graph_message_type = ToolRuntimeMessage.MessageType(message.type.value)
        graph_message = self._convert_message_payload(message.message)
        graph_meta = message.meta.copy() if message.meta is not None else None
        return ToolRuntimeMessage(type=graph_message_type, message=graph_message, meta=graph_meta)

    def _convert_message_payload(
        self,
        message: CoreToolInvokeMessage.TextMessage
        | CoreToolInvokeMessage.JsonMessage
        | CoreToolInvokeMessage.BlobChunkMessage
        | CoreToolInvokeMessage.BlobMessage
        | CoreToolInvokeMessage.LogMessage
        | CoreToolInvokeMessage.FileMessage
        | CoreToolInvokeMessage.VariableMessage
        | CoreToolInvokeMessage.RetrieverResourceMessage
        | None,
    ) -> (
        ToolRuntimeMessage.TextMessage
        | ToolRuntimeMessage.JsonMessage
        | ToolRuntimeMessage.BlobChunkMessage
        | ToolRuntimeMessage.BlobMessage
        | ToolRuntimeMessage.LogMessage
        | ToolRuntimeMessage.FileMessage
        | ToolRuntimeMessage.VariableMessage
        | ToolRuntimeMessage.RetrieverResourceMessage
        | None
    ):
        if message is None:
            return None

        from core.tools.entities.tool_entities import ToolInvokeMessage as CoreToolInvokeMessage

        match message:
            case CoreToolInvokeMessage.TextMessage():
                return ToolRuntimeMessage.TextMessage(text=message.text)
            case CoreToolInvokeMessage.JsonMessage():
                return ToolRuntimeMessage.JsonMessage(
                    json_object=message.json_object,
                    suppress_output=message.suppress_output,
                )
            case CoreToolInvokeMessage.BlobMessage():
                return ToolRuntimeMessage.BlobMessage(blob=message.blob)
            case CoreToolInvokeMessage.BlobChunkMessage():
                return ToolRuntimeMessage.BlobChunkMessage(
                    id=message.id,
                    sequence=message.sequence,
                    total_length=message.total_length,
                    blob=message.blob,
                    end=message.end,
                )
            case CoreToolInvokeMessage.FileMessage():
                return ToolRuntimeMessage.FileMessage(file_marker=message.file_marker)
            case CoreToolInvokeMessage.VariableMessage():
                return ToolRuntimeMessage.VariableMessage(
                    variable_name=message.variable_name,
                    variable_value=message.variable_value,
                    stream=message.stream,
                )
            case CoreToolInvokeMessage.LogMessage():
                return ToolRuntimeMessage.LogMessage(
                    id=message.id,
                    label=message.label,
                    parent_id=message.parent_id,
                    error=message.error,
                    status=ToolRuntimeMessage.LogMessage.LogStatus(message.status.value),
                    data=dict(message.data),
                    metadata=dict(message.metadata),
                )
            case CoreToolInvokeMessage.RetrieverResourceMessage():
                retriever_resources = [
                    resource.model_dump() if hasattr(resource, "model_dump") else dict(resource)
                    for resource in message.retriever_resources
                ]
                return ToolRuntimeMessage.RetrieverResourceMessage(
                    retriever_resources=retriever_resources,
                    context=message.context,
                )
            case _:
                raise TypeError(f"unsupported tool message payload: {type(message).__name__}")

    @staticmethod
    def _map_invocation_exception(exc: Exception, *, provider_name: str) -> ToolNodeError:
        match exc:
            case ToolNodeError():
                return exc
            case PluginInvokeError():
                return ToolRuntimeInvocationError(exc.to_user_friendly_error(plugin_name=provider_name))
            case PluginDaemonClientSideError():
                return ToolRuntimeInvocationError(f"Failed to invoke tool, error: {exc.description}")
            case ToolInvokeError():
                return ToolRuntimeInvocationError(f"Failed to invoke tool {provider_name}: {exc}")
            case _:
                return ToolRuntimeInvocationError(str(exc))


class DifyHumanInputNodeRuntime:
    def __init__(
        self,
        run_context: Mapping[str, Any] | DifyRunContext,
        *,
        workflow_execution_id_getter: Callable[[], str | None] | None = None,
        conversation_id_getter: Callable[[], str | None] | None = None,
        form_repository: HumanInputFormRepository | None = None,
    ) -> None:
        self._run_context = resolve_dify_run_context(run_context)
        self._workflow_execution_id_getter = workflow_execution_id_getter
        self._conversation_id_getter = conversation_id_getter
        self._form_repository = form_repository
        self._file_reference_factory = DifyFileReferenceFactory(self._run_context)

    def _invoke_source(self) -> str:
        invoke_from = self._run_context.invoke_from
        if isinstance(invoke_from, str):
            return invoke_from
        if isinstance(invoke_from, Enum):
            return str(invoke_from.value)
        return str(invoke_from)

    def _resolve_delivery_methods(self, *, node_data: HumanInputNodeData) -> Sequence[DeliveryChannelConfig]:
        invoke_source = self._invoke_source()
        methods = [method for method in parse_human_input_delivery_methods(node_data) if method.enabled]
        if invoke_source in {"debugger", "explore"}:
            methods = [method for method in methods if method.type != DeliveryMethodType.WEBAPP]
        return [
            apply_dify_debug_email_recipient(
                method,
                enabled=invoke_source == "debugger",
                actor_id=self._run_context.user_id,
            )
            for method in methods
        ]

    def _display_in_ui(self, *, node_data: HumanInputNodeData) -> bool:
        if self._invoke_source() == "debugger":
            return True
        return is_human_input_webapp_enabled(node_data)

    def build_form_repository(self) -> HumanInputFormRepository:
        if self._form_repository is not None:
            return self._form_repository

        return self._build_form_repository()

    def _build_form_repository(self) -> HumanInputFormRepository:
        invoke_source = self._invoke_source()
        return HumanInputFormRepositoryImpl(
            tenant_id=self._run_context.tenant_id,
            app_id=self._run_context.app_id,
            workflow_execution_id=self._workflow_execution_id_getter() if self._workflow_execution_id_getter else None,
            invoke_source=invoke_source,
            submission_actor_id=self._run_context.user_id if invoke_source in {"debugger", "explore"} else None,
        )

    def with_form_repository(self, form_repository: HumanInputFormRepository) -> DifyHumanInputNodeRuntime:
        return DifyHumanInputNodeRuntime(
            self._run_context,
            workflow_execution_id_getter=self._workflow_execution_id_getter,
            conversation_id_getter=self._conversation_id_getter,
            form_repository=form_repository,
        )

    def get_form(self, *, node_id: str) -> HumanInputFormEntity | None:
        repo = self.build_form_repository()
        return repo.get_form(node_id)

    def restore_submitted_data(
        self,
        *,
        inputs: Sequence[FormInputConfig],
        submitted_data: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        restored_data: dict[str, Any] = dict(submitted_data)
        for input_config in inputs:
            output_variable_name = input_config.output_variable_name
            if output_variable_name not in submitted_data:
                continue
            restored_data[output_variable_name] = self._restore_submitted_value(
                input_config=input_config,
                value=submitted_data[output_variable_name],
            )
        return restored_data

    def create_form(
        self,
        *,
        node_id: str,
        node_data: HumanInputNodeData,
        rendered_content: str,
        resolved_default_values: Mapping[str, Any],
    ) -> HumanInputFormEntity:
        repo = self.build_form_repository()
        params = FormCreateParams(
            workflow_execution_id=self._workflow_execution_id_getter() if self._workflow_execution_id_getter else None,
            # A chatflow (advanced-chat) run carries a conversation; tag the form with
            # it too so it is queryable per conversation. None for a pure workflow run.
            conversation_id=self._conversation_id_getter() if self._conversation_id_getter else None,
            node_id=node_id,
            form_config=node_data,
            rendered_content=rendered_content,
            delivery_methods=self._resolve_delivery_methods(node_data=node_data),
            display_in_ui=self._display_in_ui(node_data=node_data),
            resolved_default_values=resolved_default_values,
        )
        return repo.create_form(params)

    def _restore_submitted_value(
        self,
        *,
        input_config: FormInputConfig,
        value: Any,
    ) -> Any:
        if isinstance(input_config, FileInputConfig):
            return self._restore_submitted_file_value(
                output_variable_name=input_config.output_variable_name,
                value=value,
            )
        if isinstance(input_config, FileListInputConfig):
            return self._restore_submitted_file_list_value(
                output_variable_name=input_config.output_variable_name,
                value=value,
            )
        return value

    def _restore_submitted_file_value(
        self,
        *,
        output_variable_name: str,
        value: Any,
    ) -> Any:
        if not isinstance(value, Mapping):
            msg = (
                "HumanInput file submission must be persisted as a mapping, "
                f"output_variable_name={output_variable_name}"
            )
            raise ValueError(msg)
        return self._file_reference_factory.build_from_mapping(mapping=value)

    def _restore_submitted_file_list_value(
        self,
        *,
        output_variable_name: str,
        value: Any,
    ) -> list[Any]:
        if not isinstance(value, list):
            msg = (
                "HumanInput file-list submission must be persisted as a list, "
                f"output_variable_name={output_variable_name}"
            )
            raise ValueError(msg)
        if any(not isinstance(item, Mapping) for item in value):
            msg = f"HumanInput file-list submission must contain mappings, output_variable_name={output_variable_name}"
            raise ValueError(msg)
        return [self._file_reference_factory.build_from_mapping(mapping=item) for item in value]


def build_dify_llm_file_saver(
    *,
    run_context: Mapping[str, Any] | DifyRunContext,
    http_client: HttpClientProtocol,
    conversation_id_getter: Callable[[], str | None] | None = None,
) -> LLMFileSaver:
    from graphon.nodes.llm.file_saver import FileSaverImpl

    return FileSaverImpl(
        tool_file_manager=DifyToolFileManager(run_context, conversation_id_getter=conversation_id_getter),
        file_reference_factory=DifyFileReferenceFactory(run_context),
        http_client=http_client,
    )


def build_knowledge_fs_node_dependencies() -> dict[str, object]:
    """Resolve the retrieval capabilities registered by the application composition root."""
    factory = cast(Callable[[], dict[str, object]], current_app.extensions["knowledge_fs_node_dependencies"])
    return factory()
