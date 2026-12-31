"""Local CE runtime host authenticated with the API's configured INNER_API_KEY."""

import argparse
import hashlib
import ipaddress
import json
import logging
import threading
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import grpc
import httpx
from dify_runner_core.constants import MetadataFilteringMode
from flask import Flask
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app_factory import create_app
from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.helper.code_executor.code_executor import CodeExecutionError, CodeExecutor
from core.helper.ssrf_proxy import MaxRetriesExceededError, make_request
from core.model_manager import ModelManager
from core.moderation.base import ModerationAction
from core.moderation.factory import ModerationFactory
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolInvokeMessage, ToolProviderType
from core.tools.errors import ToolSSRFError
from core.tools.tool_engine import ToolEngine
from core.tools.tool_manager import ToolManager
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from core.workflow.template_rendering import CodeExecutorJinja2TemplateRenderer
from extensions import ext_database
from extensions.application_services.app_runtime import build_runtime_server
from extensions.ext_application_services import application_services
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    AudioPromptMessageContent,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessage,
    PromptMessageContentUnionTypes,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
    VideoPromptMessageContent,
)
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.nodes.code.entities import CodeLanguage
from graphon.nodes.llm.entities import ModelConfig
from graphon.template_rendering import TemplateRenderError
from models.dataset import DatasetMetadata
from models.workflow import Workflow
from repositories.app_runtime.scope import run_message_scope, run_owner
from repositories.conversation_access import tenant_conversation_scope
from services.app_runtime import (
    AgentNodeEventData,
    ChatModel,
    ExecuteCode,
    HttpProxy,
    HttpProxyRequestData,
    HttpProxyResponseData,
    KnowledgeHit,
    KnowledgeSearch,
    KnowledgeV2ResultData,
    ListMetadataFieldsFn,
    Message,
    MetadataFieldData,
    MissingPublicationError,
    ModelChunkData,
    ModerateInputFn,
    ModerateOutputFn,
    ModerateResult,
    RenderTemplate,
    RetrieveKnowledge,
    RetrieveKnowledgeV2Fn,
    Run,
    RuntimeExecutionError,
    StoredFileData,
    StreamAgentNodeFn,
    StreamTool,
    TextTool,
    ToolOutputEvent,
    UnsupportedWorkflowError,
    WriteToolFileFn,
    is_supported_agent_node,
)
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, RetrievalMode
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.retrieval.retrieval import KnowledgeRetriever


def _is_loopback_host(host: str) -> bool:
    cleaned = host.strip("[]")
    if cleaned == "localhost":
        return True
    with suppress(ValueError):
        return ipaddress.ip_address(cleaned).is_loopback
    return False


