"""Opt-in local host. The HTTP and Celery entrypoints do not start this server."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Literal

import grpc
import httpx
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from flask import Flask
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.app_runner.audit import HostAudit, observe_sql
from configs import dify_config
from controllers.app_runtime import RuntimeHost
from core.app.file_access import DatabaseFileAccessController
from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
from core.helper.ssrf_proxy import MaxRetriesExceededError, make_request
from core.human_input_v2.shared.values import AccountId, TenantId
from core.tools.errors import ToolSSRFError
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.runtime import VariablePool
from libs.datetime_utils import ensure_naive_utc
from libs.kms import JWKSRunTokenVerifier, get_run_token_verifier
from models.dataset import AppDatasetJoin, SegmentAttachmentBinding
from models.enums import WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.workflow import Workflow, WorkflowRun
from repositories.app_runtime.agent_contexts import SQLAgentContextStore
from repositories.app_runtime.conversations import AnnotationLookup, _ChatTurnBuilder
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
from services.app_runtime import (
    CountTokensFn,
    ExecuteCode,
    HttpProxy,
    ListMetadataFieldsFn,
    LoadAttachmentsFn,
    ModerateInputFn,
    ModerateOutputFn,
    OnNewConversationFn,
    OnRunFinishedFn,
    ReadRemoteUrlFn,
    RenderTemplate,
    RetrieveKnowledge,
    RetrieveKnowledgeV2Fn,
    Run,
    RuntimeExecutionError,
    StoredFileData,
    StreamAgentNodeFn,
    StreamModel,
    StreamTool,
    UnsupportedWorkflowError,
    WriteToolFileFn,
    runtime_policy_from_config,
)
from services.human_input_v2.composition import build_human_input_delivery_service
from services.human_input_v2.form_service import (
    AccountInitiator,
    EndUserInitiator,
    FormExecutionContext,
    HumanInputFormService,
)
from services.human_input_v2.runtime import DifyHumanInputRuntime


def build_runtime_server(
    sessions: sessionmaker[Session],
    key: str,
    stream_model: StreamModel,
    stream_tool: StreamTool | None = None,
    retrieve: RetrieveKnowledge | None = None,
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
    query_annotation_reply: AnnotationLookup | None = None,
    on_new_conversation: OnNewConversationFn | None = None,
    on_run_finished: OnRunFinishedFn | None = None,
    retrieve_v2: RetrieveKnowledgeV2Fn | None = None,
    stream_agent_node: StreamAgentNodeFn | None = None,
    evaluation_cancelled: Callable[[str], bool] | None = None,
    pipeline_app: Flask | None = None,
    run_token_verifier: JWKSRunTokenVerifier | None = None,
    auth_mode: Literal["legacy", "dual", "enforce"] | None = None,
) -> grpc.Server:
    """Wire scoped persistence and transport. Missing adapters or an empty allowlist disable tool dispatch."""
    from adapters.app_runner.pipeline_host import build_pipeline_handler

    policy = runtime_policy_from_config(
        has_stream_tool=stream_tool is not None,
        has_retrieve=retrieve is not None or retrieve_v2 is not None,
        has_sandbox=execute_code is not None or render_template is not None,
        has_http=http_proxy is not None,
        has_agents=stream_agent_node is not None,
    )
    allowed = policy.read_only_tools
    search = retrieve if policy.allow_knowledge else None
    search_v2 = retrieve_v2 if policy.allow_knowledge else None
    agent_fn = stream_agent_node if policy.allow_agents else None
    code_fn = execute_code if policy.allow_sandbox else None
    template_fn = render_template if policy.allow_sandbox else None
    http_fn = http_proxy if policy.allow_http else None

    def create_approval(
        run: Run,
        created: datetime,
        execution_id: str,
        data: HumanInputNodeData,
        variable_pool: VariablePool,
    ) -> str:
        """Create a host-managed Human Input v2 form using runtime variables; plaintext tokens stay in the API."""
        with sessions() as session:
            meta = session.execute(
                select(WorkflowRun.created_by_role, WorkflowRun.version, WorkflowRun.triggered_from).where(
                    WorkflowRun.id == run.run_id
                )
            ).one_or_none()
        role = meta[0] if meta is not None else CreatorUserRole.END_USER
        is_draft_debug = (
            meta is not None
            and role == CreatorUserRole.ACCOUNT
            and meta[1] == Workflow.VERSION_DRAFT
            and meta[2] == WorkflowRunTriggeredFrom.DEBUGGING
        )
        initiator: AccountInitiator | EndUserInitiator = (
            AccountInitiator(AccountId(run.end_user_id))
            if role == CreatorUserRole.ACCOUNT
            else EndUserInitiator(run.end_user_id)
        )
        tenant_id = TenantId(run.revision.tenant_id)
        context = FormExecutionContext(
            tenant_id=tenant_id,
            app_id=run.revision.app_id,
            workflow_run_id=run.run_id,
            initiator=initiator,
            debugging_account_id=AccountId(run.end_user_id) if is_draft_debug else None,
            global_timeout_deadline=ensure_naive_utc(created)
            + timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS),
        )
        runtime = DifyHumanInputRuntime(
            form_service=HumanInputFormService(session_factory=sessions, context=context),
            delivery_service=build_human_input_delivery_service(tenant_id=tenant_id, session_factory=sessions),
        )
        prepared = runtime.prepare_form(node_execution_id=execution_id, node_data=data, variable_pool=variable_pool)
        if not prepared.form.id:
            raise UnsupportedWorkflowError("Human input form creation failed")
        return prepared.form.id

    def default_read_remote_url(_run: Run, url: str) -> Iterator[bytes]:
        try:
            response = make_request(
                method="GET",
                headers={"Accept-Encoding": "identity"},
                url=url,
                max_retries=2,
                stream_response=True,
                timeout=httpx.Timeout(timeout=30.0, connect=10.0, read=30.0, write=10.0),
                follow_redirects=True,
            )
        except ToolSSRFError as exc:
            raise RuntimeExecutionError("Remote file blocked by SSRF policy") from exc
        except (MaxRetriesExceededError, httpx.RequestError) as exc:
            raise RuntimeExecutionError("Remote file fetch failed") from exc
        try:
            if response.status_code >= 400:
                raise RuntimeExecutionError(f"Remote file returned HTTP {response.status_code}")
            if response.headers.get("content-encoding", "").strip().lower() not in ("", "identity"):
                raise RuntimeExecutionError("Unsupported remote file encoding")
            yield from response.iter_bytes()
        except httpx.RequestError as exc:
            raise RuntimeExecutionError("Remote file stream failed") from exc
        finally:
            response.close()

    def default_load_attachments(run: Run, segment_ids: list[str]) -> list[StoredFileData]:
        if not segment_ids:
            return []
        with sessions() as session:
            rows = session.execute(
                select(SegmentAttachmentBinding, UploadFile)
                .join(UploadFile, UploadFile.id == SegmentAttachmentBinding.attachment_id)
                .join(AppDatasetJoin, AppDatasetJoin.dataset_id == SegmentAttachmentBinding.dataset_id)
                .where(
                    AppDatasetJoin.app_id == run.revision.app_id,
                    SegmentAttachmentBinding.segment_id.in_(segment_ids),
                    SegmentAttachmentBinding.tenant_id == run.revision.tenant_id,
                    UploadFile.tenant_id == run.revision.tenant_id,
                    UploadFile.size.between(0, 32 << 20),
                )
            ).all()
            seen: set[str] = set()
            items: list[StoredFileData] = []
            for _, uf in rows:
                if uf.id in seen:
                    continue
                seen.add(uf.id)
                ext = f".{uf.extension.lstrip('.')}" if uf.extension else ""
                items.append(
                    StoredFileData(
                        file_id=uf.id,
                        name=uf.name or uf.id,
                        mime_type=uf.mime_type or "image/png",
                        size_bytes=uf.size,
                        extension=ext,
                        url=create_dify_workflow_file_runtime().resolve_upload_file_url(upload_file_id=uf.id),
                        transfer_method="local_file",
                        file_type="image",
                    )
                )
            return items

    effective_load_attachments = load_attachments if load_attachments is not None else default_load_attachments
    effective_read_remote_url = (
        read_remote_url if read_remote_url is not None else (default_read_remote_url if policy.allow_uploads else None)
    )

    files = FileGrantRepository(session_factory=sessions)
    publications = SQLWorkflowPublicationStore(sessions, policy, policy.allow_human_input)
    nodes = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sessions)
    drafts = SQLAlchemyDraftVariableRepository(
        session_factory=sessions, node_executions=nodes, file_access=DatabaseFileAccessController(), storage=storage
    )
    from extensions.application_services.end_user_connections import initialize_conversation_connections

    conversations = _ChatTurnBuilder(query_annotation_reply, initialize_conversation_connections)
    verifier = run_token_verifier if run_token_verifier is not None else get_run_token_verifier()
    resolved_auth_mode: Literal["legacy", "dual", "enforce"] | None = auth_mode
    if resolved_auth_mode is None and verifier is not None:
        resolved_auth_mode = dify_config.KMS_AUTH_MODE

    # grpcio supplies concrete UNIMPLEMENTED handlers for unused RPCs; mypy-protobuf marks them abstract.
    host = RuntimeHost(  # pyrefly: ignore[bad-instantiation]
        key,
        stream_model,
        storage.load_stream,
        dify_config.WORKFLOW_CALL_MAX_DEPTH,
        stream_tool if (allowed or policy.allow_tools) else None,
        search,
        policy.allow_human_input,
        runs=SQLWorkflowRunStore(sessions, policy, publications, conversations),
        publications=publications,
        files=files,
        drafts=drafts,
        messages=MessageRepository(session_factory=sessions),
        variables=ConversationVariableRepository(session_factory=sessions),
        nodes=nodes,
        policy=policy,
        pauses=SQLWorkflowPauseStore(sessions, publications, create_approval if policy.allow_human_input else None),
        execute_code=code_fn,
        render_template=template_fn,
        http_proxy=http_fn,
        count_tokens=count_tokens,
        moderate_input=moderate_input,
        moderate_output=moderate_output,
        list_metadata_fields=list_metadata_fields,
        load_attachments=effective_load_attachments if policy.allow_knowledge else None,
        write_tool_file=write_tool_file,
        read_remote_url=effective_read_remote_url,
        on_new_conversation=on_new_conversation,
        on_run_finished=on_run_finished,
        retrieve_v2=search_v2,
        stream_agent_node=agent_fn,
        evaluation_cancelled=evaluation_cancelled,
        pipeline_handler=build_pipeline_handler(sessions, pipeline_app),
        agent_contexts=SQLAgentContextStore(sessions),
        run_token_verifier=verifier,
        auth_mode=resolved_auth_mode,
    )
    engine = sessions.kw.get("bind")
    if dify_config.APP_RUNNER_AUDIT_PERCENT and isinstance(engine, Engine):
        observe_sql(engine)
    server = grpc.server(
        ThreadPoolExecutor(max_workers=32),
        interceptors=[HostAudit()] if dify_config.APP_RUNNER_AUDIT_PERCENT else None,
        maximum_concurrent_rpcs=32,
        options=(("grpc.max_receive_message_length", 8 << 20),),
    )
    rpc.add_RuntimeDiscoveryServiceServicer_to_server(host, server)
    rpc.add_RevisionServiceServicer_to_server(host, server)
    rpc.add_ExecutionStateServiceServicer_to_server(host, server)
    rpc.add_PauseServiceServicer_to_server(host, server)
    rpc.add_ModelServiceServicer_to_server(host, server)
    rpc.add_KnowledgeServiceServicer_to_server(host, server)
    rpc.add_ToolAndComputeServiceServicer_to_server(host, server)
    return server
