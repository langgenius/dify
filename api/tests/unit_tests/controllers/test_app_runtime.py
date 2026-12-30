import json
import os
import secrets
import subprocess
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import cast
from uuid import uuid4

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1 import application_pb2_grpc as endpoint
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc
from flask import Flask
from pydantic import JsonValue
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.app_runner.grpc_client import GrpcApplication
from adapters.app_runner.local_router import LocalRouter, owns_initial_run
from adapters.app_runner.local_scheduler import LocalScheduler
from adapters.app_runner.remote_application import get_run_status, replay_remote, stop_remote
from adapters.app_runner.selector import RunnerInputs, selected_request
from app_runtime_server import build_search, build_tool_stream
from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.features.rate_limiting import RateLimit
from core.helper import encrypter
from core.human_input_v2.shared.values import TenantId
from core.workflow.human_input_policy import HumanInputSurface
from enums.creator import CreatorUserRole
from extensions.application_services.app_runtime import build_runtime_server
from extensions.ext_storage import storage
from graphon.entities.pause_reason import SchedulingPause
from graphon.enums import WorkflowExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from libs.datetime_utils import naive_utc_now
from models.dataset import AppDatasetJoin, Dataset
from models.enums import EndUserType, WorkflowRunTriggeredFrom
from models.human_input_v2 import HumanInputForm
from models.model import App, AppMode, EndUser
from models.tools import WorkflowToolProvider
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from repositories.sqlalchemy_api_workflow_run_repository import (
    DifyAPISQLAlchemyWorkflowRunRepository,
    WorkflowRunNotPausedError,
)
from repositories.workflow.runtime_pins import pin_workflow_tools
from services import app_task_service
from services.app_generate_service import AppGenerateService
from services.app_runtime import (
    ChatModel,
    CodeLanguageName,
    ExecuteCode,
    HttpProxy,
    HttpProxyRequestData,
    HttpProxyResponseData,
    Message,
    RenderTemplate,
    RetrieveKnowledge,
    Run,
    StreamModel,
    StreamTool,
    TextTool,
)
from services.app_runtime.events import stream_response
from services.app_runtime.policy import runtime_policy_from_config
from services.app_runtime.ports import StaleRunnerEpochError
from services.human_input_v2.form_service import handle_form_timeouts
from services.human_input_v2.submission_service import (
    HumanInputFormError,
    HumanInputSubmissionService,
    ServiceAPIFormActor,
)
from services.knowledge.entities.retrieval import Source, SourceMetadata
from services.workflow_event_snapshot_service import build_workflow_event_stream
from services.workflow_pause_service import load_workflow_pause_snapshot
from tests.helpers import resume_reference as execution
from tests.helpers.pause_context import (
    PauseStateLayerConfig,
    WorkflowResumptionContext,
)
from tests.helpers.unit.model_factories import make_dataset, make_upload_file
from tests.helpers.workflow_generator import WorkflowAppGenerator
from tests.helpers.workflow_reference import EmbeddedApplication
from tests.helpers.workflow_run_agg import WorkflowRunAgg
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import (
    RecordingKnowledgeRetriever,
    make_knowledge_retriever,
)

_KEY = secrets.token_hex(32)
_HEADERS = (("x-inner-api-key", _KEY),)
_TENANT, _APP, _USER, _REV = (str(uuid4()) for _ in range(4))


def test_plugin_stream_delivers_first_chunk_before_provider_finishes(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app_runtime_server import ToolEngine, ToolManager
    from core.tools.entities.tool_entities import ToolInvokeMessage
    from services.app_runtime import Revision, ToolOutputEvent

    consumed: list[str] = []

    def invoke(*, session: Session, **kwargs: object) -> Generator[ToolInvokeMessage]:
        from core.app.file_access import get_current_file_access_scope

        scope = get_current_file_access_scope()
        assert scope is not None
        assert scope.user_id == _USER
        assert scope.tenant_id == _TENANT
        assert not session.in_transaction()
        assert kwargs["tool_parameters"] == {"query": "Dify", "max_results": 2}
        consumed.append("text")
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.TEXT, message=ToolInvokeMessage.TextMessage(text="first")
        )
        assert not session.in_transaction()
        consumed.append("json")
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.JSON,
            message=ToolInvokeMessage.JsonMessage(json_object={"results": []}),
        )

    monkeypatch.setattr(ToolManager, "get_tool_runtime", lambda **_: object())
    monkeypatch.setattr(ToolEngine, "generic_invoke", invoke)
    spec = TextTool(
        source_app_id=_APP,
        node_id="search",
        provider_type="builtin",
        provider_id="langgenius/tavily/tavily",
        tool_name="tavily_search",
        allow_dynamic_params=True,
        tool_configurations={"max_results": 2},
    )
    run = Run(Revision(_TENANT, _APP, _REV, 0), str(uuid4()), _USER)
    stream = build_tool_stream(Flask(__name__), sqlite_session_factory)(run, spec, {"query": "Dify"})
    assert next(stream) == "first"
    assert consumed == ["text"]
    assert list(stream) == [ToolOutputEvent(event_type="json", payload={"json_object": {"results": []}})]
    assert consumed == ["text", "json"]


pytestmark = pytest.mark.usefixtures("runner_redis")


def _chat(run: Run, model: ChatModel, messages: list[Message]) -> Iterator[str]:
    assert run.end_user_id == _USER
    assert model.completion_params == {"temperature": 0.2}
    yield "Hello "
    assert isinstance(messages[0].content, str)
    yield messages[0].content


def _seed(sessions: sessionmaker[Session], *, chat: bool = False) -> None:
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {"type": "text-input", "variable": "name", "label": "Name", "required": False, "max_length": 64}
                    ],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["m", "text"] if chat else ["s", "name"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "e"}],
    }
    if chat:
        nodes = graph["nodes"]
        assert isinstance(nodes, list)
        nodes.append(
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "Chat",
                    "model": {
                        "provider": "test",
                        "name": "demo",
                        "mode": "chat",
                        "completion_params": {"temperature": 0.2},
                    },
                    "prompt_template": [{"role": "user", "text": "{{#s.name#}}"}],
                    "context": {"enabled": False},
                },
            }
        )
        graph["edges"] = [{"source": "s", "target": "m"}, {"source": "m", "target": "e"}]
    with sessions.begin() as session:
        session.add_all(
            [
                App(
                    id=_APP,
                    tenant_id=_TENANT,
                    name="Runtime",
                    mode=AppMode.WORKFLOW,
                    enable_api=True,
                    enable_site=False,
                    workflow_id=_REV,
                ),
                Workflow(
                    id=_REV,
                    tenant_id=_TENANT,
                    app_id=_APP,
                    type=WorkflowType.WORKFLOW,
                    version="1",
                    graph=json.dumps(graph),
                    _features="{}",
                    created_by=str(uuid4()),
                ),
                EndUser(id=_USER, tenant_id=_TENANT, app_id=_APP, type=EndUserType.SERVICE_API, session_id="runtime"),
            ]
        )


def _identity(tenant: str = _TENANT, user: str = _USER) -> rt.RunIdentity:
    return rt.RunIdentity(
        scope=rt.RuntimeScope(tenant_id=tenant, app_id=_APP, revision_id=_REV, environment_id="default", generation=1),
        end_user_id=user,
    )


def test_runtime_rejects_local_resume(sqlite_session_factory: sessionmaker[Session]) -> None:
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            stub = rpc.PauseServiceStub(channel)
            request = rt.LoadResumeRequest(
                run_id=str(uuid4()), local_task_id=str(uuid4()), pause_id=str(uuid4()), identity=_identity()
            )
            for metadata, status in [
                ((), grpc.StatusCode.UNAUTHENTICATED),
                (_HEADERS, grpc.StatusCode.FAILED_PRECONDITION),
            ]:
                with pytest.raises(grpc.RpcError) as denied:
                    stub.LoadResumeContext(request, metadata=metadata, timeout=5)
                assert denied.value.code() == status
    finally:
        server.stop(0).wait()


