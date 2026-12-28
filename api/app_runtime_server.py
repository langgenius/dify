"""Local CE runtime host authenticated with the API's configured INNER_API_KEY."""

import argparse
from collections.abc import Iterator

import grpc
from flask import Flask
from pydantic import TypeAdapter
from sqlalchemy.orm import Session, sessionmaker

from app_factory import create_app
from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.model_manager import ModelManager
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolInvokeMessage, ToolProviderType
from core.tools.tool_engine import ToolEngine
from core.tools.tool_manager import ToolManager
from extensions import ext_database
from extensions.application_services.app_runtime import build_runtime_server
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    SystemPromptMessage,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import ModelType
from services.app_runtime import ChatModel, Message, Run, StreamTool, TextTool, UnsupportedWorkflowError


def main() -> None:
    """Use the API database configuration and bind only loopback until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=50052)
    args = parser.parse_args()
    if not 0 < args.port <= 65535:
        parser.error("Invalid port")
    _, app = create_app()
    with app.app_context():
        sessions = sessionmaker(ext_database.db.engine, expire_on_commit=False)

    def stream_model(run: Run, model: ChatModel, messages: list[Message]) -> Iterator[str]:
        """Resolve provider credentials in the API application context of this RPC."""
        roles = {"user": UserPromptMessage, "system": SystemPromptMessage, "assistant": AssistantPromptMessage}
        tenant = run.revision.tenant_id
        with app.app_context():
            instance = ModelManager.for_tenant(tenant, run.end_user_id).get_model_instance(
                tenant, model.provider, ModelType.LLM, model.name
            )
            params = dict(model.completion_params)
            stop = TypeAdapter(list[str] | None).validate_python(params.pop("stop", None))
            for chunk in instance.invoke_llm(
                prompt_messages=[roles[m.role](content=m.content) for m in messages],
                model_parameters=params,
                stop=stop,
                stream=True,
            ):
                content = chunk.delta.message.content
                if isinstance(content, str) and content:
                    yield content

    server = build_runtime_server(
        sessions, dify_config.INNER_API_KEY or "", stream_model, build_tool_stream(app, sessions)
    )
    server.add_secure_port(f"127.0.0.1:{args.port}", grpc.local_server_credentials())
    server.start()
    try:
        server.wait_for_termination()
    finally:
        server.stop(5).wait()


def build_tool_stream(app: Flask, sessions: sessionmaker[Session]) -> StreamTool:
    """Bind the API context and session factory; each admitted call owns one transaction."""

    def stream_tool(run: Run, spec: TextTool, parameters: dict[str, str]) -> Iterator[str]:
        """Resolve a reviewed provider in this tenant; reject runtime schema drift and non-text results."""
        with app.app_context(), sessions.begin() as session:
            tool = ToolManager.get_tool_runtime(
                provider_type=ToolProviderType(spec.provider_type),
                provider_id=spec.provider_id,
                tool_name=spec.tool_name,
                tenant_id=run.revision.tenant_id,
                user_id=run.end_user_id,
                invoke_from=InvokeFrom.SERVICE_API,
                tool_invoke_from=ToolInvokeFrom.WORKFLOW,
            )
            schema = tool.get_merged_runtime_parameters() or []
            if (
                any(p.type != "string" or p.form != "llm" for p in schema)
                or {p.name for p in schema} != parameters.keys()
            ):
                raise UnsupportedWorkflowError("Unsupported tool schema")
            for message in ToolEngine.generic_invoke(
                session=session,
                tool=tool,
                tool_parameters=parameters,
                user_id=run.end_user_id,
                app_id=spec.source_app_id,
                workflow_call_depth=0,
                workflow_tool_callback=DifyWorkflowCallbackHandler(),
            ):
                if message.type != ToolInvokeMessage.MessageType.TEXT or not isinstance(
                    message.message, ToolInvokeMessage.TextMessage
                ):
                    raise UnsupportedWorkflowError("Expected text tool output")
                yield message.message.text

    return stream_tool


if __name__ == "__main__":
    main()