def main() -> None:
    """Use the API database configuration and bind loopback or an isolated/TLS runtime listener."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=50052)
    parser.add_argument("--tls-cert", default="")
    parser.add_argument("--tls-key", default="")
    parser.add_argument("--allow-insecure", action="store_true")
    args = parser.parse_args()
    if not 0 < args.port <= 65535:
        parser.error("Invalid port")
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("Both --tls-cert and --tls-key must be set together")
    if not args.tls_cert and not args.allow_insecure and not _is_loopback_host(args.listen):
        parser.error("Non-loopback --listen requires --tls-cert/--tls-key or --allow-insecure")
    _, app = create_app()
    with app.app_context():
        sessions = sessionmaker(ext_database.db.engine, expire_on_commit=False)
        retrieve = build_search(app, application_services().knowledge.retrieval)

    def _to_prompt_messages(messages: list[Message]) -> list[PromptMessage]:
        content_types = {
            "text": TextPromptMessageContent,
            "image": ImagePromptMessageContent,
            "audio": AudioPromptMessageContent,
            "video": VideoPromptMessageContent,
            "document": DocumentPromptMessageContent,
        }
        result: list[PromptMessage] = []
        for msg in messages:
            if msg.content is None:
                content: str | list[PromptMessageContentUnionTypes] = ""
            elif isinstance(msg.content, str):
                content = msg.content
            else:
                parts: list[PromptMessageContentUnionTypes] = []
                for raw in msg.content:
                    part_type = content_types.get(str(raw.get("type", "text")), TextPromptMessageContent)
                    parts.append(part_type.model_validate(raw))
                content = parts
            if msg.role.value == "system":
                result.append(SystemPromptMessage(content=content, name=msg.name))
            elif msg.role.value == "user":
                result.append(UserPromptMessage(content=content, name=msg.name))
            elif msg.role.value == "assistant":
                parsed_calls = (
                    [AssistantPromptMessage.ToolCall.model_validate(tc) for tc in msg.tool_calls]
                    if msg.tool_calls
                    else []
                )
                result.append(
                    AssistantPromptMessage(
                        content=content,
                        name=msg.name,
                        tool_calls=parsed_calls,
                        opaque_body=msg.opaque_body,
                    )
                )
            elif msg.role.value == "tool":
                result.append(
                    ToolPromptMessage(
                        content=content,
                        tool_call_id=msg.tool_call_id or "",
                        name=msg.name,
                    )
                )
        return result

    def stream_model(run: Run, model: ChatModel, messages: list[Message]) -> Iterator[str | ModelChunkData]:
        """Resolve provider credentials in the API application context; stream text, tool calls, and usage."""
        tenant = run.revision.tenant_id
        with app.app_context():
            instance = ModelManager.for_tenant(tenant, run.end_user_id).get_model_instance(
                tenant, model.provider, ModelType.LLM, model.name
            )
            params = dict(model.completion_params)
            extra_params = model.runtime_options.get("model_parameters")
            if isinstance(extra_params, dict):
                params.update(extra_params)
            for opt_key in ("tool_choice", "parallel_tool_calls", "prompt_cache_key"):
                if opt_key in model.runtime_options and model.runtime_options[opt_key] is not None:
                    params[opt_key] = model.runtime_options[opt_key]
            stop = TypeAdapter(list[str] | None).validate_python(
                model.runtime_options.get("stop") if "stop" in model.runtime_options else params.pop("stop", None)
            )
            raw_tools = model.runtime_options.get("tools")
            tools = (
                [PromptMessageTool.model_validate(t) for t in raw_tools]
                if isinstance(raw_tools, list) and raw_tools
                else None
            )
            json_schema = model.runtime_options.get("json_schema")
            if isinstance(json_schema, dict):
                params["response_format"] = "json_schema"
                params["json_schema"] = json_schema
            for chunk in instance.invoke_llm(
                prompt_messages=_to_prompt_messages(messages),
                model_parameters=params,
                tools=tools,
                stop=stop,
                stream=True,
            ):
                text_parts: list[str] = []
                content = chunk.delta.message.content
                if isinstance(content, str):
                    if content:
                        text_parts.append(content)
                elif isinstance(content, list):
                    for part in content:
                        if isinstance(part, TextPromptMessageContent) and part.data:
                            text_parts.append(part.data)
                tool_calls = (
                    [tc.model_dump(mode="json") for tc in chunk.delta.message.tool_calls]
                    if chunk.delta.message.tool_calls
                    else None
                )
                opaque_body = chunk.delta.message.opaque_body
                usage: dict[str, JsonValue] | None = None
                if chunk.delta.usage is not None:
                    u = chunk.delta.usage
                    usage = {
                        "prompt_tokens": u.prompt_tokens,
                        "prompt_unit_price": str(u.prompt_unit_price),
                        "prompt_price_unit": str(u.prompt_price_unit),
                        "prompt_price": str(u.prompt_price),
                        "completion_tokens": u.completion_tokens,
                        "completion_unit_price": str(u.completion_unit_price),
                        "completion_price_unit": str(u.completion_price_unit),
                        "completion_price": str(u.completion_price),
                        "total_tokens": u.total_tokens,
                        "total_price": str(u.total_price),
                        "currency": u.currency,
                        "latency": u.latency,
                    }
                text = "".join(text_parts)
                if text or tool_calls or usage or opaque_body is not None:
                    yield ModelChunkData(text=text, tool_calls=tool_calls, usage=usage, opaque_body=opaque_body)

    def count_tokens(run: Run, model: ChatModel, messages: list[Message]) -> int:
        tenant = run.revision.tenant_id
        with app.app_context():
            instance = ModelManager.for_tenant(tenant, run.end_user_id).get_model_instance(
                tenant, model.provider, ModelType.LLM, model.name
            )
            return int(instance.get_llm_num_tokens(_to_prompt_messages(messages)))

    from core.app.apps.execution_coordinator import is_app_task_stop_flag_set

    server = build_runtime_server(
        sessions,
        dify_config.INNER_API_KEY or "",
        stream_model,
        build_tool_stream(app, sessions),
        retrieve,
        execute_code=build_code_executor(),
        render_template=build_template_renderer(),
        http_proxy=build_http_proxy(),
        count_tokens=count_tokens,
        moderate_input=build_input_moderator(app, sessions),
        moderate_output=build_output_moderator(app, sessions),
        list_metadata_fields=build_list_metadata_fields(sessions),
        write_tool_file=build_write_tool_file(app, sessions),
        query_annotation_reply=build_annotation_reply_lookup(app),
        on_new_conversation=build_conversation_name_generator(app, sessions),
        on_run_finished=build_trace_finisher(app, sessions),
        retrieve_v2=build_retrieve_knowledge_v2(app, sessions),
        stream_agent_node=build_agent_node_stream(app, sessions),
        evaluation_cancelled=is_app_task_stop_flag_set,
        pipeline_app=app,
    )
    bind_host = f"[{args.listen}]" if ":" in args.listen and not args.listen.startswith("[") else args.listen
    bind_addr = f"{bind_host}:{args.port}"
    if args.tls_cert:
        tls_creds = grpc.ssl_server_credentials([(Path(args.tls_key).read_bytes(), Path(args.tls_cert).read_bytes())])
        server.add_secure_port(bind_addr, tls_creds)
    elif args.allow_insecure:
        server.add_insecure_port(bind_addr)
    else:
        server.add_secure_port(bind_addr, grpc.local_server_credentials())
    server.start()
    logging.getLogger(__name__).info("app_runtime_server listening on %s", bind_addr)
    try:
        while server.wait_for_termination(timeout=15):
            with app.app_context():
                try:
                    recover_expired_attempts(sessions)
                except Exception:
                    logging.getLogger(__name__).exception("Standalone deadline scan failed")
    finally:
        server.stop(5).wait()


def recover_expired_attempts(sessions: sessionmaker[Session]) -> None:
    """Every host can recover an abandoned attempt, including after a full restart."""
    from adapters.app_runner.coordination import acquire_sweep_slot
    from extensions.ext_application_services import application_agent_call_launch
    from repositories.app_runtime.runs import SQLWorkflowRunStore
    from services.app_task_service import AppTaskService

    if not acquire_sweep_slot():
        return
    for run, epoch in SQLWorkflowRunStore.expired_attempts(sessions):
        try:
            if SQLWorkflowRunStore.expire(sessions, run, epoch):
                launch = application_agent_call_launch()
                if launch is not None:
                    launch.close_workflow_run(
                        tenant_id=run.revision.tenant_id, app_id=run.revision.app_id, workflow_run_id=run.run_id
                    )
                AppTaskService._cancel_stopped_external_agents(
                    tenant_id=run.revision.tenant_id, app_id=run.revision.app_id, workflow_run_id=run.run_id
                )
        except Exception:
            logging.getLogger(__name__).exception("Standalone recovery failed run_id=%s", run.run_id)


def build_search(app: Flask, retriever: KnowledgeRetriever) -> RetrieveKnowledge:
    """Reuse the API retrieval service, including reranking, metadata filters, and single/multiple modes."""

    def search(run: Run, spec: KnowledgeSearch, query: str) -> list[KnowledgeHit]:
        """Forward validated host retrieval settings to KnowledgeRetriever."""
        if spec.retrieval_mode == "single" and spec.single_retrieval_config is not None:
            single = spec.single_retrieval_config
            model_cfg = single.model
            mode = RetrievalMode.SINGLE
            top_k = single.top_k
            score_threshold = single.score_threshold or 0.0
            reranking_enable = False
            reranking_mode = "reranking_model"
            reranking_model = None
            weights = None
            model_provider = str(model_cfg.get("provider", "")) or None
            model_name = str(model_cfg.get("name", "")) or None
            model_mode = str(model_cfg.get("mode", "chat")) or None
            raw_cp = model_cfg.get("completion_params")
            completion_params = dict(raw_cp) if isinstance(raw_cp, dict) else None
        else:
            config = spec.multiple_retrieval_config
            mode = RetrievalMode.MULTIPLE
            top_k = config.top_k if config else 4
            score_threshold = (config.score_threshold or 0.0) if config else 0.0
            reranking_enable = bool(config.reranking_enable) if config else False
            reranking_mode = config.reranking_mode if config else "reranking_model"
            reranking_model = (
                TypeAdapter(RerankingModelDict).validate_python(
                    {
                        "reranking_provider_name": str(
                            config.reranking_model.get("reranking_provider_name")
                            or config.reranking_model.get("provider")
                            or ""
                        ),
                        "reranking_model_name": str(
                            config.reranking_model.get("reranking_model_name")
                            or config.reranking_model.get("model")
                            or ""
                        ),
                    }
                )
                if config and config.reranking_model
                else None
            )
            weights = TypeAdapter(WeightsDict).validate_python(config.weights) if config and config.weights else None
            model_provider = model_name = model_mode = None
            completion_params = None

        metadata_conditions = (
            MetadataFilteringCondition.model_validate(spec.metadata_filtering_conditions)
            if spec.metadata_filtering_conditions
            else None
        )
        metadata_model = ModelConfig.model_validate(spec.metadata_model_config) if spec.metadata_model_config else None
        with app.app_context():
            filtering_mode = (
                "automatic"
                if spec.metadata_filtering_mode == MetadataFilteringMode.AUTOMATIC
                else "manual"
                if spec.metadata_filtering_mode == MetadataFilteringMode.MANUAL
                else "disabled"
            )
            result = retriever.retrieve(
                KnowledgeRetrievalRequest(
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    user_id=run.end_user_id,
                    user_from="end-user",
                    dataset_ids=[str(uid) for uid in spec.dataset_ids],
                    query=query,
                    attachment_ids=list(spec.attachment_ids) or None,
                    retrieval_mode=mode,
                    model_provider=model_provider,
                    model_name=model_name,
                    model_mode=model_mode,
                    completion_params=completion_params,
                    metadata_filtering_mode=filtering_mode,
                    metadata_filtering_conditions=metadata_conditions,
                    metadata_model_config=metadata_model,
                    top_k=top_k,
                    score_threshold=score_threshold,
                    reranking_enable=reranking_enable,
                    reranking_mode=reranking_mode,
                    reranking_model=reranking_model,
                    weights=weights,
                ),
                request_metadata={"app_id": run.revision.app_id, "app_type": "workflow"},
            )
            return [
                KnowledgeHit(
                    dataset_id=s.metadata.dataset_id,
                    document_id=s.metadata.document_id,
                    segment_id=s.metadata.segment_id or "",
                    content=s.content or "",
                    score=s.metadata.score,
                    title=s.title,
                    dataset_name=s.metadata.dataset_name,
                    document_name=s.metadata.document_name,
                    data_source_type=s.metadata.data_source_type,
                    summary=s.summary,
                    metadata=None if spec.strict_start_query else s.metadata.doc_metadata,
                )
                for s in result.sources
            ]

    return search


def build_list_metadata_fields(sessions: sessionmaker[Session]) -> ListMetadataFieldsFn:
    """Return DatasetMetadata fields for an authorized dataset."""

    def list_fields(run: Run, dataset_id: str) -> list[MetadataFieldData]:
        with sessions() as session:
            rows = session.scalars(
                select(DatasetMetadata).where(
                    DatasetMetadata.tenant_id == run.revision.tenant_id,
                    DatasetMetadata.dataset_id == dataset_id,
                )
            ).all()
            return [MetadataFieldData(id=r.id, name=r.name, type=r.type) for r in rows]

    return list_fields


def build_write_tool_file(app: Flask, sessions: sessionmaker[Session]) -> WriteToolFileFn:
    """Persist a worker-produced tool file in host storage and return its ToolFile record with signed URL."""
    from core.tools.signature import bind_file_uri, sign_tool_file_uri
    from core.tools.tool_file_manager import ToolFileManager, resolve_extension
    from graphon.file import get_file_type_by_mime_type

    def write_file(run: Run, name: str, mime_type: str, data: bytes) -> StoredFileData:
        with app.app_context():
            manager = ToolFileManager()
            tool_file = manager.create_file_by_raw(
                user_id=run.end_user_id,
                tenant_id=run.revision.tenant_id,
                conversation_id=None,
                file_binary=data,
                mimetype=mime_type,
                filename=name,
            )
            ext = resolve_extension(filename=tool_file.name, mimetype=tool_file.mimetype)
            signed_uri = sign_tool_file_uri(tool_file_id=tool_file.id, extension=ext)
            signed_url = bind_file_uri(signed_uri, dify_config.FILES_URL)
            ftype = get_file_type_by_mime_type(tool_file.mimetype).value
            return StoredFileData(
                file_id=tool_file.id,
                name=tool_file.name,
                mime_type=tool_file.mimetype,
                size_bytes=len(data),
                extension=ext,
                url=signed_url,
                transfer_method="tool_file",
                file_type=ftype,
            )

    return write_file


def _load_moderation_rule(sessions: sessionmaker[Session], run: Run) -> tuple[str, dict[str, JsonValue]] | None:
    with sessions() as session:
        workflow = session.scalar(
            select(Workflow).where(
                Workflow.id == run.revision.revision_id,
                Workflow.tenant_id == run.revision.tenant_id,
                Workflow.app_id == run.revision.app_id,
            )
        )
        if workflow is None:
            return None
        raw = workflow.features_dict.get("sensitive_word_avoidance")
    if not isinstance(raw, dict) or not raw.get("enabled") or not isinstance(raw.get("type"), str):
        return None
    rule_type = raw["type"]
    if not rule_type:
        return None
    config = raw.get("config")
    return rule_type, config if isinstance(config, dict) else {}


def build_annotation_reply_lookup(app: Flask):
    """Match incoming Chatflow queries against configured app annotations inside StartRun."""
    from core.app.features.annotation_reply.annotation_reply import AnnotationReplyFeature
    from models.model import App
    from services.annotation_service import AppAnnotationService

    def lookup(
        session: Session,
        tenant_id: str,
        app_id: str,
        message: object,
        query: str,
        user_id: str,
        invoke_from_str: str,
    ) -> dict[str, JsonValue] | None:
        app_record = session.scalar(select(App).where(App.id == app_id, App.tenant_id == tenant_id))
        if app_record is None:
            return None
        try:
            inv = InvokeFrom(invoke_from_str)
        except ValueError:
            inv = InvokeFrom.SERVICE_API
        with app.app_context():
            annotation = AnnotationReplyFeature().query(
                app_record=app_record,
                message=message,  # type: ignore[arg-type]
                query=query,
                user_id=user_id,
                invoke_from=inv,
                session=session,
            )
            if annotation is None:
                return None
            reply = AppAnnotationService.get_annotation_reply_by_id(annotation.id, session)
            author_name = reply[1] if reply and reply[1] is not None else "Dify user"
            return {
                "answer": annotation.content,
                "chat_metadata": {
                    "annotation_reply": {
                        "id": annotation.id,
                        "account": {"id": annotation.account_id, "name": author_name},
                    }
                },
            }

    return lookup


def build_conversation_name_generator(app: Flask, sessions: sessionmaker[Session]):
    """Asynchronously generate first-turn Chatflow conversation titles without blocking StartRun."""
    from core.llm_generator.llm_generator import LLMGenerator
    from extensions.ext_redis import redis_client
    from extensions.tracing import create_trace_scope
    from models.model import App, Conversation

    def on_new_conversation(
        run: Run,
        conversation_id: str,
        message_id: str,
        query: str,
        extras: dict[str, JsonValue],
    ) -> None:
        def _worker() -> None:
            with app.app_context():
                with sessions() as session:
                    app_row = session.scalar(
                        select(App).where(App.id == run.revision.app_id, App.tenant_id == run.revision.tenant_id)
                    )
                    if app_row is None:
                        return
                    app_tracing = app_row.tracing
                trace_scope = create_trace_scope(
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    app_tracing=app_tracing,
                    user_id=run.end_user_id,
                    extras=extras,
                )
                query_hash = hashlib.md5(query.encode()).hexdigest()[:16]
                cache_key = f"conv_name:{run.revision.tenant_id}:{run.revision.app_id}:{conversation_id}:{query_hash}"
                cached = redis_client.get(cache_key)
                if cached:
                    name = cached.decode("utf-8")
                else:
                    try:
                        name = LLMGenerator.generate_conversation_name(
                            run.revision.tenant_id,
                            query,
                            conversation_id,
                            run.revision.app_id,
                            message_id=message_id or None,
                            trace_scope=trace_scope,
                        )
                        redis_client.setex(cache_key, 3600, name)
                    except Exception:
                        name = query[:47] + "..." if len(query) > 50 else query
                with suppress(Exception), sessions.begin() as session:
                    current = session.scalar(
                        select(Conversation)
                        .join(App, App.id == Conversation.app_id)
                        .where(
                            *tenant_conversation_scope(
                                tenant_id=run.revision.tenant_id,
                                app_id=run.revision.app_id,
                                conversation_id=conversation_id,
                            )
                        )
                        .with_for_update()
                    )
                    if current is not None:
                        current.name = name

        timer = threading.Timer(0.2, _worker)
        timer.daemon = True
        timer.start()

    return on_new_conversation


def build_trace_finisher(app: Flask, sessions: sessionmaker[Session]):
    """Emit WorkflowRunCompleted and MessageCompleted to configured external Ops Tracing providers."""
    from dify_trace_sdk.events import MessageCompleted, WorkflowRunCompleted

    from extensions.tracing import create_trace_scope
    from models.model import App, EndUser, Message
    from models.workflow import WorkflowRun

    def on_run_finished(
        run: Run,
        conversation_id: str,
        message_id: str,
        total_tokens: int,
        extras: dict[str, JsonValue],
    ) -> None:
        from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
        from tasks.collect_agent_resources_task import enqueue_agent_resource_collection

        with app.app_context():
            try:
                with AgentWorkspaceRepository.begin(sessions) as workspaces:
                    retired = workspaces.retire_workflow_run(
                        tenant_id=run.revision.tenant_id, app_id=run.revision.app_id, workflow_run_id=run.run_id
                    )
                if retired:
                    enqueue_agent_resource_collection(tenant_id=run.revision.tenant_id, workspace_ids=retired)
            except Exception:
                logging.getLogger(__name__).exception("Failed to retire Agent workspaces for run %s", run.run_id)
        with suppress(Exception), app.app_context():
            with sessions() as session:
                app_row = session.scalar(
                    select(App).where(App.id == run.revision.app_id, App.tenant_id == run.revision.tenant_id)
                )
                if app_row is None or not app_row.tracing:
                    return
                wf_run = session.scalar(select(WorkflowRun).where(*run_owner(run)))
                if wf_run is None:
                    return
                user_id = run.end_user_id
                end_user = session.scalar(
                    select(EndUser).where(
                        EndUser.id == run.end_user_id,
                        EndUser.tenant_id == run.revision.tenant_id,
                        EndUser.app_id == run.revision.app_id,
                    )
                )
                if end_user is not None and end_user.session_id:
                    user_id = end_user.session_id
                eff_tokens = int(wf_run.total_tokens or total_tokens or 0)
                eff_conv = conversation_id
                eff_msg = message_id
                if not eff_msg:
                    msg_row = session.scalar(select(Message).where(*run_message_scope(run)))
                    if msg_row is not None:
                        eff_msg = msg_row.id
                        eff_conv = msg_row.conversation_id
                app_tracing = app_row.tracing
            trace_scope = create_trace_scope(
                tenant_id=run.revision.tenant_id,
                app_id=run.revision.app_id,
                app_tracing=app_tracing,
                user_id=user_id,
                extras=extras,
            )
            if trace_scope is None:
                return
            trace_scope.emit(
                WorkflowRunCompleted(
                    workflow_run_id=run.run_id,
                    conversation_id=eff_conv or None,
                    total_tokens=eff_tokens,
                )
            )
            if eff_msg and eff_conv:
                trace_scope.emit(MessageCompleted(message_id=eff_msg, conversation_id=eff_conv))

    return on_run_finished


def build_input_moderator(app: Flask, sessions: sessionmaker[Session]) -> ModerateInputFn:
    """Apply app-configured sensitive word avoidance on inputs and query."""
    from extensions.application_services.moderation_policy import platform_owns_openai_moderation

    def moderate_input(run: Run, text: str, inputs: dict[str, JsonValue]) -> ModerateResult:
        rule = _load_moderation_rule(sessions, run)
        if rule is None:
            return ModerateResult(blocked=False)
        rule_type, config = rule
        with app.app_context():
            if rule_type == "openai_moderation" and platform_owns_openai_moderation():
                return ModerateResult(blocked=False)
            factory = ModerationFactory(rule_type, run.revision.app_id, run.revision.tenant_id, config)
            res = factory.moderation_for_inputs(dict(inputs), text)
        if not res.flagged:
            return ModerateResult(blocked=False)
        if res.action == ModerationAction.DIRECT_OUTPUT:
            return ModerateResult(blocked=True, reason="direct_output", replacement=res.preset_response)
        replacement_payload = json.dumps({"query": res.query, "inputs": res.inputs}, ensure_ascii=False)
        return ModerateResult(blocked=False, reason="overridden", replacement=replacement_payload)

    return moderate_input


def build_output_moderator(app: Flask, sessions: sessionmaker[Session]) -> ModerateOutputFn:
    """Apply app-configured sensitive word avoidance on output text."""

    def moderate_output(run: Run, text: str) -> ModerateResult:
        rule = _load_moderation_rule(sessions, run)
        if rule is None:
            return ModerateResult(blocked=False)
        rule_type, config = rule
        with app.app_context():
            factory = ModerationFactory(rule_type, run.revision.app_id, run.revision.tenant_id, config)
            res = factory.moderation_for_outputs(text)
        if not res.flagged:
            return ModerateResult(blocked=False)
        if res.action == ModerationAction.DIRECT_OUTPUT:
            return ModerateResult(blocked=True, reason="direct_output", replacement=res.preset_response)
        return ModerateResult(blocked=False, reason="overridden", replacement=res.text)

    return moderate_output


def build_tool_stream(app: Flask, sessions: sessionmaker[Session]) -> StreamTool:
    """Keep lazy tool iterators in scope and support workspace, personal OAuth, and Studio test credentials."""
    from context.connection_execution import ConnectionExecutionContext
    from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, UserFrom, build_dify_run_context
    from core.workflow.node_runtime import _WorkflowToolRuntimeSpec
    from enums.creator import CreatorUserRole
    from models.enums import WorkflowRunTriggeredFrom
    from models.model import Message
    from models.workflow import WorkflowRun

    def stream_tool(run: Run, spec: TextTool, parameters: dict[str, JsonValue]) -> Iterator[str | ToolOutputEvent]:
        """Resolve provider credentials in this tenant via ToolManager or EndUserConnection adapters."""
        with app.app_context():
            credential_source = "workspace"
            graph_dict: dict[str, object] = {}
            conn_ctx: ConnectionExecutionContext | None = None
            inv_from = InvokeFrom.SERVICE_API
            u_from = UserFrom.END_USER
            conv_id: str | None = None
            with sessions() as meta_session:
                wf_run = meta_session.scalar(select(WorkflowRun).where(*run_owner(run)))
                if wf_run is not None and wf_run.graph:
                    parsed_graph = json.loads(wf_run.graph)
                    if isinstance(parsed_graph, dict):
                        graph_dict = parsed_graph
                        for n in parsed_graph.get("nodes", []):
                            if isinstance(n, dict) and n.get("id") == spec.node_id and isinstance(n.get("data"), dict):
                                credential_source = str(n["data"].get("credential_source") or "workspace")
                                break
                    if wf_run.connection_context:
                        conn_ctx = ConnectionExecutionContext.model_validate_json(wf_run.connection_context)
                    u_from = (
                        UserFrom.ACCOUNT if wf_run.created_by_role == CreatorUserRole.ACCOUNT else UserFrom.END_USER
                    )
                    msg = meta_session.scalar(select(Message).where(*run_message_scope(run)))
                    if msg is not None:
                        conv_id = msg.conversation_id
                        with suppress(ValueError):
                            inv_from = InvokeFrom(msg.invoke_from)
                    elif wf_run.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING:
                        inv_from = InvokeFrom.DEBUGGER
                    elif conn_ctx is not None:
                        inv_from = InvokeFrom.EXPLORE if conn_ctx.workspace is not None else InvokeFrom.WEB_APP
                    elif u_from == UserFrom.ACCOUNT:
                        inv_from = InvokeFrom.EXPLORE

            if spec.provider_type == "sandbox":
                import io as _io
                import zipfile as _zipfile

                from extensions.ext_redis import redis_client
                from extensions.ext_storage import storage as ext_storage
                from models.skill import Skill, SkillDraftFile, SkillFileKind, SkillFileStorage, SkillVersion
                from models.tools import ToolFile
                from repositories.app_runtime.agent_contexts import SQLAgentContextStore
                from services.app_runtime.agent_sandbox import (
                    AgentSandboxManager,
                    MaterializedSkillBundle,
                )

                def _load_managed_skills(active_run: Run, skill_ids: list[str]) -> list[MaterializedSkillBundle]:
                    """Load tenant-scoped workspace Managed Skills (published ZIP or draft files)."""
                    if not skill_ids:
                        return []
                    tenant_id = active_run.revision.tenant_id
                    bundles: list[MaterializedSkillBundle] = []
                    with sessions() as skill_session:
                        skill_rows = skill_session.scalars(
                            select(Skill).where(Skill.tenant_id == tenant_id, Skill.id.in_(skill_ids))
                        ).all()
                        for skill in skill_rows:
                            files: dict[str, bytes] = {}
                            hash_code = ""
                            if skill.latest_published_version_id:
                                ver = skill_session.scalar(
                                    select(SkillVersion).where(
                                        SkillVersion.id == skill.latest_published_version_id,
                                        SkillVersion.skill_id == skill.id,
                                    )
                                )
                                if ver is not None:
                                    hash_code = ver.hash_code
                                    tf = skill_session.scalar(
                                        select(ToolFile).where(
                                            ToolFile.id == ver.archive_tool_file_id,
                                            ToolFile.tenant_id == tenant_id,
                                        )
                                    )
                                    if tf is not None and ext_storage.exists(tf.file_key):
                                        raw_zip = ext_storage.load_once(tf.file_key)
                                        with _zipfile.ZipFile(_io.BytesIO(raw_zip)) as zf:
                                            for zinfo in zf.infolist():
                                                if not zinfo.is_dir():
                                                    files[zinfo.filename] = zf.read(zinfo.filename)
                            if not files:
                                draft_rows = skill_session.scalars(
                                    select(SkillDraftFile).where(
                                        SkillDraftFile.skill_id == skill.id,
                                        SkillDraftFile.kind == SkillFileKind.FILE,
                                    )
                                ).all()
                                for df in draft_rows:
                                    if df.storage == SkillFileStorage.TEXT and df.content_text is not None:
                                        files[df.path] = df.content_text.encode("utf-8")
                                    elif df.storage == SkillFileStorage.TOOL_FILE and df.tool_file_id:
                                        tf = skill_session.scalar(
                                            select(ToolFile).where(
                                                ToolFile.id == df.tool_file_id,
                                                ToolFile.tenant_id == tenant_id,
                                            )
                                        )
                                        if tf is not None and ext_storage.exists(tf.file_key):
                                            files[df.path] = ext_storage.load_once(tf.file_key)
                            bundles.append(
                                MaterializedSkillBundle(
                                    skill_id=skill.id,
                                    name=skill.name,
                                    display_name=skill.display_name,
                                    description=skill.description,
                                    hash_code=hash_code,
                                    files=files,
                                )
                            )
                    return bundles

                ctx_store = SQLAgentContextStore(sessions)
                sandbox_mgr = AgentSandboxManager.from_config(
                    run=run,
                    load_sandbox_state=ctx_store.load_sandbox_state,
                    save_sandbox_state=ctx_store.save_sandbox_state,
                    redis_client=redis_client,
                    storage=ext_storage,
                    skill_loader=_load_managed_skills,
                )
                yield from sandbox_mgr.invoke(
                    run=run,
                    tool_name=spec.tool_name,
                    parameters=parameters,
                    conversation_id=conv_id,
                )
                return

            if credential_source in ("end_user", "reuse_node") and graph_dict:
                from extensions.application_services.end_user_connections import get_tool_runtime

                dify_ctx_map = build_dify_run_context(
                    tenant_id=run.revision.tenant_id,
                    app_id=spec.source_app_id,
                    user_id=run.end_user_id,
                    user_from=u_from,
                    invoke_from=inv_from,
                    connection_context=conn_ctx,
                )
                tool = get_tool_runtime(
                    run_context=dify_ctx_map[DIFY_RUN_CONTEXT_KEY],
                    workflow_id=run.revision.revision_id,
                    graph=graph_dict,
                    node_id=spec.node_id,
                    spec=_WorkflowToolRuntimeSpec(
                        provider_type=ToolProviderType(spec.provider_type),
                        provider_id=spec.provider_id,
                        tool_name=spec.tool_name,
                        tool_configurations=dict(spec.tool_configurations),
                        credential_id=spec.credential_id,
                    ),
                    variable_pool=None,
                    workflow_tool_definition=None,
                    knowledge_retrieval=application_services().knowledge.retrieval,
                )
            else:
                tool = ToolManager.get_tool_runtime(
                    provider_type=ToolProviderType(spec.provider_type),
                    provider_id=spec.provider_id,
                    tool_name=spec.tool_name,
                    tenant_id=run.revision.tenant_id,
                    user_id=run.end_user_id,
                    invoke_from=inv_from,
                    tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                    credential_id=spec.credential_id,
                )
            if not spec.allow_dynamic_params:
                schema = tool.get_merged_runtime_parameters() or []
                if (
                    any(p.type != "string" or p.form != "llm" for p in schema)
                    or {p.name for p in schema} != parameters.keys()
                ):
                    raise UnsupportedWorkflowError("Unsupported tool schema")
            from core.app.file_access import FileAccessScope, bind_file_access_scope

            scope = FileAccessScope(
                tenant_id=run.revision.tenant_id, user_id=run.end_user_id, user_from=u_from, invoke_from=inv_from
            )
            with bind_file_access_scope(scope), sessions() as session:
                merged_params: dict[str, object] = dict(spec.tool_configurations)
                merged_params.update({k: _hydrate_host_value(v, run.revision.tenant_id) for k, v in parameters.items()})
                raw_messages = ToolEngine.generic_invoke(
                    session=session,
                    tool=tool,
                    tool_parameters=merged_params,
                    user_id=run.end_user_id,
                    app_id=spec.source_app_id,
                    workflow_call_depth=0,
                    workflow_tool_callback=DifyWorkflowCallbackHandler(),
                    conversation_id=conv_id,
                )
                messages = ToolFileMessageTransformer.transform_tool_invoke_messages(
                    messages=raw_messages,
                    user_id=run.end_user_id,
                    tenant_id=run.revision.tenant_id,
                    conversation_id=conv_id,
                )
                yield from _tool_output_events(
                    messages,
                    tenant_id=run.revision.tenant_id,
                    text_only=not spec.allow_dynamic_params,
                    sessions=sessions,
                )

    return stream_tool


def _extract_tool_file_payload(
    meta: dict[str, object] | None,
    session: Session,
    tenant_id: str,
) -> dict[str, JsonValue] | None:
    if not meta:
        return None
    from core.tools.signature import bind_file_uri, sign_tool_file_uri
    from core.tools.tool_file_manager import resolve_extension
    from graphon.file import File, get_file_type_by_mime_type
    from models.tools import ToolFile

    payload: dict[str, JsonValue] = {}
    tfid = meta.get("tool_file_id")
    if isinstance(tfid, str) and tfid:
        payload["tool_file_id"] = tfid
        tf = session.scalar(
            select(ToolFile).where(
                ToolFile.id == tfid, ToolFile.tenant_id == tenant_id, ToolFile.agent_run_id.is_(None)
            )
        )
        if tf is not None:
            ext = resolve_extension(filename=tf.name, mimetype=tf.mimetype)
            signed_uri = sign_tool_file_uri(tool_file_id=tf.id, extension=ext)
            signed_url = bind_file_uri(signed_uri, dify_config.FILES_URL)
            payload["file_info"] = {
                "tool_file_id": tf.id,
                "filename": tf.name or tf.id,
                "mime_type": tf.mimetype or "application/octet-stream",
                "extension": ext,
                "size": int(tf.size) if tf.size is not None else -1,
                "signed_url": signed_url,
                "type": get_file_type_by_mime_type(tf.mimetype).value,
            }
        else:
            raise MissingPublicationError("Tool file unavailable")
    file_obj = meta.get("file")
    if isinstance(file_obj, File):
        tm = (
            file_obj.transfer_method.value
            if hasattr(file_obj.transfer_method, "value")
            else str(file_obj.transfer_method)
        )
        ftype = file_obj.type.value if hasattr(file_obj.type, "value") else str(file_obj.type)
        file_dict: dict[str, JsonValue] = {
            "type": ftype,
            "transfer_method": tm,
            "filename": file_obj.filename,
            "extension": file_obj.extension,
            "mime_type": file_obj.mime_type,
            "size": file_obj.size,
        }
        if file_obj.related_id:
            if tm == "tool_file":
                file_dict["tool_file_id"] = file_obj.related_id
            else:
                file_dict["upload_file_id"] = file_obj.related_id
            file_dict["related_id"] = file_obj.related_id
        if file_obj.remote_url:
            file_dict["url"] = file_obj.remote_url
            file_dict["remote_url"] = file_obj.remote_url
        payload["file"] = file_dict
    return payload or None


def _tool_output_events(
    messages: Iterator[ToolInvokeMessage],
    *,
    text_only: bool,
    sessions: sessionmaker[Session],
    tenant_id: str,
) -> Iterator[str | ToolOutputEvent]:
    def file_payload(meta: dict[str, object] | None) -> dict[str, JsonValue] | None:
        with sessions() as reader:
            return _extract_tool_file_payload(meta, reader, tenant_id)

    for message in messages:
        if message.type == ToolInvokeMessage.MessageType.TEXT and isinstance(
            message.message, ToolInvokeMessage.TextMessage
        ):
            yield message.message.text
        elif text_only:
            raise UnsupportedWorkflowError("Expected text tool output")
        elif message.type == ToolInvokeMessage.MessageType.JSON and isinstance(
            message.message, ToolInvokeMessage.JsonMessage
        ):
            yield ToolOutputEvent(
                event_type="json",
                payload={"json_object": message.message.json_object},
            )
        elif message.type == ToolInvokeMessage.MessageType.LINK and isinstance(
            message.message, ToolInvokeMessage.TextMessage
        ):
            yield ToolOutputEvent(
                event_type="link",
                text=message.message.text,
                payload=file_payload(message.meta),
            )
        elif message.type == ToolInvokeMessage.MessageType.VARIABLE and isinstance(
            message.message, ToolInvokeMessage.VariableMessage
        ):
            yield ToolOutputEvent(
                event_type="variable",
                payload={
                    "variable_name": message.message.variable_name,
                    "variable_value": message.message.variable_value,
                    "stream": message.message.stream,
                },
            )
        elif message.type == ToolInvokeMessage.MessageType.IMAGE_LINK and isinstance(
            message.message, ToolInvokeMessage.TextMessage
        ):
            yield ToolOutputEvent(
                event_type="image_link",
                text=message.message.text,
                payload=file_payload(message.meta),
            )
        elif message.type == ToolInvokeMessage.MessageType.BINARY_LINK and isinstance(
            message.message, ToolInvokeMessage.TextMessage
        ):
            yield ToolOutputEvent(
                event_type="binary_link",
                text=message.message.text,
                payload=file_payload(message.meta),
            )
        elif message.type == ToolInvokeMessage.MessageType.FILE:
            payload = file_payload(message.meta) or {}
            marker = (
                message.message.file_marker if isinstance(message.message, ToolInvokeMessage.FileMessage) else "file"
            )
            payload["file_marker"] = marker
            yield ToolOutputEvent(event_type="file", payload=payload)


def build_code_executor() -> ExecuteCode:
    """Delegate validated Code nodes to the API's configured sandbox CodeExecutor."""

    def execute(_run: Run, language: str, code: str, inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        try:
            result = CodeExecutor.execute_workflow_code_template(
                language=CodeLanguage(language),
                code=code,
                inputs=inputs,
            )
        except CodeExecutionError as exc:
            raise RuntimeExecutionError("Code execution failed") from exc
        return dict(result)

    return execute


def build_template_renderer() -> RenderTemplate:
    """Delegate validated Template Transform nodes to the API's sandbox Jinja2 renderer."""
    renderer = CodeExecutorJinja2TemplateRenderer()

    def render(_run: Run, template: str, inputs: dict[str, JsonValue]) -> str:
        try:
            return renderer.render_template(template, inputs)
        except TemplateRenderError as exc:
            raise RuntimeExecutionError("Template rendering failed") from exc

    return render


_MAX_HTTP_PROXY_RESPONSE_BYTES = 2 << 20


def _merge_request_headers(headers: tuple[tuple[str, str], ...]) -> dict[str, str]:
    """Preserve multi-valued outbound request headers per RFC 9110 before passing to httpx."""
    merged: dict[str, str] = {}
    canonical_keys: dict[str, str] = {}
    for name, value in headers:
        lower = name.lower()
        existing_key = canonical_keys.get(lower)
        if existing_key is None:
            canonical_keys[lower] = name
            merged[name] = value
        else:
            sep = "; " if lower == "cookie" else ", "
            merged[existing_key] = f"{merged[existing_key]}{sep}{value}"
    merged.pop(canonical_keys.get("accept-encoding", "Accept-Encoding"), None)
    merged["Accept-Encoding"] = "identity"
    return merged


def build_http_proxy() -> HttpProxy:
    """Delegate validated HTTP Request nodes to the API's SSRF-protected proxy with bounded streaming."""

    def proxy(_run: Run, request: HttpProxyRequestData) -> HttpProxyResponseData:
        connect_t, read_t, write_t = request.timeout
        timeout = httpx.Timeout(timeout=read_t, connect=connect_t, read=read_t, write=write_t)
        try:
            response = make_request(
                method=request.method.upper(),
                url=request.url,
                max_retries=max(0, request.max_retries),
                stream_response=True,
                headers=_merge_request_headers(request.headers),
                content=request.body or None,
                timeout=timeout,
                ssl_verify=request.ssl_verify,
                follow_redirects=True,
            )
        except ToolSSRFError as exc:
            raise RuntimeExecutionError("HTTP request blocked by SSRF policy") from exc
        except MaxRetriesExceededError as exc:
            raise RuntimeExecutionError("HTTP request exceeded maximum retries") from exc
        except httpx.RequestError as exc:
            raise RuntimeExecutionError("HTTP request failed") from exc

        body = bytearray()
        try:
            if response.headers.get("content-encoding", "").strip().lower() not in ("", "identity"):
                raise RuntimeExecutionError("Unsupported HTTP response encoding")
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > _MAX_HTTP_PROXY_RESPONSE_BYTES:
                    raise RuntimeExecutionError("HTTP response too large")
                body.extend(chunk)
            status_code = response.status_code
            response_headers = tuple(response.headers.multi_items())
        except httpx.RequestError as exc:
            raise RuntimeExecutionError("HTTP response stream failed") from exc
        finally:
            response.close()

        return HttpProxyResponseData(
            status_code=status_code,
            headers=response_headers,
            body=bytes(body),
        )

    return proxy


def _resolve_host_node_owner(
    sessions: sessionmaker[Session],
    run: Run,
    path: tuple[str, ...],
) -> tuple[str, str, dict[str, object], dict[str, object]]:
    """Load the active run's actor context and resolve root or Workflow-as-Tool child (app_id, workflow_id, graph)."""
    from typing import cast

    from context.connection_execution import ConnectionExecutionContext
    from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, UserFrom, build_dify_run_context
    from enums.creator import CreatorUserRole
    from models.enums import WorkflowRunTriggeredFrom
    from models.model import Message as DbMessage
    from models.workflow import WorkflowRun
    from repositories.workflow.runtime_pins import workflow_sources_for_root
    from services.app_runtime import RuntimePolicy

    if run.internal_source == "preview":
        from repositories.preview_runtime import preview_owner

        with sessions() as session:
            workflow, _ = preview_owner(session, run)
            ctx = build_dify_run_context(
                tenant_id=workflow.tenant_id,
                app_id=workflow.app_id,
                user_id=run.end_user_id,
                user_from=UserFrom.ACCOUNT,
                invoke_from=InvokeFrom.DEBUGGER,
            )
            return workflow.app_id, workflow.id, dict(workflow.graph_dict), ctx
    with sessions() as session:
        wf_run = session.scalar(select(WorkflowRun).where(*run_owner(run)))
        if wf_run is None or not wf_run.graph:
            raise MissingPublicationError("Active run unavailable")
        conn_ctx = (
            ConnectionExecutionContext.model_validate_json(wf_run.connection_context)
            if wf_run.connection_context
            else None
        )
        u_from = UserFrom.ACCOUNT if wf_run.created_by_role == CreatorUserRole.ACCOUNT else UserFrom.END_USER
        inv_from = InvokeFrom.SERVICE_API
        conv_id: str | None = None
        msg = session.scalar(select(DbMessage).where(*run_message_scope(run)))
        if msg is not None:
            conv_id = msg.conversation_id
            with suppress(ValueError):
                inv_from = InvokeFrom(msg.invoke_from)
        elif wf_run.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING:
            inv_from = InvokeFrom.DEBUGGER
        elif conn_ctx is not None:
            inv_from = InvokeFrom.EXPLORE if conn_ctx.workspace is not None else InvokeFrom.WEB_APP
        elif u_from == UserFrom.ACCOUNT and not run.evaluation_task_id:
            inv_from = InvokeFrom.EXPLORE

        source_app_id = wf_run.app_id
        source_workflow_id = wf_run.workflow_id
        cur_graph_str = wf_run.graph
        if path:
            all_policy = RuntimePolicy(
                allow_tools=True,
                allow_uploads=True,
                allow_knowledge=True,
                allow_human_input=True,
                allow_sandbox=True,
                allow_http=True,
                allow_agents=True,
            )
            sources = workflow_sources_for_root(
                session, wf_run.tenant_id, wf_run.workflow_id, wf_run.graph, policy=all_policy
            )
            for tool_nid in path:
                doc = json.loads(cur_graph_str)
                matches = [
                    n["data"]
                    for n in doc.get("nodes", [])
                    if isinstance(n, dict) and n.get("id") == tool_nid and isinstance(n.get("data"), dict)
                ]
                if len(matches) != 1:
                    raise MissingPublicationError("Workflow Tool unavailable")
                child = sources.get(str(matches[0].get("provider_id") or ""))
                if child is None:
                    raise MissingPublicationError("Workflow Tool unavailable")
                source_app_id = child.app_id
                source_workflow_id = child.id
                cur_graph_str = child.graph

    graph_dict = json.loads(cur_graph_str)
    if not isinstance(graph_dict, dict):
        raise UnsupportedWorkflowError("Invalid workflow graph")
    dify_ctx_map = build_dify_run_context(
        tenant_id=run.revision.tenant_id,
        app_id=source_app_id,
        user_id=run.end_user_id,
        user_from=u_from,
        invoke_from=inv_from,
        capture_agent_evaluation_trace=run.capture_agent_evaluation_trace,
        connection_context=conn_ctx,
    )
    if path:
        ctx_obj = cast(object, dify_ctx_map[DIFY_RUN_CONTEXT_KEY])
        if hasattr(ctx_obj, "model_copy"):
            dify_ctx_map[DIFY_RUN_CONTEXT_KEY] = ctx_obj.model_copy(  # type: ignore[attr-defined]
                update={"workflow_tool_invocation_id": f"{run.run_id}:{':'.join(path)}"}
            )
    if conv_id:
        dify_ctx_map["__conversation_id__"] = conv_id
    return source_app_id, source_workflow_id, graph_dict, dify_ctx_map


def _hydrate_host_value(val: object, tenant_id: str) -> object:
    from core.app.file_access import DatabaseFileAccessController
    from factories import file_factory

    if isinstance(val, dict) and (
        val.get("dify_model_identity") == "__dify__file__"
        or val.get("transfer_method") in {"local_file", "remote_url", "tool_file"}
    ):
        return file_factory.build_from_mapping(
            mapping=val,
            tenant_id=tenant_id,
            access_controller=DatabaseFileAccessController(),
        )
    if isinstance(val, list):
        return [_hydrate_host_value(item, tenant_id) for item in val]
    if isinstance(val, dict):
        return {k: _hydrate_host_value(v, tenant_id) for k, v in val.items()}
    return val


def build_retrieve_knowledge_v2(app: Flask, sessions: sessionmaker[Session]) -> RetrieveKnowledgeV2Fn:
    """Delegate Knowledge Retrieval V2 (KnowledgeFS) execution to KnowledgeRetrievalV2Node in the API host."""
    from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
    from core.app.file_access import FileAccessScope, bind_file_access_scope
    from graphon.enums import WorkflowNodeExecutionStatus
    from graphon.runtime import InitParams, RuntimeState, VariablePool
    from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

    def retrieve_v2(
        run: Run,
        _graph_str: str,
        node_id: str,
        path: tuple[str, ...],
        query: str,
        query_files: list[JsonValue],
        manual_filter_vars: dict[str, JsonValue],
    ) -> KnowledgeV2ResultData:
        with app.app_context():
            source_app_id, source_workflow_id, graph_dict, dify_ctx_map = _resolve_host_node_owner(sessions, run, path)
            conv_id = dify_ctx_map.pop("__conversation_id__", None)
            dify_ctx: DifyRunContext = dify_ctx_map[DIFY_RUN_CONTEXT_KEY]  # type: ignore[assignment]
            nodes = graph_dict.get("nodes")
            node_cfg = next(
                (
                    n
                    for n in (nodes if isinstance(nodes, list) else ())
                    if isinstance(n, dict) and n.get("id") == node_id and isinstance(n.get("data"), dict)
                ),
                None,
            )
            if node_cfg is None:
                raise MissingPublicationError("Knowledge Retrieval V2 node unavailable")
            raw_data = dict(node_cfg["data"])

            pool = VariablePool()
            pool.add(("sys", "workflow_run_id"), run.run_id)
            pool.add(("sys", "user_id"), run.end_user_id)
            pool.add(("sys", "app_id"), source_app_id)
            pool.add(("sys", "workflow_id"), source_workflow_id)
            if isinstance(conv_id, str) and conv_id:
                pool.add(("sys", "conversation_id"), conv_id)

            q_sel = raw_data.get("query_variable_selector")
            if isinstance(q_sel, list) and len(q_sel) >= 2:
                pool.add((str(q_sel[0]), str(q_sel[1])), query)
            with bind_file_access_scope(
                FileAccessScope(
                    tenant_id=dify_ctx.tenant_id,
                    user_id=dify_ctx.user_id,
                    user_from=dify_ctx.user_from,
                    invoke_from=dify_ctx.invoke_from,
                )
            ):
                a_sel = raw_data.get("query_attachment_selector")
                if isinstance(a_sel, list) and len(a_sel) >= 2 and query_files:
                    hydrated_files = [_hydrate_host_value(f, run.revision.tenant_id) for f in query_files]
                    pool.add((str(a_sel[0]), str(a_sel[1])), hydrated_files)
                for dot_key, raw_val in manual_filter_vars.items():
                    parts = dot_key.split(".", 1)
                    if len(parts) == 2:
                        pool.add((parts[0], parts[1]), _hydrate_host_value(raw_val, run.revision.tenant_id))

                runtime_state = RuntimeState(variable_pool=pool, start_at=0, workflow_id=source_workflow_id)
                params = InitParams(
                    workflow_id=source_workflow_id,
                    graph_config=graph_dict,
                    run_context=dify_ctx_map,
                    call_depth=len(path),
                )
                from adapters.app_runner.host_capabilities import retrieve_knowledge

                result = retrieve_knowledge(node_id, raw_data, params, runtime_state)

            if result.status != WorkflowNodeExecutionStatus.SUCCEEDED:
                raise RuntimeExecutionError(result.error or "Knowledge Retrieval V2 failed")

            converter = WorkflowRuntimeTypeConverter()
            enc_inputs = converter.to_json_encodable(result.inputs or {})
            raw_res = result.outputs.get("result")
            res_val = raw_res.value if hasattr(raw_res, "value") else (raw_res or [])
            enc_items = converter.to_json_encodable({"items": res_val})
            items_list = enc_items.get("items", []) if isinstance(enc_items, dict) else []
            raw_metrics = result.outputs.get("metrics")
            metrics_val = raw_metrics.value if hasattr(raw_metrics, "value") else (raw_metrics or {})
            enc_metrics = converter.to_json_encodable(metrics_val if isinstance(metrics_val, dict) else {})
            usage_dict: dict[str, JsonValue] | None = None
            if result.llm_usage and result.llm_usage.total_tokens > 0:
                u = result.llm_usage
                usage_dict = {
                    "prompt_tokens": u.prompt_tokens,
                    "prompt_unit_price": str(u.prompt_unit_price),
                    "prompt_price_unit": str(u.prompt_price_unit),
                    "prompt_price": str(u.prompt_price),
                    "completion_tokens": u.completion_tokens,
                    "completion_unit_price": str(u.completion_unit_price),
                    "completion_price_unit": str(u.completion_price_unit),
                    "completion_price": str(u.completion_price),
                    "total_tokens": u.total_tokens,
                    "total_price": str(u.total_price),
                    "currency": u.currency,
                    "latency": u.latency,
                }
            return KnowledgeV2ResultData(
                inputs=enc_inputs if isinstance(enc_inputs, dict) else {"query": query},
                result_items=items_list if isinstance(items_list, list) else [],
                metrics=enc_metrics if isinstance(enc_metrics, dict) else {},
                llm_usage=usage_dict,
            )

    return retrieve_v2


def build_agent_node_stream(app: Flask, sessions: sessionmaker[Session]) -> StreamAgentNodeFn:
    """Delegate Agent calls to the authorized backend."""
    from typing import cast

    from dify_runner_core.constants import AGENT_V2_EDITOR_NODE_TYPE

    from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext
    from core.app.file_access import FileAccessScope, bind_file_access_scope
    from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
    from core.tools.signature import bind_file_uri, sign_tool_file_uri
    from core.tools.tool_file_manager import resolve_extension
    from core.workflow.agent_log_events import AgentLogEvent
    from graphon.enums import BuiltinNodeTypes, ErrorHandleMode
    from graphon.file import File, FileTransferMethod
    from graphon.model_runtime.entities.llm_entities import LLMUsage
    from graphon.node_events import RunRetrieverResourceEvent, StreamChunkEvent, StreamCompletedEvent
    from graphon.node_events.node import PauseRequestedEvent
    from graphon.runtime import InitParams, RuntimeState, VariablePool
    from graphon.runtime.container_state import (
        CustomContainerFrameState,
        CustomContainerRunState,
        FrameRuntimeData,
        IterationFrameState,
        IterationRunState,
    )
    from graphon.runtime.execution import ROOT_FRAME_ID
    from graphon.variables import SecretVariable
    from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
    from libs.datetime_utils import naive_utc_now

    def _serialize_agent_output(
        val: object,
        file_grants: list[dict[str, JsonValue]],
        converter: WorkflowRuntimeTypeConverter,
    ) -> JsonValue:
        if hasattr(val, "value") and not isinstance(val, File):
            val = val.value
        if isinstance(val, File):
            tm = val.transfer_method.value if hasattr(val.transfer_method, "value") else str(val.transfer_method)
            ftype = val.type.value if hasattr(val.type, "value") else str(val.type)
            rel_id = val.related_id or ""
            ext = val.extension or ""
            mime = val.mime_type or "application/octet-stream"
            fname = val.filename or rel_id
            signed_url = val.remote_url or ""
            if rel_id and not signed_url:
                if val.transfer_method == FileTransferMethod.TOOL_FILE:
                    eff_ext = ext or resolve_extension(filename=fname, mimetype=mime)
                    signed_url = bind_file_uri(
                        sign_tool_file_uri(tool_file_id=rel_id, extension=eff_ext), dify_config.FILES_URL
                    )
                elif val.transfer_method == FileTransferMethod.LOCAL_FILE:
                    signed_url = create_dify_workflow_file_runtime().resolve_upload_file_url(upload_file_id=rel_id)
            if rel_id:
                file_grants.append(
                    {
                        "file_id": rel_id,
                        "size_bytes": val.size if val.size is not None else -1,
                        "filename": fname,
                        "mime_type": mime,
                        "extension": ext,
                        "signed_url": signed_url,
                        "transfer_method": tm,
                        "file_type": ftype,
                    }
                )
            out: dict[str, JsonValue] = {
                "dify_model_identity": "__dify__file__",
                "type": ftype,
                "transfer_method": tm,
                "filename": fname,
                "extension": ext,
                "mime_type": mime,
                "size": val.size if val.size is not None else -1,
            }
            if rel_id:
                out["related_id"] = rel_id
                if tm == "tool_file":
                    out["tool_file_id"] = rel_id
                else:
                    out["upload_file_id"] = rel_id
            if signed_url:
                out["url"] = signed_url
                if tm == "remote_url":
                    out["remote_url"] = signed_url
            return out
        if isinstance(val, list):
            return [_serialize_agent_output(item, file_grants, converter) for item in val]
        if isinstance(val, dict):
            return {str(k): _serialize_agent_output(v, file_grants, converter) for k, v in val.items()}
        enc = converter.to_json_encodable({"v": val})
        return cast(JsonValue, enc.get("v", val) if isinstance(enc, dict) else val)

    def stream_agent_node(
        run: Run,
        _graph_str: str,
        node_id: str,
        node_execution_id: str,
        frame_id: str,
        branch_path: list[JsonValue],
        path: tuple[str, ...],
        resolved_entries: list[JsonValue],
        granted_upload_file_ids: tuple[str, ...],
        granted_tool_file_ids: tuple[str, ...],
    ) -> Iterator[AgentNodeEventData]:
        with app.app_context():
            source_app_id, source_workflow_id, graph_dict, dify_ctx_map = _resolve_host_node_owner(sessions, run, path)
            conv_id = dify_ctx_map.pop("__conversation_id__", None)
            dify_ctx: DifyRunContext = dify_ctx_map[DIFY_RUN_CONTEXT_KEY]  # type: ignore[assignment]
            nodes = graph_dict.get("nodes")
            node_cfg = next(
                (
                    n
                    for n in (nodes if isinstance(nodes, list) else ())
                    if isinstance(n, dict) and n.get("id") == node_id and isinstance(n.get("data"), dict)
                ),
                None,
            )
            if node_cfg is None:
                raise MissingPublicationError("Agent node unavailable")
            raw_data = dict(node_cfg["data"])
            if not is_supported_agent_node(raw_data):
                raise UnsupportedWorkflowError("Unsupported Agent configuration")
            if raw_data.get("type") == AGENT_V2_EDITOR_NODE_TYPE:
                raw_data["type"] = BuiltinNodeTypes.AGENT
                node_cfg = {**node_cfg, "data": raw_data}
                graph_dict = {
                    **graph_dict,
                    "nodes": [
                        node_cfg if (isinstance(n, dict) and n.get("id") == node_id) else n
                        for n in (nodes if isinstance(nodes, list) else ())
                    ],
                }

            pool = VariablePool()
            pool.add(("sys", "workflow_run_id"), run.run_id)
            pool.add(("sys", "user_id"), run.end_user_id)
            pool.add(("sys", "app_id"), source_app_id)
            pool.add(("sys", "workflow_id"), source_workflow_id)
            if isinstance(conv_id, str) and conv_id:
                pool.add(("sys", "conversation_id"), conv_id)

            file_scope = FileAccessScope(
                tenant_id=dify_ctx.tenant_id,
                user_id=dify_ctx.user_id,
                user_from=dify_ctx.user_from,
                invoke_from=dify_ctx.invoke_from,
                granted_upload_file_ids=frozenset(granted_upload_file_ids),
                granted_tool_file_ids=frozenset(granted_tool_file_ids),
            )
            with bind_file_access_scope(file_scope):
                for item in resolved_entries:
                    if not isinstance(item, list) or len(item) < 2 or not isinstance(item[0], list) or len(item[0]) < 2:
                        raise ValueError("Invalid agent variable")
                    sel = (str(item[0][0]), str(item[0][1]))
                    is_secret = len(item) >= 3 and bool(item[2])
                    raw_val = _hydrate_host_value(item[1], run.revision.tenant_id)
                    if is_secret and isinstance(raw_val, str):
                        pool.add(sel, SecretVariable(name=sel[1], value=raw_val, selector=list(sel)))
                    else:
                        pool.add(sel, raw_val)

            transport_execution_id = node_execution_id
            if run.internal_source == "preview":
                pool.remove(("sys", "workflow_run_id"))
                node_execution_id = run.run_id
            eff_frame_id = frame_id or ROOT_FRAME_ID
            runtime_state = RuntimeState(variable_pool=pool, start_at=0, workflow_id=source_workflow_id)
            if eff_frame_id != ROOT_FRAME_ID:
                now = naive_utc_now()
                dummy_runtime = FrameRuntimeData(
                    variable_pool="parent",
                    outputs={},
                    llm_usage=LLMUsage.empty_usage(),
                    node_run_steps=0,
                    graph_node_states={},
                    graph_edge_states={},
                )
                valid_branches = [
                    (str(b[0]), int(b[1]))
                    for b in branch_path
                    if isinstance(b, list) and len(b) == 2 and isinstance(b[0], str) and isinstance(b[1], int)
                ]
                if valid_branches:
                    parent_fid = ROOT_FRAME_ID
                    for idx_pos, (iter_nid, iter_idx) in enumerate(valid_branches):
                        inv_id = f"iter-inv-{idx_pos}"
                        child_fid = eff_frame_id if idx_pos == len(valid_branches) - 1 else f"iter-frame-{idx_pos}"
                        runtime_state.put_container_run(
                            IterationRunState(
                                invocation_id=inv_id,
                                frame_id=parent_fid,
                                node_id=iter_nid,
                                started_at=now,
                                items=(),
                                root_node_id=node_id,
                                output_selector=(node_id, "text"),
                                error_handle_mode=ErrorHandleMode.TERMINATED,
                                flatten_output=False,
                                parallel_nums=1,
                            )
                        )
                        runtime_state.put_container_frame(
                            IterationFrameState(
                                frame_id=child_fid,
                                parent_invocation_id=inv_id,
                                root_node_id=node_id,
                                index=iter_idx,
                                started_at=now,
                                runtime_data=dummy_runtime,
                            )
                        )
                        parent_fid = child_fid
                else:
                    runtime_state.put_container_run(
                        CustomContainerRunState(
                            invocation_id="custom-inv-0",
                            frame_id=ROOT_FRAME_ID,
                            node_id="loop",
                            started_at=now,
                            payload="",
                        )
                    )
                    runtime_state.put_container_frame(
                        CustomContainerFrameState(
                            frame_id=eff_frame_id,
                            parent_invocation_id="custom-inv-0",
                            runtime_data=dummy_runtime,
                        )
                    )
            runtime_state.graph_execution.get_or_create_node_execution(
                frame_id=eff_frame_id, node_id=node_id
            ).execution_id = node_execution_id

            params = InitParams(
                workflow_id=source_workflow_id,
                graph_config=graph_dict,
                run_context=dify_ctx_map,
                call_depth=len(path),
            )
            converter = WorkflowRuntimeTypeConverter()
            with bind_file_access_scope(file_scope):
                from adapters.app_runner.host_capabilities import bind_agent

                node = bind_agent(node_id, raw_data, params, runtime_state, run.revision.app_id, sessions)
                node.execution_id = node_execution_id

                for ev in node.invoke():
                    if isinstance(ev, StreamChunkEvent):
                        yield AgentNodeEventData(
                            event_type="text_chunk",
                            text=ev.chunk,
                            payload={"selector": [str(s) for s in ev.selector], "is_final": bool(ev.is_final)},
                        )
                    elif isinstance(ev, AgentLogEvent):
                        enc_data = converter.to_json_encodable(dict(ev.data))
                        enc_meta = converter.to_json_encodable(dict(ev.metadata))
                        yield AgentNodeEventData(
                            event_type="agent_log",
                            payload={
                                "message_id": ev.message_id,
                                "label": ev.label,
                                "parent_id": ev.parent_id,
                                "error": ev.error,
                                "status": ev.status,
                                "data": enc_data if isinstance(enc_data, dict) else {},
                                "metadata": enc_meta if isinstance(enc_meta, dict) else {},
                            },
                        )
                    elif isinstance(ev, RunRetrieverResourceEvent):
                        enc_res = converter.to_json_encodable({"r": list(ev.retriever_resources)})
                        yield AgentNodeEventData(
                            event_type="retriever_resources",
                            payload={
                                "retriever_resources": enc_res.get("r", []) if isinstance(enc_res, dict) else [],
                                "context": ev.context or "",
                            },
                        )
                    elif isinstance(ev, PauseRequestedEvent):
                        yield AgentNodeEventData(
                            event_type="pause_requested",
                            payload={**ev.reason.model_dump(mode="json"), "node_execution_id": transport_execution_id},
                        )
                    elif isinstance(ev, StreamCompletedEvent):
                        res = ev.node_run_result
                        file_grants: list[dict[str, JsonValue]] = []
                        ser_outputs = {
                            str(k): _serialize_agent_output(v, file_grants, converter)
                            for k, v in (res.outputs or {}).items()
                        }
                        enc_in = converter.to_json_encodable(dict(res.inputs or {}))
                        enc_pd = converter.to_json_encodable(dict(res.process_data or {}))
                        enc_md = converter.to_json_encodable({str(k): v for k, v in (res.metadata or {}).items()})
                        usage_payload: dict[str, JsonValue] | None = None
                        if res.llm_usage and res.llm_usage.total_tokens > 0:
                            u = res.llm_usage
                            usage_payload = {
                                "prompt_tokens": u.prompt_tokens,
                                "prompt_unit_price": str(u.prompt_unit_price),
                                "prompt_price_unit": str(u.prompt_price_unit),
                                "prompt_price": str(u.prompt_price),
                                "completion_tokens": u.completion_tokens,
                                "completion_unit_price": str(u.completion_unit_price),
                                "completion_price_unit": str(u.completion_price_unit),
                                "completion_price": str(u.completion_price),
                                "total_tokens": u.total_tokens,
                                "total_price": str(u.total_price),
                                "currency": u.currency,
                                "latency": u.latency,
                            }
                        status_val = res.status.value if hasattr(res.status, "value") else str(res.status)
                        yield AgentNodeEventData(
                            event_type="completed",
                            payload={
                                "status": status_val,
                                "inputs": enc_in if isinstance(enc_in, dict) else {},
                                "process_data": enc_pd if isinstance(enc_pd, dict) else {},
                                "outputs": ser_outputs,
                                "metadata": enc_md if isinstance(enc_md, dict) else {},
                                "edge_source_handle": res.edge_source_handle,
                                "error": res.error or "",
                                "error_type": res.error_type or "",
                                "llm_usage": usage_payload,
                                "file_grants": cast(JsonValue, file_grants),
                            },
                        )

    return stream_agent_node


if __name__ == "__main__":
    main()
