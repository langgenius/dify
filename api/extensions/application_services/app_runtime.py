"""Opt-in local host. The HTTP and Celery entrypoints do not start this server."""

from concurrent.futures import ThreadPoolExecutor

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.app_runtime import RuntimeHost
from extensions.ext_storage import storage
from repositories.app_runtime import SQLRuntimeStore
from services.app_runtime import RetrieveKnowledge, StreamModel, StreamTool


def build_runtime_server(
    sessions: sessionmaker[Session],
    key: str,
    stream_model: StreamModel,
    stream_tool: StreamTool | None = None,
    retrieve: RetrieveKnowledge | None = None,
) -> grpc.Server:
    """Wire scoped persistence and transport. Missing adapters or an empty allowlist disable tool dispatch."""
    allowed = dify_config.APP_RUNTIME_READ_ONLY_TOOLS if stream_tool else frozenset()
    search = retrieve if dify_config.APP_RUNTIME_KNOWLEDGE_ENABLED else None
    # grpcio supplies concrete UNIMPLEMENTED handlers for unused RPCs; mypy-protobuf marks them abstract.
    host = RuntimeHost(  # pyrefly: ignore[bad-instantiation]
        SQLRuntimeStore(
            sessions,
            allow_tools=dify_config.APP_RUNTIME_WORKFLOW_TOOLS_ENABLED,
            allow_uploads=dify_config.APP_RUNTIME_UPLOADS_ENABLED,
            read_only_tools=allowed,
            allow_knowledge=search is not None,
        ),
        key,
        stream_model,
        storage.load_stream,
        dify_config.WORKFLOW_CALL_MAX_DEPTH,
        stream_tool if allowed else None,
        search,
    )
    server = grpc.server(ThreadPoolExecutor(max_workers=8), maximum_concurrent_rpcs=32)
    rpc.add_RuntimeDiscoveryServiceServicer_to_server(host, server)
    rpc.add_RevisionServiceServicer_to_server(host, server)
    rpc.add_ExecutionStateServiceServicer_to_server(host, server)
    rpc.add_ModelServiceServicer_to_server(host, server)
    rpc.add_KnowledgeServiceServicer_to_server(host, server)
    rpc.add_ToolAndComputeServiceServicer_to_server(host, server)
    return server