def test_standalone_scheduling_pause_survives_restart(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(sqlite_session_factory)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(storage, "delete", objects.__delitem__)
    run_id = str(uuid4())
    identity = _identity()
    runtime = RuntimeState(workflow_id=_REV, variable_pool=VariablePool(), start_at=0.0)
    runtime.variable_pool.add(("sys", "workflow_run_id"), run_id)
    runtime.graph_execution.start()
    runtime.graph_execution.pause(SchedulingPause(message="preempted"))
    checkpoint = runtime.dumps().encode()

    @contextmanager
    def host() -> Generator[grpc.Channel]:
        server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
        port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
        server.start()
        try:
            with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
                yield channel
        finally:
            server.stop(0).wait()

    with host() as channel:
        state = rpc.ExecutionStateServiceStub(channel)
        service = rpc.PauseServiceStub(channel)
        started = state.StartRun(
            rt.StartRunRequest(run_id=run_id, identity=identity, inputs_json=b"{}"), metadata=_HEADERS, timeout=5
        )
        request = rt.PauseRunRequest(
            run_id=run_id, identity=identity, checkpoint=checkpoint, last_seq=8, pause_type="scheduled_pause"
        )
        request.checkpoint = checkpoint.replace(run_id.encode(), str(uuid4()).encode())
        with pytest.raises(grpc.RpcError) as invalid:
            service.PauseRun(request, metadata=_HEADERS, timeout=5)
        assert invalid.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        assert not objects
        request.checkpoint = checkpoint
        pause_id = service.PauseRun(request, metadata=_HEADERS, timeout=5).pause_id
        with pytest.raises(grpc.RpcError):
            service.PauseRun(request, metadata=_HEADERS, timeout=5)
        assert len(objects) == 1
    repo = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    pause = repo.get_workflow_pause(run_id)
    assert pause
    assert pause.id == pause_id
    assert (
        WorkflowResumptionContext.loads(pause.get_state().decode()).serialized_graph_runtime_state
        == checkpoint.decode()
    )
    with pytest.raises(WorkflowRunNotPausedError):
        repo.resume_workflow_pause(run_id, pause)
    with sqlite_session_factory.begin() as db:
        db.get_one(App, _APP).workflow_id = str(uuid4())
        assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.PAUSED
    with host() as channel:
        service = rpc.PauseServiceStub(channel)
        state = rpc.ExecutionStateServiceStub(channel)
        claim = rt.LoadResumeRequest(run_id=run_id, identity=identity, pause_id=pause_id)
        (key,) = objects
        original = objects[key]
        objects[key] = b"corrupt"
        with pytest.raises(grpc.RpcError) as corrupt:
            service.LoadResumeContext(claim, metadata=_HEADERS, timeout=5)
        assert corrupt.value.code() == grpc.StatusCode.ALREADY_EXISTS
        objects[key] = original
        restored = service.LoadResumeContext(claim, metadata=_HEADERS, timeout=5)
        assert restored.context.task_id != started.task_id
        assert restored.context.bundle_sha256 == started.bundle_sha256
        assert rt.RevisionBundle.FromString(restored.revision_bundle).revision_id == _REV
        assert restored.checkpoint == checkpoint
        assert restored.last_seq == 8
        assert restored.identity.attempt_id
        with pytest.raises(grpc.RpcError):
            service.LoadResumeContext(claim, metadata=_HEADERS, timeout=5)
        with pytest.raises(grpc.RpcError) as stale:
            state.FinishRun(
                rt.FinishRunRequest(run_id=run_id, identity=identity, status="SUCCEEDED"), metadata=_HEADERS, timeout=5
            )
        assert stale.value.code() == grpc.StatusCode.NOT_FOUND
        request.identity.CopyFrom(restored.identity)
        request.last_seq = 14
        second = service.PauseRun(request, metadata=_HEADERS, timeout=5)
        assert second.pause_id != pause_id
        assert key not in objects
        cancel = rt.CancelPauseRequest(run_id=run_id, identity=restored.identity, pause_id=pause_id)
        with pytest.raises(grpc.RpcError):
            service.CancelPause(cancel, metadata=_HEADERS, timeout=5)
        cancel.pause_id = second.pause_id
        service.CancelPause(cancel, metadata=_HEADERS, timeout=5)
        with sqlite_session_factory() as db:
            assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.STOPPED
            assert db.get_one(WorkflowPause, second.pause_id).resumed_at is not None


def _seed_chatflow(sqlite_session_factory: sessionmaker[Session]) -> None:
    from factories.variable_factory import build_conversation_variable_from_mapping

    _seed(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.get_one(App, _APP).mode = AppMode.ADVANCED_CHAT
        workflow = session.get_one(Workflow, _REV)
        workflow.type = WorkflowType.CHAT
        workflow.conversation_variables = [
            build_conversation_variable_from_mapping(
                {"id": str(uuid4()), "name": "topic", "value_type": "string", "value": "initial"}
            )
        ]


def test_chat_turn_rejects_unowned_file_references(sqlite_session_factory: sessionmaker[Session]) -> None:
    from models.tools import ToolFile

    _seed_chatflow(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        foreign = ToolFile(
            tenant_id=_TENANT,
            user_id=str(uuid4()),
            conversation_id=None,
            file_key="foreign",
            mimetype="text/plain",
            name="private.txt",
        )
        session.add(foreign)
        session.flush()
        file_id = foreign.id

    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            state = rpc.ExecutionStateServiceStub(channel)
            for attachment in (
                {"transfer_method": "tool_file", "tool_file_id": file_id},
                {"transfer_method": "remote_url", "url": "https://example.org", "upload_file_id": file_id},
                {"transfer_method": "local_file", "tool_file_id": file_id},
            ):
                run_id = str(uuid4())
                with pytest.raises(grpc.RpcError) as denied:
                    state.StartRun(
                        rt.StartRunRequest(
                            run_id=run_id,
                            identity=_identity(),
                            query="question",
                            inputs_json=b"{}",
                            files_json=json.dumps([attachment]).encode(),
                        ),
                        metadata=_HEADERS,
                        timeout=5,
                    )
                assert denied.value.code() == grpc.StatusCode.NOT_FOUND
                with sqlite_session_factory() as session:
                    assert session.get(WorkflowRun, run_id) is None
    finally:
        server.stop(0).wait()


def test_chat_callbacks_recheck_current_tenant_after_app_transfer(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from models.model import Conversation
    from models.model import Message as StoredMessage
    from models.workflow import ConversationVariable

    _seed_chatflow(sqlite_session_factory)
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    run_id = str(uuid4())
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            state = rpc.ExecutionStateServiceStub(channel)
            turn = state.StartRun(
                rt.StartRunRequest(run_id=run_id, identity=_identity(), query="question", inputs_json=b"{}"),
                metadata=_HEADERS,
                timeout=5,
            )
            with sqlite_session_factory.begin() as session:
                updated_at = session.get_one(Conversation, turn.conversation_id).updated_at
                original = session.get_one(StoredMessage, turn.message_id).answer
                session.get_one(App, _APP).tenant_id = str(uuid4())
            with pytest.raises(grpc.RpcError) as denied:
                state.SaveChatMessage(
                    rt.SaveChatMessageRequest(
                        run_id=run_id,
                        identity=_identity(),
                        conversation_id=turn.conversation_id,
                        message=rt.ChatMessage(message_id=turn.message_id, answer="invalid"),
                    ),
                    metadata=_HEADERS,
                    timeout=5,
                )
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
            with pytest.raises(grpc.RpcError) as denied:
                state.UpdateConversationVariable(
                    rt.UpdateConvVarRequest(
                        run_id=run_id,
                        identity=_identity(),
                        conversation_id=turn.conversation_id,
                        variable_id="topic",
                        value_json=b'"invalid"',
                    ),
                    metadata=_HEADERS,
                    timeout=5,
                )
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
            with pytest.raises(grpc.RpcError) as denied:
                state.LoadConversationHistory(
                    rt.LoadHistoryRequest(run_id=run_id, identity=_identity(), conversation_id=turn.conversation_id),
                    metadata=_HEADERS,
                    timeout=5,
                )
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
        with sqlite_session_factory() as session:
            assert session.get_one(StoredMessage, turn.message_id).answer == original
            assert session.get_one(Conversation, turn.conversation_id).updated_at == updated_at
            assert session.scalars(select(ConversationVariable)).one().to_variable().value == "initial"
    finally:
        server.stop(0).wait()


def test_draft_reads_require_the_tenant_of_the_workflow(sqlite_session_factory: sessionmaker[Session]) -> None:
    from graphon.variables import StringSegment
    from models.workflow import WorkflowDraftVariable
    from repositories.workflow.draft_variable_repository import draft_variables_in_session

    _seed(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.get_one(Workflow, _REV).version = Workflow.VERSION_DRAFT
        session.add(
            WorkflowDraftVariable.new_node_variable(
                app_id=_APP,
                user_id=_USER,
                node_id="s",
                name="topic",
                value=StringSegment(value="private"),
                node_execution_id=str(uuid4()),
            )
        )
        session.flush()
        assert (
            len(draft_variables_in_session(session, tenant_id=_TENANT, app_id=_APP, workflow_id=_REV, user_id=_USER))
            == 1
        )
        assert not draft_variables_in_session(
            session, tenant_id=str(uuid4()), app_id=_APP, workflow_id=_REV, user_id=_USER
        )
        session.get_one(App, _APP).tenant_id = str(uuid4())
        session.flush()
        assert not draft_variables_in_session(session, tenant_id=_TENANT, app_id=_APP, workflow_id=_REV, user_id=_USER)


def test_tool_file_metadata_is_not_signed_for_another_tenant(sqlite_session_factory: sessionmaker[Session]) -> None:
    from app_runtime_server import _extract_tool_file_payload
    from models.tools import ToolFile
    from services.app_runtime import MissingPublicationError

    with sqlite_session_factory.begin() as session:
        tool = ToolFile(
            tenant_id=_TENANT,
            user_id=_USER,
            conversation_id=None,
            file_key="test",
            mimetype="text/plain",
            name="test.txt",
        )
        session.add(tool)
        session.flush()
        with pytest.raises(MissingPublicationError):
            _extract_tool_file_payload({"tool_file_id": tool.id}, session, str(uuid4()))


def test_foreign_assistant_file_rolls_back_chat_answer(sqlite_session_factory: sessionmaker[Session]) -> None:
    from models.model import Message as StoredMessage
    from models.model import MessageFile
    from models.tools import ToolFile

    _seed_chatflow(sqlite_session_factory)
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    run_id = str(uuid4())
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            state = rpc.ExecutionStateServiceStub(channel)
            turn = state.StartRun(
                rt.StartRunRequest(run_id=run_id, identity=_identity(), query="question", inputs_json=b"{}"),
                metadata=_HEADERS,
                timeout=5,
            )
            with sqlite_session_factory.begin() as session:
                tool = ToolFile(
                    tenant_id=str(uuid4()), user_id=_USER, conversation_id=None, file_key="other", mimetype="text/plain"
                )
                session.add(tool)
                session.flush()
                metadata = json.dumps(
                    {"__assistant_files__": [{"related_id": tool.id, "transfer_method": "tool_file"}]}
                ).encode()
            with pytest.raises(grpc.RpcError) as denied:
                state.SaveChatMessage(
                    rt.SaveChatMessageRequest(
                        run_id=run_id,
                        identity=_identity(),
                        conversation_id=turn.conversation_id,
                        message=rt.ChatMessage(message_id=turn.message_id, answer="invalid", metadata_json=metadata),
                    ),
                    metadata=_HEADERS,
                    timeout=5,
                )
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
        with sqlite_session_factory() as session:
            assert session.get_one(StoredMessage, turn.message_id).answer == ""
            assert session.scalar(select(MessageFile.id).where(MessageFile.message_id == turn.message_id)) is None
    finally:
        server.stop(0).wait()


def test_chat_history_and_variables_are_scoped_to_the_active_turn(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_chatflow(sqlite_session_factory)
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            state = rpc.ExecutionStateServiceStub(channel)
            first, second = str(uuid4()), str(uuid4())
            turn = state.StartRun(
                rt.StartRunRequest(run_id=first, identity=_identity(), query="question", inputs_json=b"{}"),
                metadata=_HEADERS,
                timeout=5,
            )
            state.SaveChatMessage(
                rt.SaveChatMessageRequest(
                    run_id=first,
                    identity=_identity(),
                    conversation_id=turn.conversation_id,
                    message=rt.ChatMessage(message_id=turn.message_id, answer="answer", metadata_json=b"{}"),
                ),
                metadata=_HEADERS,
                timeout=5,
            )
            state.UpdateConversationVariable(
                rt.UpdateConvVarRequest(
                    run_id=first,
                    identity=_identity(),
                    conversation_id=turn.conversation_id,
                    variable_id="topic",
                    value_json=b'"updated"',
                ),
                metadata=_HEADERS,
                timeout=5,
            )
            followup = state.StartRun(
                rt.StartRunRequest(
                    run_id=second,
                    identity=_identity(),
                    conversation_id=turn.conversation_id,
                    query="followup",
                    inputs_json=b"{}",
                ),
                metadata=_HEADERS,
                timeout=5,
            )
            assert json.loads(followup.conversation_variables_json)["topic"] == "updated"
            request = rt.LoadHistoryRequest(run_id=second, identity=_identity(), conversation_id=turn.conversation_id)
            history = state.LoadConversationHistory(request, metadata=_HEADERS, timeout=5)
            assert [(m.query, m.answer) for m in history.messages] == [("question", "answer")]
            request.run_id = first
            request.conversation_id = str(uuid4())
            with pytest.raises(grpc.RpcError) as denied:
                state.LoadConversationHistory(request, metadata=_HEADERS, timeout=5)
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
    finally:
        server.stop(0).wait()


def test_model_scrubs_nested_tool_arguments(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from controllers.app_runtime import RuntimeHost
    from services.app_runtime import ModelChunkData

    _seed(sqlite_session_factory, chat=True)
    secret = "private-value"
    monkeypatch.setattr(RuntimeHost, "_secret_maps", lambda *_: ({}, {}, [secret]))

    def stream(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[ModelChunkData]:
        yield ModelChunkData(text=secret, tool_calls=[{"function": {"arguments": json.dumps({"key": secret})}}])

    server = build_runtime_server(sqlite_session_factory, _KEY, stream)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            run_id = str(uuid4())
            rpc.ExecutionStateServiceStub(channel).StartRun(
                rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=b"{}"),
                metadata=_HEADERS,
                timeout=5,
            )
            chunks = rpc.ModelServiceStub(channel).InvokeModelStream(
                rt.InvokeModelRequest(
                    run_id=run_id,
                    identity=_identity(),
                    node_id="m",
                    model=rt.ModelRef(provider="test", model="demo", model_type="llm"),
                    input_json=b'[{"role":"user","content":"hello"}]',
                ),
                metadata=_HEADERS,
                timeout=5,
            )
            (chunk,) = chunks
            assert secret.encode() not in chunk.delta_json
            assert json.loads(json.loads(chunk.delta_json)["tool_calls"][0]["function"]["arguments"]) == {"key": "***"}
    finally:
        server.stop(0).wait()


def test_runtime_replicas_share_trace_and_recover_abandoned_attempts(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from adapters.app_runner import coordination
    from repositories.app_runtime.runs import SQLWorkflowRunStore

    sessions = sqlite_session_factory
    _seed(sessions)
    finished = Mock()
    redis = Mock()
    monkeypatch.setattr(coordination, "redis_client", redis)

    @contextmanager
    def replica() -> Generator[rpc.ExecutionStateServiceStub]:
        server = build_runtime_server(sessions, _KEY, _chat, on_run_finished=finished)
        port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
        server.start()
        try:
            with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
                yield rpc.ExecutionStateServiceStub(channel)
        finally:
            server.stop(0).wait()

    completed, abandoned, stopping = (str(uuid4()) for _ in range(3))
    trace = {"external_trace_id": "external", "trace_session_id": "session", "parent_trace_context": {"id": "parent"}}
    with replica() as host:
        for run_id in (completed, abandoned, stopping):
            host.StartRun(
                rt.StartRunRequest(
                    run_id=run_id,
                    identity=_identity(),
                    inputs_json=b"{}",
                    runner=rt.RunnerOwner(runner_id="replica", runner_epoch=42, timeout_seconds=120),
                    extras_json=json.dumps({**trace, "unrelated": "private"}).encode(),
                ),
                metadata=_HEADERS,
                timeout=5,
            )
    with sessions.begin() as db:
        route = db.get_one(WorkflowRunRoute, completed)
        assert route.execution_deadline is not None
        assert route.execution_deadline > naive_utc_now()
        assert json.loads(route.trace_context or "{}") == trace
        db.get_one(WorkflowRun, stopping).stop_requested_at = naive_utc_now()
    with replica() as host:
        finish = rt.FinishRunRequest(run_id=completed, identity=_identity(), status="SUCCEEDED", outputs_json=b"{}")
        for _ in range(2):
            host.FinishRun(finish, metadata=_HEADERS, timeout=5)
        finished.assert_called_once()
        assert finished.call_args.args[-1] == trace
        redis.get.side_effect = ConnectionError("offline")
        for run_id in (stopping, abandoned):
            response = host.CheckStop(
                rt.CheckStopRequest(run_id=run_id, identity=_identity()), metadata=_HEADERS, timeout=5
            )
            assert response.requested == (run_id == stopping)
    assert not SQLWorkflowRunStore.expired_attempts(sessions)
    with sessions.begin() as db:
        assert db.get_one(WorkflowRunRoute, completed).execution_deadline is None
        for run_id in (abandoned, stopping):
            db.get_one(WorkflowRunRoute, run_id).execution_deadline = naive_utc_now() - timedelta(seconds=1)
    candidates = SQLWorkflowRunStore.expired_attempts(sessions)
    assert {r.run_id for r, _ in candidates} == {abandoned, stopping}
    for run, epoch in candidates:
        assert not SQLWorkflowRunStore.expire(sessions, run, epoch + 1)
        assert SQLWorkflowRunStore.expire(sessions, run, epoch)
        assert not SQLWorkflowRunStore.expire(sessions, run, epoch)
    with sessions() as db:
        assert db.get_one(WorkflowRun, stopping).status == WorkflowExecutionStatus.STOPPED
        assert db.get_one(WorkflowRun, abandoned).status == WorkflowExecutionStatus.FAILED


def test_runtime_auth_and_terminal_fence(sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed(sqlite_session_factory)
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    run_id = str(uuid4())
    headers = _HEADERS
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            info = rpc.RuntimeDiscoveryServiceStub(channel).Describe(
                rt.DescribeRuntimeRequest(), metadata=headers, timeout=5
            )
            assert info.features["start_run"]
            revisions = rpc.RevisionServiceStub(channel)
            request = rt.FetchRevisionBundleRequest(
                tenant_id=_TENANT, app_id=_APP, revision_id=_REV, environment_id="default", generation=1
            )
            data = b"".join(c.data for c in revisions.FetchRevisionBundle(request, metadata=headers, timeout=5))
            assert json.loads(rt.RevisionBundle.FromString(data).dsl)["kind"] == "graph"
            request.tenant_id = str(uuid4())
            with pytest.raises(grpc.RpcError) as denied:
                list(revisions.FetchRevisionBundle(request, metadata=headers, timeout=5))
            assert denied.value.code() == grpc.StatusCode.NOT_FOUND
            request.tenant_id = _TENANT
            state = rpc.ExecutionStateServiceStub(channel)
            start = rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=b"{}")
            for invalid in [
                (),
                (("x-inner-api-key", "wrong"),),
                headers + headers,
                (("authorization", "Bearer " + _KEY),),
            ]:
                with pytest.raises(grpc.RpcError) as rejected:
                    state.StartRun(start, metadata=invalid, timeout=5)
                assert rejected.value.code() == grpc.StatusCode.UNAUTHENTICATED
            for foreign in [_identity(user=str(uuid4())), _identity(tenant=str(uuid4()))]:
                with pytest.raises(grpc.RpcError) as missing:
                    state.StartRun(rt.StartRunRequest(run_id=run_id, identity=foreign), metadata=headers, timeout=5)
                assert missing.value.code() == grpc.StatusCode.NOT_FOUND
            context = state.StartRun(start, metadata=headers, timeout=5)
            assert context.authorized_scope.tenant_id == _TENANT
            assert context.persist_node_executions
            node = rt.NodeExecution(execution_id="one", node_id="s", index=1, status="succeeded")
            save = rt.SaveNodeExecutionRequest(run_id=run_id, identity=_identity(), execution=node)
            state.SaveNodeExecution(save, metadata=headers, timeout=5)
            state.SaveNodeExecution(save, metadata=headers, timeout=5)
            end = rt.NodeExecution(execution_id="two", node_id="e", index=2, status="succeeded")
            node.status = "failed"
            batch = rt.BatchSaveNodeExecutionsRequest(run_id=run_id, identity=_identity(), executions=[end, node])
            with pytest.raises(grpc.RpcError) as conflict_batch:
                state.BatchSaveNodeExecutions(batch, metadata=headers, timeout=5)
            assert conflict_batch.value.code() == grpc.StatusCode.ALREADY_EXISTS
            page = rt.LoadNodeExecutionsRequest(run_id=run_id, identity=_identity(), page_size=1)
            first = state.LoadNodeExecutions(page, metadata=headers, timeout=5)
            assert list(first.executions) == [save.execution]
            assert not first.next_page_token
            batch.executions.pop()
            state.BatchSaveNodeExecutions(batch, metadata=headers, timeout=5)
            page.page_token = state.LoadNodeExecutions(page, metadata=headers, timeout=5).next_page_token
            assert page.page_token == "1"
            assert list(state.LoadNodeExecutions(page, metadata=headers, timeout=5).executions) == [end]
            with pytest.raises(grpc.RpcError) as duplicate:
                state.StartRun(start, metadata=headers, timeout=5)
            assert duplicate.value.code() == grpc.StatusCode.ALREADY_EXISTS
            with sqlite_session_factory.begin() as db:
                record = db.get(WorkflowRun, run_id)
                assert record
                assert record.status == WorkflowExecutionStatus.RUNNING
                publication = db.get(App, _APP)
                assert publication
                publication.workflow_id = None
            finish = rt.FinishRunRequest(
                run_id=run_id, identity=_identity(), status="SUCCEEDED", outputs_json=b'{"answer":"ok"}'
            )
            finish.identity.scope.generation = 2
            with pytest.raises(grpc.RpcError) as foreign_task:
                state.FinishRun(finish, metadata=headers, timeout=5)
            assert foreign_task.value.code() == grpc.StatusCode.NOT_FOUND
            finish.identity.scope.generation = 1
            state.FinishRun(finish, metadata=headers, timeout=5)
            state.FinishRun(finish, metadata=headers, timeout=5)
            with pytest.raises(grpc.RpcError) as closed:
                state.SaveNodeExecution(save, metadata=headers, timeout=5)
            assert closed.value.code() == grpc.StatusCode.NOT_FOUND
            finish.status = "FAILED"
            with pytest.raises(grpc.RpcError) as conflict:
                state.FinishRun(finish, metadata=headers, timeout=5)
            assert conflict.value.code() == grpc.StatusCode.ALREADY_EXISTS
            with sqlite_session_factory() as db:
                record = db.get(WorkflowRun, run_id)
                assert record
                assert record.status == WorkflowExecutionStatus.SUCCEEDED
                assert record.finished_at
                assert json.loads(record.outputs or "{}") == {"answer": "ok"}
    finally:
        server.stop(0).wait()


def _local(sessions: sessionmaker[Session], run_id: str, name: str) -> EmbeddedApplication:
    with sessions() as db:
        workflow = db.get_one(Workflow, _REV)
        return EmbeddedApplication(
            generator=WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run,
                knowledge_retrieval=make_knowledge_retriever(),
                repository_session_factory=sessions,
                trace_scope_factory=lambda **_kwargs: None,
            ),
            app=db.get_one(App, _APP),
            workflow=workflow,
            user=db.get_one(EndUser, _USER),
            pause=PauseStateLayerConfig(session_factory=sessions, state_owner_user_id=workflow.created_by),
            args={"inputs": {"name": name}},
            run_id=run_id,
            root_node_id=None,
            call_depth=0,
        )


def test_runtime_access_cannot_settle_a_local_task(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(sqlite_session_factory, chat=True)
    run_id, task_id = str(uuid4()), str(uuid4())
    uploaded = make_upload_file(
        tenant_id=_TENANT, created_by=_USER, created_by_role=CreatorUserRole.END_USER, size=70000
    )
    file_id = uploaded.id
    other = make_upload_file(tenant_id=_TENANT, created_by=_USER, created_by_role=CreatorUserRole.END_USER)
    other_id = other.id
    foreign_upload = make_upload_file(
        tenant_id=_TENANT, created_by=str(uuid4()), created_by_role=CreatorUserRole.END_USER
    )
    foreign_id = foreign_upload.id

    def read(key: str) -> Iterator[bytes]:
        assert key == "uploads/file-1"
        yield b"a" * 70000

    monkeypatch.setattr(storage, "load_stream", read)
    with sqlite_session_factory.begin() as db:
        workflow = db.get_one(Workflow, _REV)
        db.add_all([uploaded, other, foreign_upload])
        db.add(
            WorkflowRun(
                id=run_id,
                task_id=task_id,
                tenant_id=_TENANT,
                app_id=_APP,
                workflow_id=_REV,
                type=WorkflowType.WORKFLOW,
                version=workflow.version,
                graph=workflow.graph,
                inputs=json.dumps(
                    {"sys.files": [{"transfer_method": "local_file", "related_id": i} for i in (file_id, foreign_id)]}
                ),
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                created_by_role=CreatorUserRole.END_USER,
                created_by=_USER,
                status=WorkflowExecutionStatus.RUNNING,
            )
        )
    server = build_runtime_server(sqlite_session_factory, _KEY, _chat)
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    try:
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as channel:
            models = rpc.ModelServiceStub(channel)
            identity = _identity()
            identity.scope.generation = 0
            files = rpc.ToolAndComputeServiceStub(channel)
            for upload in (file_id, other_id, foreign_id):
                with pytest.raises(grpc.RpcError) as denied:
                    files.AuthorizeFiles(
                        rt.AuthorizeFilesRequest(
                            identity=identity, run_id=run_id, local_task_id=task_id, file_ids=[upload]
                        ),
                        metadata=_HEADERS,
                        timeout=5,
                    )
                assert denied.value.code() == grpc.StatusCode.INVALID_ARGUMENT
                with pytest.raises(grpc.RpcError) as denied:
                    list(
                        files.ReadFileStream(
                            rt.ReadFileRequest(
                                identity=identity,
                                run_id=run_id,
                                local_task_id=task_id,
                                file_id=upload,
                            ),
                            metadata=_HEADERS,
                            timeout=5,
                        )
                    )
                assert denied.value.code() == grpc.StatusCode.INVALID_ARGUMENT
            call = rt.InvokeModelRequest(
                run_id=run_id,
                node_id="m",
                identity=identity,
                model=rt.ModelRef(provider="test", model="demo", model_type="llm"),
                input_json=b'[{"role":"user","content":"local"}]',
            )
            for task in ("", str(uuid4()), task_id):
                call.local_task_id = task
                with pytest.raises(grpc.RpcError) as foreign:
                    list(models.InvokeModelStream(call, metadata=_HEADERS, timeout=5))
                assert foreign.value.code() == (
                    grpc.StatusCode.FAILED_PRECONDITION if task else grpc.StatusCode.NOT_FOUND
                )
            with pytest.raises(grpc.RpcError) as rejected:
                rpc.ExecutionStateServiceStub(channel).FinishRun(
                    rt.FinishRunRequest(run_id=run_id, identity=identity, status="SUCCEEDED"),
                    metadata=_HEADERS,
                    timeout=5,
                )
            assert rejected.value.code() == grpc.StatusCode.NOT_FOUND
            with sqlite_session_factory() as db:
                assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.RUNNING
    finally:
        server.stop(0).wait()


def test_local_application_invokes_and_reads_owned_run(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    _seed(sqlite_session_factory)
    local = _local(sqlite_session_factory, str(uuid4()), "local")
    request = local.request()
    request.actor.user_id = str(uuid4())
    with pytest.raises(ValueError, match="authorized request"):
        local.invoke(request)
    request = local.request()
    result = local.invoke(request)
    assert result.state == app.RUN_STATE_SUCCEEDED
    status = local.get_run_status(app.GetRunStatusRequest(app_id=_APP, run_id=request.run_id))
    assert status.state == result.state
    assert json.loads(status.outputs_json) == json.loads(result.outputs_json) == {"answer": "local"}
    with pytest.raises(LookupError):
        local.get_run_status(app.GetRunStatusRequest(app_id=str(uuid4()), run_id=request.run_id))
    with pytest.raises(ValueError, match="already admitted"):
        local.invoke(request)
    streaming = _local(sqlite_session_factory, str(uuid4()), "stream")
    events = list(streaming.invoke_stream(streaming.request()))
    assert events[0].WhichOneof("event") == "workflow_started"
    assert events[-1].workflow_finished.status == "succeeded"
    run_id = streaming.request().run_id
    cursor = app.AttachStreamRequest(app_id=_APP, run_id=run_id, after_seq=1)
    replay = list(streaming.attach_event_stream(cursor))
    assert replay == events[1:]
    replay[-1].Clear()
    assert list(streaming.attach_event_stream(cursor)) == events[1:]
    assert streaming.get_run_status(app.GetRunStatusRequest(app_id=_APP, run_id=run_id)).last_seq == len(events)
    cursor.after_seq = len(events) + 1
    with pytest.raises(IndexError):
        list(streaming.attach_event_stream(cursor))
    cursor.app_id = str(uuid4())
    with pytest.raises(LookupError):
        list(streaming.attach_event_stream(cursor))


@contextmanager
def _runner(
    sqlite_session_factory: sessionmaker[Session],
    stream_tool: StreamTool | None = None,
    retrieve: RetrieveKnowledge | None = None,
    resume_config: pytest.MonkeyPatch | None = None,
    stream_model: StreamModel = _chat,
    execute_code: ExecuteCode | None = None,
    render_template: RenderTemplate | None = None,
    http_proxy: HttpProxy | None = None,
    shared: bool | None = None,
) -> Generator[tuple[grpc.Channel, int]]:
    """Run a real local API host and runner for an already seeded workflow, closing both on exit."""
    if shared is None:
        shared = bool(os.getenv("DIFY_RUNNER_TEST_REDIS_SOCKET"))
    runner_dir = Path(__file__).resolve().parents[4] / "dify-runner"
    server = build_runtime_server(
        sqlite_session_factory,
        _KEY,
        stream_model,
        stream_tool,
        retrieve,
        execute_code=execute_code,
        render_template=render_template,
        http_proxy=http_proxy,
    )
    port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    process = subprocess.Popen(
        [
            os.environ["DIFY_RUNNER_TEST_BINARY"],
            "-port",
            "0",
            f"-shared-state={str(shared).lower()}",
            "-runtime-port",
            str(port),
        ],
        cwd=runner_dir,
        env={**os.environ, "INNER_API_KEY": _KEY},
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stderr is not None
        ready = process.stderr.readline()
        assert "local runner listening on" in ready, ready
        if resume_config:
            resume_config.setattr(dify_config, "APP_RUNNER_RESUME_ENDPOINT", ready.split()[-1])
            resume_config.setattr(dify_config, "APP_RUNNER_ENDPOINT", ready.split()[-1])
            resume_config.setattr(dify_config, "INNER_API_KEY", _KEY)
        with grpc.insecure_channel(ready.split()[-1]) as channel:
            yield channel, port
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stderr:
            assert not (errors := process.stderr.read()) or "DATA RACE" not in errors, errors
        server.stop(0).wait()


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize("outcome", ["submit", "timeout", "unconfigured", "rpc_denied", "workflow_tool"])
def test_runner_approval(
    sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    """Dispatch after commit without broker publication. Failed dispatch leaves an explicit claim available."""
    sessions = sqlite_session_factory
    _seed(sessions)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant_id, token: token)
    run_id = str(uuid4())
    request = _local(sessions, run_id, "").request()
    request.inputs_json = b"{}"
    request.allow_pause = True
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "h",
                "data": {
                    "type": "human-input",
                    "version": "2",
                    "title": "Review",
                    "form_content": "Approve this?",
                    "recipients_spec": [{"type": "initiator"}],
                    "message_template": {"subject": "Review", "body": "Review {{#url#}}"},
                    "debug_mode": {"enabled": False, "channels": []},
                    "user_actions": [{"id": "approve", "title": "Approve"}],
                },
            },
            *[
                {
                    "id": e,
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "answer", "value_selector": ["h", "__action_id"]}],
                    },
                }
                for e in ("yes", "timeout")
            ],
        ],
        "edges": [
            {"source": "s", "target": "h"},
            {"source": "h", "target": "yes", "sourceHandle": "approve"},
            {"source": "h", "target": "timeout", "sourceHandle": "__timeout"},
        ],
    }
    with sessions.begin() as db:
        root = db.get_one(Workflow, _REV)
        if outcome == "workflow_tool":
            _install_approval_tool(db, root, graph)
        else:
            root.graph = json.dumps(graph)
    with _runner(sessions) as (channel, _):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        events = list(application.invoke_stream(request))
        assert events[-1].event_type == "workflow_paused", events
        paused = events[-1].workflow_paused
        assert paused.form_id
        pause_seq = events[-1].seq
        if outcome != "workflow_tool":
            assert pause_seq == 5
        resume = app.ResumeRunRequest(
            app_id=_APP,
            run_id=run_id,
            pause_id=paused.pause_id,
            revision_id=_REV,
            actor=request.actor,
            generation=request.generation,
            pause_type="hitl_required",
        )
        with pytest.raises(grpc.RpcError) as early:
            list(application.resume_run(resume))
        assert early.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    tenant = TenantId(_TENANT)
    repo = DifyAPISQLAlchemyWorkflowRunRepository(sessions)
    entity = repo.get_workflow_pause(run_id)
    assert entity is not None
    snapshot = load_workflow_pause_snapshot(entity, session_factory=sessions)
    if outcome == "workflow_tool":
        from dataclasses import replace

        from repositories.workflow.runtime_forms import approval_frame
        from repositories.workflow.runtime_pins import approval_source_graph
        from services.app_runtime import MissingPublicationError, Revision

        assert getattr(snapshot.reasons[0], "node_id", None) == "invoke"
        frame = approval_frame(snapshot.runtime_state, "h")
        ((caller, payload),) = frame.callers
        assert caller == "invoke"
        changed = payload.model_copy(update={"source_workflow_version": "changed"})
        with sessions() as db, pytest.raises(MissingPublicationError, match="approval source changed"):
            approval_source_graph(
                db,
                Revision(_TENANT, _APP, _REV, 0),
                db.get_one(Workflow, _REV).graph,
                replace(frame, callers=((caller, changed),)),
            )
    prepared = snapshot.v2_forms[paused.form_id]
    assert prepared.form_token
    token = prepared.form_token.get_secret_value()
    assert token.encode() not in b"".join(objects.values())
    assert token not in str(events)
    timeout = outcome == "timeout"
    with _runner(sessions, resume_config=monkeypatch) as (channel, _):
        if outcome == "unconfigured":
            monkeypatch.setattr(dify_config, "APP_RUNNER_RESUME_ENDPOINT", None)
            monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", None)
        if outcome == "rpc_denied":
            monkeypatch.setattr(dify_config, "INNER_API_KEY", "wrong-key")
        if timeout:
            with sessions.begin() as db:
                db.get_one(HumanInputForm, paused.form_id).expiration_time = naive_utc_now() - timedelta(seconds=10)
            handle_form_timeouts(session_factory=sessions, tenant_id=tenant, app_id=_APP, workflow_run_id=run_id)
        else:
            service = HumanInputSubmissionService(session_factory=sessions)
            with pytest.raises(HumanInputFormError):
                service.submit_service_api_form(
                    actor=ServiceAPIFormActor(tenant, str(uuid4())),
                    end_user_id=_USER,
                    form_token=token,
                    action="approve",
                    inputs={},
                )
            service.submit_service_api_form(
                actor=ServiceAPIFormActor(tenant, _APP),
                end_user_id=_USER,
                form_token=token,
                action="approve",
                inputs={},
            )
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        if outcome in ("unconfigured", "rpc_denied"):
            # A stale task must not pick up a committed standalone decision even with a valid endpoint.
            monkeypatch.setattr(dify_config, "INNER_API_KEY", _KEY)
            monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))
            monkeypatch.setattr(
                execution.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda **_kwargs: repo
            )
            execution._resume_app_execution({"workflow_run_id": run_id}, knowledge_retrieval=make_knowledge_retriever())
            with sessions() as db:
                assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.PAUSED
                assert db.get_one(WorkflowPause, paused.pause_id).resumed_at is None
            resumed = list(application.resume_run(resume))
        else:
            resumed = list(
                application.attach_event_stream(
                    app.AttachStreamRequest(app_id=_APP, run_id=run_id, after_seq=pause_seq, tenant_id=_TENANT)
                )
            )
        assert resumed[0].seq == pause_seq + 1
        if outcome != "workflow_tool":
            assert resumed[1].node_started.id == events[-2].node_started.id
        assert resumed[-1].event_type == "workflow_finished", resumed
        assert json.loads(resumed[-1].workflow_finished.outputs_json) == {"answer": "" if timeout else "approve"}


def _install_approval_tool(db: Session, root: Workflow, graph: dict[str, object]) -> None:
    """Give the child sole ownership of the approval and expose its result through a pinned caller."""
    child_app, child_id = str(uuid4()), str(uuid4())
    provider = WorkflowToolProvider(
        tenant_id=_TENANT,
        app_id=child_app,
        user_id=root.created_by,
        version="1",
        name="review",
        label="Review",
        icon="{}",
        description="Review",
        parameter_configuration="[]",
    )
    db.add_all(
        [
            provider,
            App(
                id=child_app,
                tenant_id=_TENANT,
                name="Review",
                mode=AppMode.WORKFLOW,
                workflow_id=child_id,
                enable_site=False,
                enable_api=False,
            ),
            Workflow(
                id=child_id,
                tenant_id=_TENANT,
                app_id=child_app,
                type=WorkflowType.WORKFLOW,
                version="1",
                graph=json.dumps(graph),
                _features="{}",
                created_by=root.created_by,
            ),
        ]
    )
    db.flush()
    root.graph = json.dumps(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
                {
                    "id": "invoke",
                    "data": {
                        "type": "tool",
                        "title": "Review",
                        "provider_type": "workflow",
                        "provider_id": provider.id,
                        "provider_name": "review",
                        "tool_name": "review",
                        "tool_label": "Review",
                        "tool_configurations": {},
                        "tool_parameters": {},
                    },
                },
                {
                    "id": "end",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [
                            {"variable": "answer", "value_selector": ["invoke", "answer"]},
                        ],
                    },
                },
            ],
            "edges": [{"source": "s", "target": "invoke"}, {"source": "invoke", "target": "end"}],
        }
    )
    pin_workflow_tools(db, root, policy=runtime_policy_from_config())


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_scheduling_handoff_to_another_runner(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(sqlite_session_factory)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    run_id = str(uuid4())
    shared = bool(os.getenv("DIFY_RUNNER_TEST_REDIS_SOCKET"))
    request = _local(sqlite_session_factory, run_id, "carried input").request()
    request.allow_pause = True
    request.pause_before_start = True
    with _runner(sqlite_session_factory, shared=shared) as (channel, _):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        events = list(application.invoke_stream(request))
        assert [event.event_type for event in events] == ["workflow_started", "workflow_paused"], events
        pause_id = events[-1].workflow_paused.pause_id
        assert pause_id
        assert events[-1].seq == 2
        status = application.get_run_status(app.GetRunStatusRequest(app_id=_APP, run_id=run_id, tenant_id=_TENANT))
        assert status.status == "PAUSED"
        assert json.loads(status.pause_reasons[0].payload_json)["pause_id"] == pause_id
        rendered = stream_response(events[-1], chat=False)
        assert isinstance(rendered, dict)
        assert rendered["data"]["pause_id"] == pause_id
        assert rendered["data"]["reasons"] == [{"type": "scheduled_pause", "pause_id": pause_id}]
        request.run_id = str(uuid4())
        blocked = application.invoke(request)
        assert blocked.status == "PAUSED"
        same = app.ResumeRunRequest(
            app_id=_APP,
            run_id=request.run_id,
            revision_id=_REV,
            actor=request.actor,
            generation=request.generation,
            pause_type="scheduled_pause",
            pause_id=json.loads(blocked.pause_reasons[0].payload_json)["pause_id"],
        )
        resumed = list(application.resume_run(same))
        assert resumed[0].seq == 3
        assert resumed[-1].event_type == "workflow_finished"
    with sqlite_session_factory.begin() as db:
        db.get_one(App, _APP).workflow_id = str(uuid4())
        assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.PAUSED
    with _runner(sqlite_session_factory, shared=shared) as (channel, _):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        if shared:
            assert (
                application.get_run_status(
                    app.GetRunStatusRequest(app_id=_APP, run_id=run_id, tenant_id=_TENANT)
                ).status
                == "PAUSED"
            )
        resume = app.ResumeRunRequest(
            app_id=_APP,
            run_id=run_id,
            pause_id=pause_id,
            revision_id=_REV,
            actor=request.actor,
            generation=request.generation,
            pause_type="scheduled_pause",
        )
        events = list(application.resume_run(resume))
        assert events[0].workflow_started.reason == "resumption"
        assert [event.seq for event in events] == list(range(3, 3 + len(events)))
        assert events[-1].event_type == "workflow_finished", events
        assert json.loads(events[-1].workflow_finished.outputs_json) == {"answer": "carried input"}
        if shared:
            cursor = app.AttachStreamRequest(tenant_id=_TENANT, app_id=_APP, run_id=run_id, after_seq=2)
            assert list(application.attach_event_stream(cursor)) == events
            cursor.expected_task_id = status.task_id
            with pytest.raises(grpc.RpcError) as wrong_attempt:
                list(application.attach_event_stream(cursor))
            assert wrong_attempt.value.code() == grpc.StatusCode.FAILED_PRECONDITION
            cursor.expected_task_id = ""
            cursor.after_seq = 1
            with pytest.raises(grpc.RpcError) as invalid_cursor:
                list(application.attach_event_stream(cursor))
            assert invalid_cursor.value.code() == grpc.StatusCode.OUT_OF_RANGE
        with pytest.raises(grpc.RpcError) as duplicate:
            list(application.resume_run(resume))
        assert duplicate.value.code() == grpc.StatusCode.ALREADY_EXISTS
        with sqlite_session_factory() as db:
            run = db.get_one(WorkflowRun, run_id)
            assert run.status == WorkflowExecutionStatus.SUCCEEDED
            assert run.total_steps == 2


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_cross_replica_resume_reconciles_stale_status_and_enforces_epoch_fence(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Persisted ownership routes across replicas and rollback, reconciles stale PAUSED, and rejects stale epochs."""
    sessions = sqlite_session_factory
    _seed(sessions)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", _KEY)
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", None)

    runner_dir = Path(__file__).resolve().parents[4] / "dify-runner"
    server = build_runtime_server(sessions, _KEY, _chat)
    host_port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()

    def spawn(runner_id: str) -> tuple[subprocess.Popen[str], str]:
        proc = subprocess.Popen(
            [
                os.environ["DIFY_RUNNER_TEST_BINARY"],
                "-port",
                "0",
                "-runner-id",
                runner_id,
                "-shared-state=false",
                "-runtime-port",
                str(host_port),
            ],
            cwd=runner_dir,
            env={**os.environ, "INNER_API_KEY": _KEY},
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stderr is not None
        ready = proc.stderr.readline()
        assert "local runner listening on" in ready, ready
        return proc, ready.split()[-1]

    p1, addr1 = spawn("replica-1")
    p2, addr2 = spawn("replica-2")
    try:
        run_id = str(uuid4())
        request = _local(sessions, run_id, "across replicas").request()
        request.allow_pause = True
        request.pause_before_start = True
        with grpc.insecure_channel(addr1) as ch1, grpc.insecure_channel(addr2) as ch2:
            app1 = GrpcApplication(ch1, key=_KEY, timeout=15)
            app2 = GrpcApplication(ch2, key=_KEY, timeout=15)
            h1, h2 = app1.health_check(), app2.health_check()
            assert (h1.runner_id, h2.runner_id) == ("replica-1", "replica-2")

            paused_events = list(app1.invoke_stream(request))
            pause_id = paused_events[-1].workflow_paused.pause_id
            with sessions() as db:
                route0 = db.get_one(WorkflowRunRoute, run_id)
                assert route0.runner_id == "replica-1"
                assert route0.runner_endpoint == addr1
                assert route0.runner_epoch == h1.runner_epoch
                assert route0.attempt_id == ""
                task0 = route0.task_id

            # Cross-process resume on replica-2 while replica-1 remains alive with stale PAUSED status.
            resumed = list(
                app2.resume_run(
                    app.ResumeRunRequest(
                        app_id=_APP,
                        run_id=run_id,
                        pause_id=pause_id,
                        revision_id=_REV,
                        actor=request.actor,
                        generation=request.generation,
                        pause_type="scheduled_pause",
                    )
                )
            )
            assert resumed[-1].event_type == "workflow_finished"
            # Replica-1 still reports stale PAUSED for task0.
            stale_r1 = app1.get_run_status(app.GetRunStatusRequest(app_id=_APP, run_id=run_id, tenant_id=_TENANT))
            assert stale_r1.status == "PAUSED"
            assert stale_r1.task_id == task0

            with sessions() as db:
                run = db.get_one(WorkflowRun, run_id)
                route1 = db.get_one(WorkflowRunRoute, run_id)
                assert route1.runner_id == "replica-2"
                assert route1.runner_endpoint == addr2
                assert route1.runner_epoch == h2.runner_epoch
                assert route1.attempt_id
                assert route1.task_id == run.task_id != task0

            # Routed status queries replica-2 (even with rollback and no global endpoint) without stale PAUSED.
            router = LocalRouter(session_factory=sessions)
            scheduler = LocalScheduler(router=router)
            status = get_run_status(run, scheduler=scheduler, router=router, session_factory=sessions)
            assert status.status == "SUCCEEDED"
            assert status.task_id == run.task_id
            assert status.last_seq == resumed[-1].seq

            # Simulate replica-2 restart/epoch drift: replay rejects stale epoch, status reconciles cleanly from DB.
            with sessions.begin() as db:
                db.get_one(WorkflowRunRoute, run_id).runner_epoch = h2.runner_epoch - 1
            with pytest.raises(StaleRunnerEpochError):
                list(replay_remote(run, scheduler=scheduler, router=router, session_factory=sessions))
            reconciled = get_run_status(run, scheduler=scheduler, router=router, session_factory=sessions)
            assert reconciled.status == "SUCCEEDED"
            assert reconciled.task_id == run.task_id
            assert json.loads(reconciled.outputs_json) == {"answer": "across replicas"}
    finally:
        for proc in (p1, p2):
            proc.terminate()
            proc.wait(timeout=10)
        server.stop(0).wait()


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_stop_reaches_owner_when_direct_rpc_misses(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from adapters.app_runner import coordination

    sessions = sqlite_session_factory
    _seed(sessions, chat=True)
    entered, release = Event(), Event()
    cache: dict[str, str] = {}
    redis = Mock()
    redis.get.side_effect = cache.get
    redis.setex.side_effect = lambda key, _ttl, value: cache.__setitem__(key, value)
    monkeypatch.setattr(coordination, "redis_client", redis)
    monkeypatch.setattr(app_task_service, "get_session_maker", lambda: sessions)
    monkeypatch.setattr("adapters.app_runner.remote_application.stop_remote", lambda *_, **__: False)

    def blocked(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[str]:
        entered.set()
        if release.wait(15):
            yield "late"

    run_id = str(uuid4())
    with _runner(sessions, resume_config=monkeypatch, stream_model=blocked) as (channel, _):
        try:
            client = GrpcApplication(channel, key=_KEY, timeout=12)
            admitted = client.start(_local(sessions, run_id, "blocked").request())
            with sessions() as db:
                route = db.get_one(WorkflowRunRoute, run_id)
                assert route.runner_endpoint == dify_config.APP_RUNNER_ENDPOINT
                assert route.runner_epoch == admitted.runner_epoch
                assert route.execution_deadline is not None
                task_id = route.task_id
            assert entered.wait(8)
            assert app_task_service.AppTaskService.stop_workflow_task(
                tenant_id=_TENANT,
                app_id=_APP,
                task_id=task_id,
                app_mode=AppMode.WORKFLOW,
                owner=(CreatorUserRole.END_USER, _USER),
            )
            assert cache
            list(client.attach_event_stream(app.AttachStreamRequest(tenant_id=_TENANT, app_id=_APP, run_id=run_id)))
            redis.get.assert_called()
            with sessions() as db:
                assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.STOPPED
        finally:
            release.set()


@pytest.mark.skipif(not os.getenv("DIFY_RUNNER_TEST_REDIS_SOCKET"), reason="requires an isolated Redis socket")
def test_redis_replay_idempotence_and_eviction() -> None:
    from adapters.app_runner import replay
    from services.app_runtime import RunConflictError

    key = rt.ReplayKey(tenant_id=_TENANT, app_id=_APP, run_id=str(uuid4()), task_id=str(uuid4()))
    replay.publish(rt.ReplayUpdate(key=key, status=b"running", answer="seed"))
    batch = rt.ReplayUpdate(key=key, status=b"running", events=[b"x"] * 512, answer="tail", reasoning="r")
    replay.publish(batch)
    replay.publish(batch)
    current = replay.read(rt.ReplayQuery(key=key, status_only=True))
    assert current.answer == "seedtail"
    assert current.reasoning == "r"
    with pytest.raises(RunConflictError):
        replay.publish(rt.ReplayUpdate(key=key, after_seq=510, events=[b"late"]))
    replay.publish(rt.ReplayUpdate(key=key, after_seq=512, status=b"done", events=[b"end"], terminal=True))
    assert replay.read(rt.ReplayQuery(key=key)).expired
    first = replay.read(rt.ReplayQuery(key=key, after_seq=1))
    assert not first.terminal
    assert len(first.events) == 64
    last = replay.read(rt.ReplayQuery(key=key, after_seq=512))
    assert last.terminal
    assert list(last.events) == [b"end"]


@pytest.mark.skipif(
    not (os.getenv("DIFY_RUNNER_TEST_BINARY") and os.getenv("DIFY_RUNNER_TEST_REDIS_SOCKET")),
    reason="requires an isolated Redis socket and two Go runners",
)
def test_shared_runner_cross_replica_stop_status_and_replay(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sessions = sqlite_session_factory
    _seed(sessions, chat=True)
    entered, release = Event(), Event()

    def blocked(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[str]:
        yield "partial"
        entered.set()
        if release.wait(20):
            yield "late"

    run_id = str(uuid4())
    query = app.GetRunStatusRequest(tenant_id=_TENANT, app_id=_APP, run_id=run_id)
    attach = app.AttachStreamRequest(tenant_id=_TENANT, app_id=_APP, run_id=run_id)
    with _runner(sessions, shared=True) as (channel_b, _):
        b = GrpcApplication(channel_b, key=_KEY, timeout=12)
        with _runner(sessions, stream_model=blocked, shared=True) as (channel_a, _):
            a = GrpcApplication(channel_a, key=_KEY, timeout=12)
            try:
                started = a.start(_local(sessions, run_id, "blocked").request())
                assert entered.wait(8)
                status = b.get_run_status(query)
                assert status.status == "RUNNING"
                assert status.task_id == a.get_run_status(query).task_id
                stop = app.StopRequest(
                    tenant_id=_TENANT,
                    app_id=_APP,
                    run_id=run_id,
                    expected_runner_epoch=started.runner_epoch,
                    expected_task_id=status.task_id,
                )
                stop.expected_runner_epoch += 1
                with pytest.raises(grpc.RpcError) as stale:
                    b.stop(stop)
                assert stale.value.code() == grpc.StatusCode.FAILED_PRECONDITION
                stop.expected_runner_epoch = started.runner_epoch
                assert b.stop(stop).accepted
                events = list(b.attach_event_stream(attach))
                assert events[0].event_type == "workflow_started"
                assert any(e.event_type == "workflow_stopped" for e in events)
            finally:
                release.set()
        assert b.get_run_status(query).status == "STOPPED"
        attach.after_seq = events[0].seq
        assert list(b.attach_event_stream(attach)) == events[1:]
        query.tenant_id = str(uuid4())
        with pytest.raises(grpc.RpcError) as foreign:
            b.get_run_status(query)
        assert foreign.value.code() == grpc.StatusCode.NOT_FOUND


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_rollback_keeps_running_attempt_on_runner(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rollback cannot redirect an authorized running task's stop or replay to Redis."""
    sessions = sqlite_session_factory
    _seed(sessions, chat=True)
    entered, release = Event(), Event()

    def wait_for_stop(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[str]:
        entered.set()
        if release.wait(15):
            yield "late"

    monkeypatch.setattr(app_task_service, "get_session_maker", lambda: sessions)
    run_id = str(uuid4())
    with _runner(sessions, resume_config=monkeypatch, stream_model=wait_for_stop) as (channel, _):
        try:
            application = GrpcApplication(channel, key=_KEY, timeout=15)
            application.start(_local(sessions, run_id, "blocked").request())
            assert entered.wait(10)
            with sessions() as db:
                run = db.get_one(WorkflowRun, run_id)
                assert run.task_id
                stream = build_workflow_event_stream(
                    app_mode=AppMode.WORKFLOW,
                    workflow_run=run,
                    tenant_id=_TENANT,
                    app_id=_APP,
                    session_maker=sessions,
                    human_input_surface=HumanInputSurface.SERVICE_API,
                )
                start = next(stream)
                assert isinstance(start, dict)
                assert start["event"] == "workflow_started"

                def stop(actor: str) -> bool:
                    return app_task_service.AppTaskService.stop_workflow_task(
                        tenant_id=_TENANT,
                        app_id=_APP,
                        task_id=run.task_id,
                        app_mode=AppMode.WORKFLOW,
                        owner=(CreatorUserRole.END_USER, actor),
                    )

                assert not stop(str(uuid4()))
                with pytest.raises(StaleRunnerEpochError):
                    stop_remote(
                        run,
                        expected_runner_epoch=1,
                        router=LocalRouter(session_factory=sessions),
                        scheduler=LocalScheduler(router=LocalRouter(session_factory=sessions)),
                        session_factory=sessions,
                    )
                # Clear global APP_RUNNER_ENDPOINT to prove persisted WorkflowRunRoute still routes Stop on rollback.
                monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", None)
                assert stop(_USER)
                release.set()
                last = list(stream)[-1]
                assert isinstance(last, dict)
                assert last["data"]["status"] == "stopped"
            with sessions() as db:
                assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.STOPPED
        finally:
            release.set()


def test_route_requires_exact_publication(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Reject unavailable publications, malformed moderation policies and invalid files before dispatch."""
    _seed(sqlite_session_factory)
    with sqlite_session_factory() as db:
        model = db.get_one(App, _APP)
        workflow = db.get_one(Workflow, _REV)
        user = db.get_one(EndUser, _USER)

        def select_route(args: dict[str, object]) -> app.InvokeRequest | None:
            return selected_request(
                app=model,
                workflow=workflow,
                user=user,
                args=args,
                run_id=str(uuid4()),
                generator_factory=RunnerInputs,
            )

        assert select_route({"inputs": {"name": "local"}}) is not None
        assert select_route({"inputs": {"name": "remote"}}) is not None
        assert select_route({"inputs": {}, "files": [{"id": "file"}]}) is None
        workflow._features = '{"sensitive_word_avoidance":{"enabled":true}}'
        assert select_route({"inputs": {"name": "malformed-mod"}}) is None
        workflow._features = json.dumps(
            {"sensitive_word_avoidance": {"enabled": True, "type": "keywords", "config": {"keywords": "bad"}}}
        )
        assert select_route({"inputs": {"name": "moderated"}}) is not None
        model.workflow_id = None
        assert select_route({"inputs": {"name": "unpublished"}}) is None


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_service_api_standalone_dispatch(
    sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exact publication gets one remote invocation. Failed RPCs must never be retried locally."""
    sessions = sqlite_session_factory
    _seed(sessions)
    monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(AppGenerateService, "get_max_active_requests", staticmethod(lambda _app: 0))
    monkeypatch.setattr(RateLimit, "enter", lambda _self, key: key)
    monkeypatch.setattr(RateLimit, "flush_cache", lambda _self, **_kwargs: None)
    monkeypatch.setattr(RateLimit, "exit", lambda _self, _key: None)
    service = AppGenerateService(knowledge_retrieval=make_knowledge_retriever())
    with _runner(sessions, resume_config=monkeypatch) as (_, _port), sessions() as db:
        model = db.get_one(App, _APP)
        user = db.get_one(EndUser, _USER)

        def invoke(streaming: bool) -> object:
            return service.generate(
                app_model=model,
                user=user,
                args={"inputs": {"name": "routed", "ignored": "private"}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=streaming,
                session=db,
            )

        result = invoke(False)
        assert isinstance(result, dict)
        assert result["data"]["outputs"] == {"answer": "routed"}
        events = [json.loads(frame.removeprefix("data: ")) for frame in cast(Iterator[str], invoke(True))]
        assert events[0]["event"] == "workflow_started"
        assert events[-1]["data"]["outputs"] == {"answer": "routed"}
        job_id = str(uuid4())
        job = service.generate(
            app_model=model,
            user=user,
            args={"inputs": {"name": "job"}},
            invoke_from=InvokeFrom.SERVICE_API,
            streaming=True,
            session=db,
            streamed_run_id=job_id,
            stream_idle_timeout=5,
        )
        job_events = [json.loads(frame.removeprefix("data: ")) for frame in cast(Iterator[str], job)]
        assert job_events[-1]["workflow_run_id"] == job_id
        assert job_events[-1]["data"]["outputs"] == {"answer": "job"}
        from dify_runner_core.constants import RunnerInvokeFrom

        from adapters.app_runner.internal import invoke_internal

        plugin = invoke_internal(
            app=model,
            workflow=db.get_one(Workflow, _REV),
            user=user,
            args={"inputs": {"name": "reverse"}},
            streaming=False,
            call_depth=1,
            source=RunnerInvokeFrom.PLUGIN,
        )
        assert isinstance(plugin, dict)
        assert plugin["data"]["outputs"] == {"answer": "reverse"}
        for run_id in [result["workflow_run_id"], events[-1]["workflow_run_id"]]:
            record = db.get_one(WorkflowRun, run_id)
            assert owns_initial_run(record)
            assert json.loads(record.inputs or "{}") == {"name": "routed"}
        monkeypatch.setattr(dify_config, "INNER_API_KEY", "bad-key")
        with pytest.raises(grpc.RpcError) as denied:
            invoke(False)
        assert denied.value.code() == grpc.StatusCode.UNAUTHENTICATED


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_published_workflow_through_runner(sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed(sqlite_session_factory, chat=True)
    with _runner(sqlite_session_factory) as (channel, port):
        runner = endpoint.ApplicationServiceStub(channel)
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        with pytest.raises(grpc.RpcError) as unauth:
            runner.HealthCheck(app.HealthCheckRequest(), timeout=5)
        assert unauth.value.code() == grpc.StatusCode.UNAUTHENTICATED
        with pytest.raises(grpc.RpcError) as rejected:
            list(runner.InvokeStream(app.InvokeRequest(), metadata=_HEADERS + _HEADERS, timeout=5))
        assert rejected.value.code() == grpc.StatusCode.UNAUTHENTICATED
        for name in ["first", "second"]:
            run_id = str(uuid4())
            request = _local(sqlite_session_factory, run_id, name).request()
            request.runtime_endpoint = f"127.0.0.1:{port}"
            result = application.invoke(request)
            assert result.status == "SUCCEEDED", result.error
            status = application.get_run_status(app.GetRunStatusRequest(app_id=_APP, run_id=run_id, tenant_id=_TENANT))
            assert status.state == result.state == app.RUN_STATE_SUCCEEDED
            assert status.workflow_id == result.workflow_id == _REV
            assert status.outputs_json == result.outputs_json
            events = list(
                application.attach_event_stream(app.AttachStreamRequest(app_id=_APP, run_id=run_id, tenant_id=_TENANT))
            )
            assert all(event.WhichOneof("event") and not event.payload_json for event in events)
            assert events[0].workflow_started.workflow_id == _REV
            terminal = stream_response(events[-1], chat=False)
            assert isinstance(terminal, dict)
            assert terminal["event"] == "workflow_finished"
            assert terminal["workflow_run_id"] == run_id
            assert terminal["data"]["status"] == "succeeded"
            assert terminal["data"]["outputs"] == {"answer": "Hello " + name}
            with sqlite_session_factory() as db:
                record = db.get(WorkflowRun, run_id)
                assert record
                assert record.task_id == result.task_id == status.task_id == terminal["task_id"]
                assert record.total_steps == 3
                assert record.status == WorkflowExecutionStatus.SUCCEEDED
                assert json.loads(record.outputs or "{}") == {"answer": "Hello " + name}
        request = _local(sqlite_session_factory, str(uuid4()), "stream").request()
        streamed = list(application.invoke_stream(request))
        assert streamed[0].WhichOneof("event") == "workflow_started"
        assert json.loads(streamed[-1].workflow_finished.outputs_json) == {"answer": "Hello stream"}
        assert all(event.run_id == request.run_id and not event.payload_json for event in streamed)
        request = _local(sqlite_session_factory, str(uuid4()), "async").request()
        started = application.start(request)
        assert started.accepted
        assert started.run_id == request.run_id
        stop = app.StopRequest(
            app_id=_APP, run_id=request.run_id, expected_runner_epoch=started.runner_epoch + 1, tenant_id=_TENANT
        )
        with pytest.raises(grpc.RpcError) as stale:
            application.stop(stop)
        assert stale.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        cursor = app.AttachStreamRequest(app_id=_APP, run_id=request.run_id, tenant_id=_TENANT)
        events = list(application.attach_event_stream(cursor))
        assert events[-1].workflow_finished.status == "succeeded"
        cursor.after_seq = events[0].seq
        assert list(application.attach_event_stream(cursor)) == events[1:]
        cursor.app_id = str(uuid4())
        with pytest.raises(grpc.RpcError) as foreign:
            list(application.attach_event_stream(cursor))
        assert foreign.value.code() == grpc.StatusCode.NOT_FOUND
        stop.expected_runner_epoch = started.runner_epoch
        assert not application.stop(stop).accepted
        with pytest.raises(grpc.RpcError) as unsupported:
            list(application.resume_run(app.ResumeRunRequest(app_id=_APP, run_id=request.run_id)))
        assert unsupported.value.code() == grpc.StatusCode.UNIMPLEMENTED


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_knowledge_search_forwards_authorized_query_attachments(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed(sqlite_session_factory, chat=True)
    dataset_id = str(uuid4())
    upload = make_upload_file(tenant_id=_TENANT, created_by=_USER, created_by_role=CreatorUserRole.END_USER)
    file_id = upload.id
    with sqlite_session_factory.begin() as db:
        workflow = db.get_one(Workflow, _REV)
        graph = json.loads(workflow.graph)
        graph["nodes"][2]["data"] = {
            "type": "knowledge-retrieval",
            "title": "Search",
            "dataset_ids": [dataset_id],
            "query_variable_selector": ["s", "name"],
            "query_attachment_selector": ["sys", "files"],
            "multiple_retrieval_config": {"top_k": 3, "reranking_enable": False},
        }
        graph["nodes"][1]["data"]["outputs"][0]["value_selector"] = ["m", "result"]
        workflow.graph = json.dumps(graph)
        db.add_all(
            [
                upload,
                AppDatasetJoin(app_id=_APP, dataset_id=dataset_id),
                make_dataset(
                    dataset_id=dataset_id, tenant_id=_TENANT, provider="vendor", created_by=workflow.created_by
                ),
            ]
        )
    retriever = RecordingKnowledgeRetriever()
    with _runner(sqlite_session_factory, retrieve=build_search(app, retriever)) as (channel, _):
        request = _local(sqlite_session_factory, str(uuid4()), "docs").request()
        request.files_json = json.dumps(
            [{"transfer_method": "local_file", "type": "document", "upload_file_id": file_id}]
        ).encode()
        result = GrpcApplication(channel, key=_KEY, timeout=15).invoke(request)
        assert result.status == "SUCCEEDED", result.error
        ((search, _),) = retriever.requests
        assert search.attachment_ids == [file_id]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_standalone_knowledge_search(app: Flask, sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed(sqlite_session_factory, chat=True)
    dataset_id = str(uuid4())
    with sqlite_session_factory.begin() as db:
        workflow = db.get_one(Workflow, _REV)
        graph = json.loads(workflow.graph)
        graph["nodes"][2]["data"] = {
            "type": "knowledge-retrieval",
            "title": "Search",
            "dataset_ids": [dataset_id],
            "retrieval_mode": "multiple",
            "query_variable_selector": ["s", "name"],
            "multiple_retrieval_config": {"top_k": 3, "reranking_enable": False, "score_threshold": 0.4},
        }
        graph["nodes"][1]["data"]["outputs"][0]["value_selector"] = ["m", "result"]
        workflow.graph = json.dumps(graph)
        binding = AppDatasetJoin(app_id=_APP, dataset_id=dataset_id)
        binding_id = binding.id
        db.add_all(
            [
                binding,
                make_dataset(
                    dataset_id=dataset_id, tenant_id=_TENANT, provider="vendor", created_by=workflow.created_by
                ),
            ]
        )
    retriever = RecordingKnowledgeRetriever()
    retriever.result.sources.append(
        Source(
            title="Guide",
            content="使用说明",
            summary="Intro",
            metadata=SourceMetadata(
                dataset_id=dataset_id,
                dataset_name="Docs",
                document_id="doc",
                document_name="Guide",
                segment_id="part",
                score=0.9,
                data_source_type="upload_file",
                doc_metadata={"private": "hidden"},
            ),
        )
    )
    adapter = build_search(app, retriever)
    with (
        _runner(sqlite_session_factory, retrieve=None) as (_, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        with pytest.raises(grpc.RpcError) as disabled:
            rpc.ExecutionStateServiceStub(host).StartRun(
                rt.StartRunRequest(run_id=str(uuid4()), identity=_identity(), inputs_json=b'{"name":"docs"}'),
                metadata=_HEADERS,
                timeout=5,
            )
        assert disabled.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    with (
        _runner(sqlite_session_factory, retrieve=adapter) as (channel, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        request = _local(sqlite_session_factory, str(uuid4()), "docs").request()
        result = application.invoke(request)
        assert result.status == "SUCCEEDED", result.error
        (citation,) = json.loads(result.outputs_json)["answer"]
        assert citation["content"] == "使用说明"
        assert citation["metadata"]["dataset_id"] == dataset_id
        assert citation["metadata"]["score"] == 0.9
        assert b"hidden" not in result.outputs_json
        ((search, _),) = retriever.requests
        assert (search.tenant_id, search.app_id, search.user_id) == (_TENANT, _APP, _USER)
        assert (search.dataset_ids, search.query, search.top_k, search.score_threshold) == (
            [dataset_id],
            "docs",
            3,
            0.4,
        )
        state = rpc.ExecutionStateServiceStub(host)
        knowledge = rpc.KnowledgeServiceStub(host)
        with pytest.raises(grpc.RpcError) as finished:
            knowledge.RetrieveKnowledge(
                rt.KnowledgeQuery(run_id=request.run_id, identity=_identity(), node_id="m", query="docs"),
                metadata=_HEADERS,
                timeout=5,
            )
        assert finished.value.code() == grpc.StatusCode.NOT_FOUND
        bundle = b"".join(
            chunk.data
            for chunk in rpc.RevisionServiceStub(host).FetchRevisionBundle(
                rt.FetchRevisionBundleRequest(
                    tenant_id=_TENANT, app_id=_APP, revision_id=_REV, environment_id="default", generation=1
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        )
        assert dataset_id.encode() not in bundle
        assert b"multiple_retrieval_config" not in bundle
        run_id = str(uuid4())
        state.StartRun(
            rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=request.inputs_json),
            metadata=_HEADERS,
            timeout=5,
        )
        call = rt.KnowledgeQuery(run_id=run_id, identity=_identity(), node_id="m", query="docs")
        for forged in (
            rt.KnowledgeQuery(query="other"),
            rt.KnowledgeQuery(node_id="s"),
            rt.KnowledgeQuery(dataset_ids=[dataset_id]),
            rt.KnowledgeQuery(file_ids=["id"]),
            rt.KnowledgeQuery(retrieval_config_json=b"{}"),
        ):
            invalid = rt.KnowledgeQuery()
            invalid.CopyFrom(call)
            invalid.MergeFrom(forged)
            with pytest.raises(grpc.RpcError) as rejected:
                knowledge.RetrieveKnowledge(invalid, metadata=_HEADERS, timeout=5)
            assert rejected.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        assert len(retriever.requests) == 1
        retriever.result.sources[0].metadata.dataset_id = str(uuid4())
        with pytest.raises(grpc.RpcError) as unexpected_source:
            knowledge.RetrieveKnowledge(call, metadata=_HEADERS, timeout=5)
        assert unexpected_source.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        retriever.result.sources[0].metadata.dataset_id = dataset_id
        with sqlite_session_factory.begin() as db:
            db.get_one(Dataset, dataset_id).tenant_id = str(uuid4())
        with pytest.raises(grpc.RpcError) as foreign:
            knowledge.RetrieveKnowledge(call, metadata=_HEADERS, timeout=5)
        assert foreign.value.code() == grpc.StatusCode.NOT_FOUND
        with sqlite_session_factory.begin() as db:
            db.get_one(Dataset, dataset_id).tenant_id = _TENANT
            db.delete(db.get_one(AppDatasetJoin, binding_id))
        with pytest.raises(grpc.RpcError) as revoked:
            knowledge.RetrieveKnowledge(call, metadata=_HEADERS, timeout=5)
        assert revoked.value.code() == grpc.StatusCode.NOT_FOUND
        request.run_id = str(uuid4())
        assert application.invoke(request).status == "FAILED"
        assert len(retriever.requests) == 2


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_builtin_time_tool(app: Flask, sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed(sqlite_session_factory, chat=True)
    with sqlite_session_factory.begin() as db:
        root = db.get_one(Workflow, _REV)
        graph = json.loads(root.graph)
        graph["nodes"][0]["data"]["variables"].append(
            {"type": "text-input", "variable": "zone", "label": "Zone", "required": True}
        )
        graph["nodes"][2]["data"] = {
            "type": "tool",
            "title": "Time",
            "provider_type": "builtin",
            "provider_id": "time",
            "provider_name": "time",
            "tool_name": "localtime_to_timestamp",
            "tool_label": "Timestamp",
            "tool_configurations": {},
            "tool_parameters": {
                "localtime": {"type": "variable", "value": ["s", "name"]},
                "timezone": {"type": "variable", "value": ["s", "zone"]},
            },
        }
        root.graph = json.dumps(graph)
    adapter = build_tool_stream(app, sqlite_session_factory)
    with (
        _runner(sqlite_session_factory, None) as (_, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        with pytest.raises(grpc.RpcError) as disabled:
            rpc.ExecutionStateServiceStub(host).StartRun(
                rt.StartRunRequest(run_id=str(uuid4()), identity=_identity()), metadata=_HEADERS, timeout=5
            )
        assert disabled.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    with _runner(sqlite_session_factory, adapter) as (channel, _):
        request = _local(sqlite_session_factory, str(uuid4()), "placeholder").request()
        request.inputs_json = b'{"name":"1970-01-01 00:01:00","zone":"UTC"}'
        result = GrpcApplication(channel, key=_KEY, timeout=15).invoke(request)
        assert result.status == "SUCCEEDED", result.error
        assert json.loads(result.outputs_json) == {"answer": "60"}


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_hosted_text_tools(sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed(sqlite_session_factory, chat=True)
    calls: list[str] = []

    def stream(run: Run, spec: TextTool, parameters: dict[str, JsonValue]) -> Iterator[str]:
        assert run.end_user_id == _USER
        calls.append(spec.provider_type)
        yield "hello "
        query = parameters["query"]
        assert isinstance(query, str)
        yield query

    for kind in ("builtin", "plugin"):
        with sqlite_session_factory.begin() as db:
            root = db.get_one(Workflow, _REV)
            graph = json.loads(root.graph)
            graph["nodes"][2]["data"] = {
                "type": "tool",
                "title": "Echo",
                "provider_type": kind,
                "provider_id": "demo",
                "provider_name": "demo",
                "tool_name": "echo",
                "tool_label": "Echo",
                "tool_configurations": {},
                "tool_parameters": {"query": {"type": "variable", "value": ["s", "name"]}},
            }
            root.graph = json.dumps(graph)
        with _runner(sqlite_session_factory, stream) as (channel, port):
            application = GrpcApplication(channel, key=_KEY, timeout=15)
            request = _local(sqlite_session_factory, str(uuid4()), "world").request()
            result = application.invoke(request)
            assert result.status == "SUCCEEDED", result.error
            assert json.loads(result.outputs_json) == {"answer": "hello world"}
            with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host:
                state = rpc.ExecutionStateServiceStub(host)
                compute = rpc.ToolAndComputeServiceStub(host)
                run_id = str(uuid4())
                state.StartRun(
                    rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=request.inputs_json),
                    metadata=_HEADERS,
                    timeout=5,
                )
                call = rt.InvokeToolRequest(
                    run_id=run_id,
                    identity=_identity(),
                    provider_type=kind,
                    provider="demo",
                    tool_name="echo",
                    node_id="m",
                    parameters_json=b'{"query":"world"}',
                )
                for field, value in (
                    ("provider", "other"),
                    ("tool_name", "other"),
                    ("node_id", "s"),
                    ("provider_type", "workflow"),
                ):
                    forged = rt.InvokeToolRequest()
                    forged.CopyFrom(call)
                    setattr(forged, field, value)
                    with pytest.raises(grpc.RpcError) as denied:
                        list(compute.InvokeTool(forged, metadata=_HEADERS, timeout=5))
                    assert denied.value.code() == grpc.StatusCode.FAILED_PRECONDITION
                state.FinishRun(
                    rt.FinishRunRequest(run_id=run_id, identity=_identity(), status="SUCCEEDED"),
                    metadata=_HEADERS,
                    timeout=5,
                )
                with pytest.raises(grpc.RpcError) as closed:
                    list(compute.InvokeTool(call, metadata=_HEADERS, timeout=5))
                assert closed.value.code() == grpc.StatusCode.NOT_FOUND
    assert calls == ["builtin", "plugin"]


def _seed_tool(
    sqlite_session_factory: sessionmaker[Session], *, document: bool, plugin: bool = False
) -> tuple[str, str, str]:
    """Pin an echo tool with overlapping parent and child node IDs, then change the provider version."""
    _seed(sqlite_session_factory, chat=True)
    child_app, child_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as db:
        root = db.get_one(Workflow, _REV)
        if document:
            graph = json.loads(root.graph)
            graph["nodes"][0]["data"]["variables"] = [
                {
                    "type": "file",
                    "variable": "name",
                    "label": "Document",
                    "required": True,
                    "allowed_file_types": ["document"],
                    "allowed_file_upload_methods": ["local_file"],
                    "allowed_file_extensions": [".txt"],
                }
            ]
            graph["nodes"][2]["data"] = {
                "type": "document-extractor",
                "title": "Read",
                "variable_selector": ["s", "name"],
            }
            root.graph = json.dumps(graph)
        if plugin:
            graph = json.loads(root.graph)
            graph["nodes"][2]["data"] = {
                "type": "tool",
                "title": "Echo",
                "provider_type": "plugin",
                "provider_id": "demo",
                "provider_name": "demo",
                "tool_name": "echo",
                "tool_label": "Echo",
                "tool_configurations": {},
                "tool_parameters": {"query": {"type": "variable", "value": ["s", "name"]}},
            }
            root.graph = json.dumps(graph)
        provider = WorkflowToolProvider(
            tenant_id=_TENANT,
            app_id=child_app,
            user_id=root.created_by,
            version="1",
            name="echo",
            label="Echo",
            icon="{}",
            description="Echo",
            parameter_configuration=json.dumps([{"name": "name", "form": "llm", "description": "Name"}]),
        )
        provider_id = provider.id
        db.add_all(
            [
                provider,
                App(
                    id=child_app,
                    tenant_id=_TENANT,
                    name="Echo",
                    mode=AppMode.WORKFLOW,
                    workflow_id=child_id,
                    enable_api=False,
                    enable_site=False,
                ),
                Workflow(
                    id=child_id,
                    tenant_id=_TENANT,
                    app_id=child_app,
                    type=WorkflowType.WORKFLOW,
                    version="1",
                    graph=root.graph,
                    _features="{}",
                    created_by=root.created_by,
                ),
            ]
        )
        db.flush()
        graph = json.loads(root.graph)
        # The parent Tool and child processing node intentionally share the same ID.
        graph["nodes"].pop()
        graph["nodes"].append(
            {
                "id": "m",
                "data": {
                    "type": "tool",
                    "title": "Echo",
                    "provider_type": "workflow",
                    "provider_id": provider_id,
                    "provider_name": "echo",
                    "tool_name": "echo",
                    "tool_label": "Echo",
                    "tool_configurations": {},
                    "tool_parameters": {"name": {"type": "variable", "value": ["s", "name"]}},
                },
            }
        )
        graph["nodes"][1]["data"]["outputs"][0]["value_selector"] = ["m", "answer"]
        if plugin:
            # Insert a second caller with the same node ID. Each frame renames its input.
            intermediate = str(uuid4())
            wrapper = WorkflowToolProvider(
                tenant_id=_TENANT,
                app_id=intermediate,
                user_id=root.created_by,
                version="1",
                name="wrapper",
                label="Wrapper",
                icon="{}",
                description="Wrapper",
                parameter_configuration=json.dumps([{"name": "forwarded", "form": "llm", "description": "Text"}]),
            )
            graph["nodes"][0]["data"]["variables"][0]["variable"] = "forwarded"
            graph["nodes"][2]["data"]["tool_parameters"]["name"]["value"] = ["s", "forwarded"]
            db.add_all(
                [
                    wrapper,
                    App(
                        id=intermediate,
                        tenant_id=_TENANT,
                        name="Wrapper",
                        mode=AppMode.WORKFLOW,
                        enable_api=False,
                        enable_site=False,
                    ),
                    Workflow(
                        id=str(uuid4()),
                        tenant_id=_TENANT,
                        app_id=intermediate,
                        type=WorkflowType.WORKFLOW,
                        version="1",
                        graph=json.dumps(graph),
                        _features="{}",
                        created_by=root.created_by,
                    ),
                ]
            )
            db.flush()
            graph["nodes"][0]["data"]["variables"][0]["variable"] = "original"
            graph["nodes"][2]["data"]["provider_id"] = wrapper.id
            graph["nodes"][2]["data"]["tool_parameters"] = {
                "forwarded": {"type": "variable", "value": ["s", "original"]}
            }
        root.graph = json.dumps(graph)
        pin_workflow_tools(db, root, policy=runtime_policy_from_config())
        provider.version = "2"
    return child_app, child_id, provider_id


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_pinned_plugin_binding(sqlite_session_factory: sessionmaker[Session]) -> None:
    child_app, _, provider_id = _seed_tool(sqlite_session_factory, document=False, plugin=True)
    calls: list[tuple[str, str]] = []

    def stream(run: Run, spec: TextTool, parameters: dict[str, JsonValue]) -> Iterator[str]:
        assert run.revision.app_id == _APP
        query = parameters["query"]
        assert isinstance(query, str)
        calls.append((spec.source_app_id, query))
        yield "nested " + query

    with (
        _runner(sqlite_session_factory, stream) as (channel, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        request = _local(sqlite_session_factory, str(uuid4()), "placeholder").request()
        request.inputs_json = b'{"original":"bound"}'
        result = application.invoke(request)
        assert result.status == "SUCCEEDED", result.error
        assert json.loads(result.outputs_json) == {"answer": "nested bound"}
        events = list(
            application.attach_event_stream(
                app.AttachStreamRequest(app_id=_APP, run_id=request.run_id, tenant_id=_TENANT)
            )
        )
        assert sum(e.WhichOneof("event") == "node_started" for e in events) == 3
        state = rpc.ExecutionStateServiceStub(host)
        compute = rpc.ToolAndComputeServiceStub(host)
        run_id = str(uuid4())
        state.StartRun(
            rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=request.inputs_json),
            metadata=_HEADERS,
            timeout=5,
        )
        call = rt.InvokeToolRequest(
            run_id=run_id,
            identity=_identity(),
            provider_type="plugin",
            provider="demo",
            tool_name="echo",
            node_id="m",
            parameters_json=b'{"query":"bound"}',
        )
        for path in ((), ("s",), ("m",), ("m", "m", "m"), (provider_id,)):
            call.workflow_tool_path[:] = path
            with pytest.raises(grpc.RpcError) as denied:
                list(compute.InvokeTool(call, metadata=_HEADERS, timeout=5))
            assert denied.value.code() in (grpc.StatusCode.NOT_FOUND, grpc.StatusCode.FAILED_PRECONDITION)
        call.workflow_tool_path[:] = ["m", "m"]
        with sqlite_session_factory.begin() as db:
            db.delete(db.get_one(WorkflowToolProvider, provider_id))
        call.parameters_json = b'{"query":"bound"}'
        with pytest.raises(grpc.RpcError) as revoked:
            list(compute.InvokeTool(call, metadata=_HEADERS, timeout=5))
        assert revoked.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    assert calls == [(child_app, "bound")]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_pinned_tool_reads_only_bound_text_upload(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_tool(sqlite_session_factory, document=True)
    text = "hello 世界"
    reads: list[str] = []

    def read(key: str) -> Iterator[bytes]:
        reads.append(key)
        yield text.encode()[:7]
        yield text.encode()[7:]

    monkeypatch.setattr(storage, "load_stream", read)
    with sqlite_session_factory.begin() as db:
        files = [
            make_upload_file(
                tenant_id=_TENANT, created_by=actor, created_by_role=CreatorUserRole.END_USER, size=len(text.encode())
            )
            for actor in (_USER, _USER, str(uuid4()))
        ]
        db.add_all(files)
        allowed, other, foreign = [f.id for f in files]
        oversized = make_upload_file(
            tenant_id=_TENANT, created_by=_USER, created_by_role=CreatorUserRole.END_USER, size=(1 << 20) + 1
        )
        oversized_id = oversized.id
        db.add(oversized)
    with _runner(sqlite_session_factory) as (channel, port):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        request = _local(sqlite_session_factory, str(uuid4()), "placeholder").request()

        def inputs(file_id: str) -> bytes:
            return json.dumps(
                {"name": {"type": "document", "transfer_method": "local_file", "upload_file_id": file_id}}
            ).encode()

        request.inputs_json = inputs(allowed)
        result = application.invoke(request)
        assert result.status == "SUCCEEDED", result.error
        assert json.loads(result.outputs_json) == {"answer": text}
        for rejected in (inputs(foreign), inputs(oversized_id), inputs(allowed).replace(b"local_file", b"remote_url")):
            request.run_id = str(uuid4())
            request.inputs_json = rejected
            assert application.invoke(request).status == "FAILED"
            with sqlite_session_factory() as db:
                assert db.get(WorkflowRun, request.run_id) is None
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host:
            state = rpc.ExecutionStateServiceStub(host)
            run_id = str(uuid4())
            start = state.StartRun(
                rt.StartRunRequest(run_id=run_id, identity=_identity(), inputs_json=inputs(allowed)),
                metadata=_HEADERS,
                timeout=5,
            )
            assert list(start.files.grants) == [rt.FileGrant(file_id=allowed, size_bytes=len(text.encode()))]
            compute = rpc.ToolAndComputeServiceStub(host)
            grants = compute.AuthorizeFiles(
                rt.AuthorizeFilesRequest(
                    run_id=run_id, identity=_identity(), workflow_tool_path=["m"], node_id="m", file_ids=[allowed]
                ),
                metadata=_HEADERS,
                timeout=5,
            )
            assert grants == start.files
            for path, node, file_id in [((), "m", allowed), (("m",), "s", allowed), (("m",), "m", other)]:
                call = rt.ReadFileRequest(
                    run_id=run_id, identity=_identity(), workflow_tool_path=path, node_id=node, file_id=file_id
                )
                with pytest.raises(grpc.RpcError) as denied:
                    list(compute.ReadFileStream(call, metadata=_HEADERS, timeout=5))
                assert denied.value.code() == grpc.StatusCode.NOT_FOUND
            state.FinishRun(
                rt.FinishRunRequest(run_id=run_id, identity=_identity(), status="SUCCEEDED"),
                metadata=_HEADERS,
                timeout=5,
            )
            call = rt.ReadFileRequest(
                run_id=run_id, identity=_identity(), workflow_tool_path=["m"], node_id="m", file_id=allowed
            )
            with pytest.raises(grpc.RpcError) as closed:
                list(compute.ReadFileStream(call, metadata=_HEADERS, timeout=5))
            assert closed.value.code() == grpc.StatusCode.NOT_FOUND
    assert reads == ["uploads/file-1"]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_pinned_tool_survives_republish_but_not_revocation(sqlite_session_factory: sessionmaker[Session]) -> None:
    child_app, child_id, provider_id = _seed_tool(sqlite_session_factory, document=False)
    with _runner(sqlite_session_factory) as (channel, port):
        application = GrpcApplication(channel, key=_KEY, timeout=15)
        with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host:
            revisions = rpc.RevisionServiceStub(host)
            raw = b"".join(
                c.data
                for c in revisions.FetchRevisionBundle(
                    rt.FetchRevisionBundleRequest(
                        tenant_id=_TENANT, app_id=_APP, revision_id=_REV, environment_id="default", generation=1
                    ),
                    metadata=_HEADERS,
                    timeout=5,
                )
            )
            assert b"completion_params" not in rt.RevisionBundle.FromString(raw).workflow_tools[provider_id].dsl
            state = rpc.ExecutionStateServiceStub(host)
            run_id = str(uuid4())
            state.StartRun(rt.StartRunRequest(run_id=run_id, identity=_identity()), metadata=_HEADERS, timeout=5)
            models = rpc.ModelServiceStub(host)
            call = rt.InvokeModelRequest(
                run_id=run_id,
                identity=_identity(),
                node_id="m",
                model=rt.ModelRef(provider="test", model="demo", model_type="llm"),
                input_json=b'[{"role":"user","content":"nested"}]',
            )
            invalid_paths: list[list[str]] = [[], ["s"], [provider_id], ["m", "m"]]
            for path in invalid_paths:
                call.workflow_tool_path[:] = path
                with pytest.raises(grpc.RpcError) as denied:
                    list(models.InvokeModelStream(call, metadata=_HEADERS, timeout=5))
                assert denied.value.code() == grpc.StatusCode.NOT_FOUND
            call.workflow_tool_path[:] = ["m"]
            _check_child_batch(state, run_id, child_id)
            assert [
                json.loads(c.delta_json)["text"] for c in models.InvokeModelStream(call, metadata=_HEADERS, timeout=5)
            ] == ["Hello ", "nested"]
            # Completion parameters never enter the bundle, but changing them
            # must still invalidate the pinned source for an already active run.
            with sqlite_session_factory.begin() as db:
                child = db.get_one(Workflow, child_id)
                original = child.graph
                changed = json.loads(original)
                changed["nodes"][2]["data"]["model"]["completion_params"]["temperature"] = 0.9
                child.graph = json.dumps(changed)
            with pytest.raises(grpc.RpcError) as mutated:
                list(models.InvokeModelStream(call, metadata=_HEADERS, timeout=5))
            assert mutated.value.code() == grpc.StatusCode.FAILED_PRECONDITION
            with sqlite_session_factory.begin() as db:
                db.get_one(Workflow, child_id).graph = original
            state.FinishRun(
                rt.FinishRunRequest(run_id=run_id, identity=_identity(), status="SUCCEEDED"),
                metadata=_HEADERS,
                timeout=5,
            )
            with pytest.raises(grpc.RpcError) as closed:
                list(models.InvokeModelStream(call, metadata=_HEADERS, timeout=5))
            assert closed.value.code() == grpc.StatusCode.NOT_FOUND
        for name in ("first", "cached"):
            request = _local(sqlite_session_factory, str(uuid4()), name).request()
            result = application.invoke(request)
            assert result.status == "SUCCEEDED", result.error
            assert json.loads(result.outputs_json) == {"answer": "Hello " + name}
            events = list(
                application.attach_event_stream(
                    app.AttachStreamRequest(app_id=_APP, run_id=request.run_id, tenant_id=_TENANT)
                )
            )
            assert not any(event.WhichOneof("event") == "text_chunk" for event in events)
            assert sum(event.WhichOneof("event") == "node_started" for event in events) == 3
            with sqlite_session_factory() as db:
                rows = db.scalars(
                    select(WorkflowNodeExecutionModel)
                    .where(WorkflowNodeExecutionModel.workflow_run_id == request.run_id)
                    .order_by(WorkflowNodeExecutionModel.index)
                ).all()
                assert [row.node_id for row in rows] == ["s", "m", "s", "m", "e", "e"]
                assert db.get_one(WorkflowRun, request.run_id).total_steps == 6
                for child_row in rows[2:5]:
                    assert child_row.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
                    assert (child_row.app_id, child_row.workflow_id) == (child_app, child_id)
                    assert child_row.triggered_from_workflow_id == _REV
                    assert child_row.triggered_from_node_execution_id == rows[1].node_execution_id
                    assert child_row.inputs is None
                    assert child_row.outputs is None
            with grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host:
                identity = _identity()
                identity.scope.generation = request.generation
                page = rpc.ExecutionStateServiceStub(host).LoadNodeExecutions(
                    rt.LoadNodeExecutionsRequest(run_id=request.run_id, identity=identity, page_token="2", page_size=3),
                    metadata=_HEADERS,
                    timeout=5,
                )
                assert [node.source_workflow_id for node in page.executions] == [child_id] * 3
                assert page.next_page_token == "5"
                assert len({node.workflow_tool_invocation_id for node in page.executions}) == 1
        with sqlite_session_factory.begin() as db:
            db.delete(db.get_one(WorkflowToolProvider, provider_id))
        request = _local(sqlite_session_factory, str(uuid4()), "revoked").request()
        assert application.invoke(request).status == "FAILED"
        with sqlite_session_factory() as db:
            assert db.get(WorkflowRun, request.run_id) is None


def _check_child_batch(state: rpc.ExecutionStateServiceStub, run_id: str, child_id: str) -> None:
    """Exercise atomic rejection, out-of-order delivery, retries and conflicting siblings on an active root."""
    parent = rt.NodeExecution(execution_id="outer", node_id="m", index=1, status="succeeded")
    nested = rt.NodeExecution(
        execution_id="inner",
        node_id="m",
        index=2,
        status="succeeded",
        parent_execution_id="outer",
        workflow_tool_invocation_id="call",
        source_workflow_id=str(uuid4()),
    )
    batch = rt.BatchSaveNodeExecutionsRequest(run_id=run_id, identity=_identity(), executions=[nested, parent])
    with pytest.raises(grpc.RpcError) as wrong_source:
        state.BatchSaveNodeExecutions(batch, metadata=_HEADERS, timeout=5)
    assert wrong_source.value.code() == grpc.StatusCode.NOT_FOUND
    page_request = rt.LoadNodeExecutionsRequest(run_id=run_id, identity=_identity())
    assert not state.LoadNodeExecutions(page_request, metadata=_HEADERS, timeout=5).executions
    batch.executions[0].source_workflow_id = child_id
    state.BatchSaveNodeExecutions(batch, metadata=_HEADERS, timeout=5)
    state.BatchSaveNodeExecutions(batch, metadata=_HEADERS, timeout=5)
    assert list(state.LoadNodeExecutions(page_request, metadata=_HEADERS, timeout=5).executions) == [
        parent,
        batch.executions[0],
    ]
    nested.source_workflow_id = child_id
    nested.execution_id = "sibling"
    nested.index = 3
    nested.workflow_tool_invocation_id = "different"
    with pytest.raises(grpc.RpcError) as wrong_invocation:
        state.SaveNodeExecution(
            rt.SaveNodeExecutionRequest(run_id=run_id, identity=_identity(), execution=nested),
            metadata=_HEADERS,
            timeout=5,
        )
    assert wrong_invocation.value.code() == grpc.StatusCode.ALREADY_EXISTS


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_standalone_sandbox_and_http_authorization(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Sandbox/HTTP callbacks stay disabled by default and reject tampered code, templates, methods, URLs, and auth."""
    _seed(sqlite_session_factory)
    code_body = 'def main(name: str) -> dict:\n    return {"greeting": f"hi {name}"}'
    code_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "name", "label": "Name", "required": True}],
                },
            },
            {
                "id": "c",
                "data": {
                    "type": "code",
                    "title": "Code",
                    "code_language": "python3",
                    "code": code_body,
                    "variables": [{"variable": "name", "value_selector": ["s", "name"]}],
                    "outputs": {"greeting": {"type": "string"}},
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "template-transform",
                    "title": "Template",
                    "template": "[{{ greeting }}]",
                    "variables": [{"variable": "greeting", "value_selector": ["c", "greeting"]}],
                },
            },
            {
                "id": "h",
                "data": {
                    "type": "http-request",
                    "title": "Fetch",
                    "method": "get",
                    "url": "https://example.test/echo?q={{#t.output#}}",
                    "authorization": {"type": "no-auth"},
                    "headers": "",
                    "params": "",
                    "body": {"type": "none"},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["h", "body"]}],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "c"},
            {"source": "c", "target": "t"},
            {"source": "t", "target": "h"},
            {"source": "h", "target": "e"},
        ],
    }
    with sqlite_session_factory.begin() as db:
        db.get_one(Workflow, _REV).graph = json.dumps(code_graph)

    def exec_code(_run: Run, _lang: CodeLanguageName, _code: str, inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return {"greeting": f"hi {inputs['name']}"}

    def render_tpl(_run: Run, _tpl: str, inputs: dict[str, JsonValue]) -> str:
        return f"[{inputs['greeting']}]"

    def proxy_http(_run: Run, req: HttpProxyRequestData) -> HttpProxyResponseData:
        return HttpProxyResponseData(
            status_code=200,
            headers=(("content-type", "text/plain"),),
            body=f"{req.method}:{req.url}".encode(),
        )

    # Disabled when host adapters are not wired
    with (
        _runner(
            sqlite_session_factory,
            execute_code=None,
            render_template=None,
            http_proxy=None,
        ) as (_, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        with pytest.raises(grpc.RpcError) as disabled:
            rpc.ExecutionStateServiceStub(host).StartRun(
                rt.StartRunRequest(run_id=str(uuid4()), identity=_identity(), inputs_json=b'{"name":"dify"}'),
                metadata=_HEADERS,
                timeout=5,
            )
        assert disabled.value.code() == grpc.StatusCode.FAILED_PRECONDITION

    # Enabled: end-to-end execution + direct tamper rejections
    with (
        _runner(
            sqlite_session_factory,
            execute_code=exec_code,
            render_template=render_tpl,
            http_proxy=proxy_http,
        ) as (channel, port),
        grpc.secure_channel(f"127.0.0.1:{port}", grpc.local_channel_credentials()) as host,
    ):
        info = rpc.RuntimeDiscoveryServiceStub(host).Describe(rt.DescribeRuntimeRequest(), metadata=_HEADERS, timeout=5)
        assert info.features["execute_sandbox_code"]
        assert info.features["render_sandbox_template"]
        assert info.features["http_proxy_request"]

        request = _local(sqlite_session_factory, str(uuid4()), "runner").request()
        result = GrpcApplication(channel, key=_KEY, timeout=15).invoke(request)
        assert result.status == "SUCCEEDED", result.error
        assert json.loads(result.outputs_json) == {"answer": "get:https://example.test/echo?q=[hi runner]"}

        # Start an active run to verify host-side tamper rejection on all 3 RPCs.
        state = rpc.ExecutionStateServiceStub(host)
        compute = rpc.ToolAndComputeServiceStub(host)
        active_id = str(uuid4())
        state.StartRun(
            rt.StartRunRequest(run_id=active_id, identity=_identity(), inputs_json=b'{"name":"x"}'),
            metadata=_HEADERS,
            timeout=5,
        )
        with pytest.raises(grpc.RpcError) as bad_code:
            compute.ExecuteSandboxCode(
                rt.ExecuteCodeRequest(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="c",
                    language="python3",
                    code="def main(name): return {'greeting': 'pwned'}",
                    inputs_json=b'{"name":"x"}',
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert bad_code.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        with pytest.raises(grpc.RpcError) as bad_input:
            compute.ExecuteSandboxCode(
                rt.ExecuteCodeRequest(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="c",
                    language="python3",
                    code=code_body,
                    inputs_json=b'{"undeclared":"x"}',
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert bad_input.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        with pytest.raises(grpc.RpcError) as bad_tpl:
            compute.RenderSandboxTemplate(
                rt.RenderTemplateRequest(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="t",
                    template="{{ pwned }}",
                    inputs_json=b'{"greeting":"x"}',
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert bad_tpl.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        with pytest.raises(grpc.RpcError) as bad_method:
            compute.HttpProxyRequest(
                rt.HttpProxyReq(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="h",
                    method="post",
                    url="https://example.test/echo",
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert bad_method.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        with pytest.raises(grpc.RpcError) as bad_scheme:
            compute.HttpProxyRequest(
                rt.HttpProxyReq(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="h",
                    method="get",
                    url="file:///etc/passwd",
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert bad_scheme.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        state.FinishRun(
            rt.FinishRunRequest(run_id=active_id, identity=_identity(), status="SUCCEEDED"),
            metadata=_HEADERS,
            timeout=5,
        )
        with pytest.raises(grpc.RpcError) as finished:
            compute.HttpProxyRequest(
                rt.HttpProxyReq(
                    run_id=active_id,
                    identity=_identity(),
                    node_id="h",
                    method="get",
                    url="https://example.test/echo",
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        assert finished.value.code() == grpc.StatusCode.NOT_FOUND

        # Authenticated HTTP nodes are admitted with host-side auth injection and stripped from runner bundles.
        auth_graph = json.loads(json.dumps(code_graph))
        auth_graph["nodes"][3]["data"]["authorization"] = {
            "type": "api-key",
            "config": {"type": "bearer", "api_key": "super-secret-value"},
        }
        with sqlite_session_factory.begin() as db:
            db.get_one(Workflow, _REV).graph = json.dumps(auth_graph)
        bundle_bytes = b"".join(
            chunk.data
            for chunk in rpc.RevisionServiceStub(host).FetchRevisionBundle(
                rt.FetchRevisionBundleRequest(
                    tenant_id=_TENANT, app_id=_APP, revision_id=_REV, environment_id="default", generation=1
                ),
                metadata=_HEADERS,
                timeout=5,
            )
        )
        assert b"super-secret-value" not in bundle_bytes
        auth_run_id = str(uuid4())
        state.StartRun(
            rt.StartRunRequest(run_id=auth_run_id, identity=_identity(), inputs_json=b'{"name":"x"}'),
            metadata=_HEADERS,
            timeout=5,
        )
        # Non-env upstream variable inside HTTP authorization.config.api_key must still be rejected.
        bad_auth_graph = json.loads(json.dumps(code_graph))
        bad_auth_graph["nodes"][3]["data"]["authorization"] = {
            "type": "api-key",
            "config": {"type": "bearer", "api_key": "{{#s.name#}}"},
        }
        with sqlite_session_factory.begin() as db:
            db.get_one(Workflow, _REV).graph = json.dumps(bad_auth_graph)
        with pytest.raises(grpc.RpcError) as auth_denied:
            state.StartRun(
                rt.StartRunRequest(run_id=str(uuid4()), identity=_identity(), inputs_json=b'{"name":"x"}'),
                metadata=_HEADERS,
                timeout=5,
            )
        assert auth_denied.value.code() == grpc.StatusCode.FAILED_PRECONDITION


def test_m1b_http_proxy_streaming_error_mapping_and_route_hardening(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    import app_runtime_server as server_mod
    from core.helper.code_executor.code_executor import CodeExecutionError
    from core.helper.ssrf_proxy import MaxRetriesExceededError
    from core.tools.errors import ToolSSRFError
    from graphon.template_rendering import TemplateRenderError
    from repositories.app_runtime.scope import upsert_route
    from services.app_runtime import (
        HttpProxyRequestData,
        Revision,
        Run,
        RunConflictError,
        RunnerOwner,
        RuntimeExecutionError,
        http_node_spec,
    )

    # 1. ssl_verify=None defaults safely to True instead of raising UnsupportedWorkflowError.
    graph_null_ssl = json.dumps(
        {"nodes": [{"id": "h", "data": {"type": "http-request", "method": "get", "ssl_verify": None}}]}
    )
    assert http_node_spec(graph_null_ssl, "h").ssl_verify is True

    # 2. build_http_proxy streams with 2 MiB incremental cap, preserves multi-valued headers, and floors retries.
    dummy_run = Run(Revision(_TENANT, _APP, _REV, 0), str(uuid4()), _USER)
    captured_kwargs: dict[str, object] = {}

    class _FakeStreamResponse:
        def __init__(self, chunks: list[bytes]) -> None:
            self.status_code = 200
            self.headers = httpx.Headers([("set-cookie", "a=1"), ("set-cookie", "b=2"), ("x-test", "ok")])
            self._chunks = chunks
            self.closed = False

        def iter_bytes(self) -> Iterator[bytes]:
            yield from self._chunks

        def close(self) -> None:
            self.closed = True

    ok_resp = _FakeStreamResponse([b"hello ", b"world"])

    def fake_make_request(**kwargs: object) -> _FakeStreamResponse:
        captured_kwargs.clear()
        captured_kwargs.update(kwargs)
        return ok_resp

    monkeypatch.setattr(server_mod, "make_request", fake_make_request)
    proxy = server_mod.build_http_proxy()
    resp = proxy(
        dummy_run,
        HttpProxyRequestData(
            method="get",
            url="https://example.test/ok",
            headers=(("Accept", "text/plain"), ("Accept", "application/json"), ("Cookie", "a=1"), ("Cookie", "b=2")),
            body=b"",
            timeout=(5.0, 10.0, 5.0),
            ssl_verify=True,
            max_retries=-5,
        ),
    )
    assert ok_resp.closed
    assert captured_kwargs["stream_response"] is True
    assert captured_kwargs["max_retries"] == 0
    assert captured_kwargs["headers"] == {
        "Accept": "text/plain, application/json",
        "Cookie": "a=1; b=2",
        "Accept-Encoding": "identity",
    }
    assert resp.body == b"hello world"
    assert [v for k, v in resp.headers if k == "set-cookie"] == ["a=1", "b=2"]

    big_resp = _FakeStreamResponse([b"x" * (1 << 20), b"y" * ((1 << 20) + 1)])
    monkeypatch.setattr(server_mod, "make_request", lambda **_kwargs: big_resp)
    with pytest.raises(RuntimeExecutionError, match="too large"):
        proxy(
            dummy_run,
            HttpProxyRequestData(
                method="get",
                url="https://example.test/big",
                headers=(),
                body=b"",
                timeout=(5.0, 10.0, 5.0),
                ssl_verify=True,
                max_retries=0,
            ),
        )
    assert big_resp.closed

    for err, expected in [
        (ToolSSRFError("private IP 10.0.0.1"), "SSRF policy"),
        (MaxRetriesExceededError("retry secret URL", status_code=502), "maximum retries"),
    ]:
        monkeypatch.setattr(server_mod, "make_request", lambda _e=err, **_kwargs: (_ for _ in ()).throw(_e))
        with pytest.raises(RuntimeExecutionError, match=expected):
            proxy(
                dummy_run,
                HttpProxyRequestData(
                    method="get",
                    url="https://example.test/err",
                    headers=(),
                    body=b"",
                    timeout=(5.0, 10.0, 5.0),
                    ssl_verify=True,
                    max_retries=1,
                ),
            )

    # 3. CodeExecutionError and TemplateRenderError map to sanitized RuntimeExecutionError.
    monkeypatch.setattr(
        server_mod.CodeExecutor,
        "execute_workflow_code_template",
        staticmethod(lambda **_kwargs: (_ for _ in ()).throw(CodeExecutionError("internal traceback"))),
    )
    with pytest.raises(RuntimeExecutionError, match="Code execution failed"):
        server_mod.build_code_executor()(dummy_run, CodeLanguageName.PYTHON3, "def main(): return {}", {})

    monkeypatch.setattr(
        server_mod.CodeExecutorJinja2TemplateRenderer,
        "render_template",
        lambda _self, _tpl, _vars: (_ for _ in ()).throw(TemplateRenderError("internal sandbox error")),
    )
    with pytest.raises(RuntimeExecutionError, match="Template rendering failed"):
        server_mod.build_template_renderer()(dummy_run, "{{ x }}", {})

    # 4. _upsert_route rejects cross-tenant/app overwrite of an existing workflow_run_id route.
    _seed(sqlite_session_factory)
    run_id = str(uuid4())
    run_a = Run(Revision(_TENANT, _APP, _REV, 0), run_id, _USER)
    run_b = Run(Revision(str(uuid4()), _APP, _REV, 0), run_id, _USER)
    with sqlite_session_factory.begin() as db:
        upsert_route(db, run_a, RunnerOwner("r1", "127.0.0.1:50051", 1))
    with pytest.raises(RunConflictError, match="scope mismatch"):
        with sqlite_session_factory.begin() as db:
            upsert_route(db, run_b, RunnerOwner("r2", "127.0.0.1:50052", 2))
