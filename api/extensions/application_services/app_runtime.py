"""Opt-in local host. The HTTP and Celery entrypoints do not start this server."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.app_runtime import RuntimeHost
from core.human_input_v2.shared.values import AccountId, TenantId
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.runtime import VariablePool
from libs.datetime_utils import ensure_naive_utc
from models.model import Message
from models.workflow import WorkflowRun
from repositories.app_runtime import SQLRuntimeStore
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
    RenderTemplate,
    RetrieveKnowledge,
    Run,
    StreamModel,
    StreamTool,
    UnsupportedWorkflowError,
    WriteToolFileFn,
    runtime_policy_from_config,
)
from services.human_input_v2.delivery_service import HumanInputDeliveryService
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
    query_annotation_reply: Callable[[Session, str, Message, str, str, str], dict[str, JsonValue] | None]
    | None = None,
    on_new_conversation: OnNewConversationFn | None = None,
    on_run_finished: OnRunFinishedFn | None = None,
) -> grpc.Server:
    """Wire scoped persistence and transport. Missing adapters or an empty allowlist disable tool dispatch."""
    policy = runtime_policy_from_config(
        has_stream_tool=stream_tool is not None,
        has_retrieve=retrieve is not None,
        has_sandbox=execute_code is not None or render_template is not None,
        has_http=http_proxy is not None,
    )
    allowed = policy.read_only_tools
    search = retrieve if policy.allow_knowledge else None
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
            role = session.scalar(select(WorkflowRun.created_by_role).where(WorkflowRun.id == run.run_id))
        initiator: AccountInitiator | EndUserInitiator = (
            AccountInitiator(AccountId(run.end_user_id))
            if role == CreatorUserRole.ACCOUNT
            else EndUserInitiator(run.end_user_id)
        )
        context = FormExecutionContext(
            tenant_id=TenantId(run.revision.tenant_id),
            app_id=run.revision.app_id,
            workflow_run_id=run.run_id,
            initiator=initiator,
            debugging_account_id=None,
            global_timeout_deadline=ensure_naive_utc(created)
            + timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS),
        )
        runtime = DifyHumanInputRuntime(
            form_service=HumanInputFormService(session_factory=sessions, context=context),
            delivery_service=HumanInputDeliveryService(session_factory=sessions, email_client=None),
        )
        prepared = runtime.prepare_form(node_execution_id=execution_id, node_data=data, variable_pool=variable_pool)
        if not prepared.form.id:
            raise UnsupportedWorkflowError("Human input form creation failed")
        return prepared.form.id

    # grpcio supplies concrete UNIMPLEMENTED handlers for unused RPCs; mypy-protobuf marks them abstract.
    host = RuntimeHost(  # pyrefly: ignore[bad-instantiation]
        SQLRuntimeStore(
            sessions,
            policy=policy,
            create_approval=create_approval if policy.allow_human_input else None,
            query_annotation_reply=query_annotation_reply,
        ),
        key,
        stream_model,
        storage.load_stream,
        dify_config.WORKFLOW_CALL_MAX_DEPTH,
        stream_tool if (allowed or policy.allow_tools) else None,
        search,
        policy.allow_human_input,
        execute_code=code_fn,
        render_template=template_fn,
        http_proxy=http_fn,
        count_tokens=count_tokens,
        moderate_input=moderate_input,
        moderate_output=moderate_output,
        list_metadata_fields=list_metadata_fields,
        load_attachments=load_attachments,
        write_tool_file=write_tool_file,
        on_new_conversation=on_new_conversation,
        on_run_finished=on_run_finished,
    )
    server = grpc.server(ThreadPoolExecutor(max_workers=8), maximum_concurrent_rpcs=32)
    rpc.add_RuntimeDiscoveryServiceServicer_to_server(host, server)
    rpc.add_RevisionServiceServicer_to_server(host, server)
    rpc.add_ExecutionStateServiceServicer_to_server(host, server)
    rpc.add_PauseServiceServicer_to_server(host, server)
    rpc.add_ModelServiceServicer_to_server(host, server)
    rpc.add_KnowledgeServiceServicer_to_server(host, server)
    rpc.add_ToolAndComputeServiceServicer_to_server(host, server)
    return server
