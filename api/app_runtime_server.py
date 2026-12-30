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
    UserPromptMessage,
    VideoPromptMessageContent,
)
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.nodes.code.entities import CodeLanguage
from graphon.nodes.llm.entities import ModelConfig
from graphon.template_rendering import TemplateRenderError
from models.dataset import DatasetMetadata
from models.workflow import Workflow
from services.app_runtime import (
    ChatModel,
    ExecuteCode,
    HttpProxy,
    HttpProxyRequestData,
    HttpProxyResponseData,
    KnowledgeHit,
    KnowledgeSearch,
    ListMetadataFieldsFn,
    Message,
    MetadataFieldData,
    ModelChunkData,
    ModerateInputFn,
    ModerateOutputFn,
    ModerateResult,
    RenderTemplate,
    RetrieveKnowledge,
    Run,
    RuntimeExecutionError,
    StoredFileData,
    StreamTool,
    TextTool,
    ToolOutputEvent,
    UnsupportedWorkflowError,
    WriteToolFileFn,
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
        roles = {"user": UserPromptMessage, "system": SystemPromptMessage, "assistant": AssistantPromptMessage}
        content_types = {
            "text": TextPromptMessageContent,
            "image": ImagePromptMessageContent,
            "audio": AudioPromptMessageContent,
            "video": VideoPromptMessageContent,
            "document": DocumentPromptMessageContent,
        }
        result: list[PromptMessage] = []
        for msg in messages:
            if isinstance(msg.content, str):
                content: str | list[PromptMessageContentUnionTypes] = msg.content
            else:
                parts: list[PromptMessageContentUnionTypes] = []
                for raw in msg.content:
                    part_type = content_types.get(str(raw.get("type", "text")), TextPromptMessageContent)
                    parts.append(part_type.model_validate(raw))
                content = parts
            result.append(roles[msg.role.value](content=content))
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
                if text or tool_calls or usage:
                    yield ModelChunkData(text=text, tool_calls=tool_calls, usage=usage)

    def count_tokens(run: Run, model: ChatModel, messages: list[Message]) -> int:
        tenant = run.revision.tenant_id
        with app.app_context():
            instance = ModelManager.for_tenant(tenant, run.end_user_id).get_model_instance(
                tenant, model.provider, ModelType.LLM, model.name
            )
            return int(instance.get_llm_num_tokens(_to_prompt_messages(messages)))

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
        server.wait_for_termination()
    finally:
        server.stop(5).wait()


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
        app_id: str,
        message: object,
        query: str,
        user_id: str,
        invoke_from_str: str,
    ) -> dict[str, JsonValue] | None:
        app_record = session.get(App, app_id)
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
                    app_row = session.get(App, run.revision.app_id)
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
                cache_key = f"conv_name:{conversation_id}:{query_hash}"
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
                    current = session.get(Conversation, conversation_id)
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
        with suppress(Exception), app.app_context():
            with sessions() as session:
                app_row = session.get(App, run.revision.app_id)
                if app_row is None or not app_row.tracing:
                    return
                wf_run = session.get(WorkflowRun, run.run_id)
                if wf_run is None:
                    return
                user_id = run.end_user_id
                end_user = session.get(EndUser, run.end_user_id)
                if end_user is not None and end_user.session_id:
                    user_id = end_user.session_id
                eff_tokens = int(wf_run.total_tokens or total_tokens or 0)
                eff_conv = conversation_id
                eff_msg = message_id
                if not eff_msg:
                    msg_row = session.scalar(
                        select(Message).where(Message.workflow_run_id == run.run_id, Message.app_id == app_row.id)
                    )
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
    from core.app.entities.app_invoke_entities import UserFrom, build_dify_run_context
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
                wf_run = meta_session.get(WorkflowRun, run.run_id)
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
                        UserFrom.ACCOUNT
                        if wf_run.created_by_role == CreatorUserRole.ACCOUNT
                        else UserFrom.END_USER
                    )
                    msg = meta_session.scalar(
                        select(Message).where(Message.workflow_run_id == run.run_id, Message.app_id == wf_run.app_id)
                    )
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

            if credential_source in ("end_user", "reuse_node") and graph_dict:
                from extensions.application_services.end_user_connections import get_tool_runtime
                from services.workflow_run_agg import WorkflowRunAgg

                dify_ctx_map = build_dify_run_context(
                    tenant_id=run.revision.tenant_id,
                    app_id=spec.source_app_id,
                    user_id=run.end_user_id,
                    user_from=u_from,
                    invoke_from=inv_from,
                    connection_context=conn_ctx,
                )
                tool = get_tool_runtime(
                    run_context=dify_ctx_map["__dify_context__"],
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
                    execution_driver=WorkflowRunAgg.run,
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
            from core.app.file_access import DatabaseFileAccessController
            from factories import file_factory

            file_ctrl = DatabaseFileAccessController()

            def _hydrate_tool_param(val: object) -> object:
                if isinstance(val, dict) and (
                    val.get("dify_model_identity") == "__dify__file__"
                    or val.get("transfer_method") in {"local_file", "remote_url", "tool_file"}
                ):
                    return file_factory.build_from_mapping(
                        mapping=val,
                        tenant_id=run.revision.tenant_id,
                        access_controller=file_ctrl,
                    )
                if isinstance(val, list):
                    return [_hydrate_tool_param(item) for item in val]
                if isinstance(val, dict):
                    return {k: _hydrate_tool_param(v) for k, v in val.items()}
                return val

            merged_params = dict(spec.tool_configurations)
            merged_params.update({k: _hydrate_tool_param(v) for k, v in parameters.items()})
            with sessions.begin() as session:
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
                    text_only=not spec.allow_dynamic_params,
                    session=session,
                )

    return stream_tool


def _extract_tool_file_payload(
    meta: dict[str, object] | None,
    session: Session | None,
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
        tf = session.get(ToolFile, tfid) if session is not None else None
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
            raw_mime = str(meta.get("mime_type") or meta.get("mimetype") or "application/octet-stream")
            raw_name = str(meta.get("filename") or tfid)
            ext = resolve_extension(filename=raw_name, mimetype=raw_mime)
            signed_uri = sign_tool_file_uri(tool_file_id=tfid, extension=ext)
            signed_url = bind_file_uri(signed_uri, dify_config.FILES_URL)
            payload["file_info"] = {
                "tool_file_id": tfid,
                "filename": raw_name,
                "mime_type": raw_mime,
                "extension": ext,
                "size": -1,
                "signed_url": signed_url,
                "type": get_file_type_by_mime_type(raw_mime).value,
            }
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
    session: Session | None = None,
) -> Iterator[str | ToolOutputEvent]:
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
                payload=_extract_tool_file_payload(message.meta, session),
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
                payload=_extract_tool_file_payload(message.meta, session),
            )
        elif message.type == ToolInvokeMessage.MessageType.BINARY_LINK and isinstance(
            message.message, ToolInvokeMessage.TextMessage
        ):
            yield ToolOutputEvent(
                event_type="binary_link",
                text=message.message.text,
                payload=_extract_tool_file_payload(message.meta, session),
            )
        elif message.type == ToolInvokeMessage.MessageType.FILE:
            file_payload = _extract_tool_file_payload(message.meta, session) or {}
            marker = (
                message.message.file_marker
                if isinstance(message.message, ToolInvokeMessage.FileMessage)
                else "file"
            )
            file_payload["file_marker"] = marker
            yield ToolOutputEvent(event_type="file", payload=file_payload)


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


if __name__ == "__main__":
    main()
