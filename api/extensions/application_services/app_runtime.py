"""Opt-in local host. The HTTP and Celery entrypoints do not start this server."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.app_runtime import RuntimeHost
from core.human_input_v2.shared.values import TenantId
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
from extensions.ext_storage import storage
from graphon.runtime import VariablePool
from libs.datetime_utils import ensure_naive_utc
from repositories.app_runtime import SQLRuntimeStore
from services.app_runtime import (
    ExecuteCode,
    HttpProxy,
    RenderTemplate,
    RetrieveKnowledge,
    Run,
    StreamModel,
    StreamTool,
    UnsupportedWorkflowError,
)
from services.human_input_v2.delivery_service import HumanInputDeliveryService
from services.human_input_v2.form_service import EndUserInitiator, FormExecutionContext, HumanInputFormService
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
) -> grpc.Server:
    """Wire scoped persistence and transport. Missing adapters or an empty allowlist disable tool dispatch."""
    allowed = dify_config.APP_RUNTIME_READ_ONLY_TOOLS if stream_tool else frozenset()
    search = retrieve if dify_config.APP_RUNTIME_KNOWLEDGE_ENABLED else None
    code_fn = execute_code if dify_config.APP_RUNTIME_SANDBOX_ENABLED else None
    template_fn = render_template if dify_config.APP_RUNTIME_SANDBOX_ENABLED else None
    http_fn = http_proxy if dify_config.APP_RUNTIME_HTTP_ENABLED else None

    def create_approval(run: Run, created: datetime, execution_id: str, data: HumanInputNodeData) -> str:
        """Create an initiator-only grant for an admitted run. Its plaintext token never reaches the worker."""
        context = FormExecutionContext(
            tenant_id=TenantId(run.revision.tenant_id),
            app_id=run.revision.app_id,
            workflow_run_id=run.run_id,
            initiator=EndUserInitiator(run.end_user_id),
            debugging_account_id=None,
            global_timeout_deadline=ensure_naive_utc(created)
            + timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS),
        )
        runtime = DifyHumanInputRuntime(
            form_service=HumanInputFormService(session_factory=sessions, context=context),
            delivery_service=HumanInputDeliveryService(session_factory=sessions, email_client=None),
        )
        prepared = runtime.prepare_form(node_execution_id=execution_id, node_data=data, variable_pool=VariablePool())
        if not prepared.form_token:
            raise UnsupportedWorkflowError("Initiator delivery unavailable")
        return prepared.form.id

    # grpcio supplies concrete UNIMPLEMENTED handlers for unused RPCs; mypy-protobuf marks them abstract.
    host = RuntimeHost(  # pyrefly: ignore[bad-instantiation]
        SQLRuntimeStore(
            sessions,
            allow_tools=dify_config.APP_RUNTIME_WORKFLOW_TOOLS_ENABLED,
            allow_uploads=dify_config.APP_RUNTIME_UPLOADS_ENABLED,
            read_only_tools=allowed,
            allow_knowledge=search is not None,
            create_approval=create_approval if dify_config.APP_RUNTIME_HUMAN_INPUT_ENABLED else None,
            allow_sandbox=code_fn is not None or template_fn is not None,
            allow_http=http_fn is not None,
        ),
        key,
        stream_model,
        storage.load_stream,
        dify_config.WORKFLOW_CALL_MAX_DEPTH,
        stream_tool if allowed else None,
        search,
        dify_config.APP_RUNTIME_HUMAN_INPUT_ENABLED,
        execute_code=code_fn,
        render_template=template_fn,
        http_proxy=http_fn,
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
