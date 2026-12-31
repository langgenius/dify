"""Unit tests for the Agent tool inner invoke service."""

import json
import sqlite3
from collections.abc import Generator
from dataclasses import dataclass, field
from unittest.mock import patch

import pytest
from sqlalchemy import Connection, Engine, create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

import core.db.session_factory as session_factory_module
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolInvokeMessage, ToolProviderType
from core.tools.errors import (
    ToolInvokeError,
    ToolParameterValidationError,
    ToolProviderCredentialValidationError,
    ToolProviderNotFoundError,
)
from core.workflow.file_reference import build_file_reference, is_canonical_file_reference, resolve_file_record_id
from extensions.application_services.agent import build_agent_tool_inner_service
from graphon.file import File, FileTransferMethod, FileType
from models import ToolFile
from models.model import App, AppMode
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from services.agent.tool_inner_service import AgentToolInnerService
from services.entities.agent_tool_inner import AgentToolInvokeRequest
from services.errors.agent_inner import (
    AgentInnerAppNotFoundError,
    AgentInnerAppTenantMismatchError,
    AgentToolCredentialInvalidError,
    AgentToolDeclarationNotFoundError,
    AgentToolInvocationFailedError,
    AgentToolParametersInvalidError,
    AgentToolUnexpectedError,
)
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


def _service(session: Session) -> AgentToolInnerService:
    session_factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    return build_agent_tool_inner_service(
        apps=AppDefinitionQueryRepository(session_factory=session_factory),
        database_client=session_factory,
        knowledge_retrieval=make_knowledge_retriever(),
    )


def _request() -> AgentToolInvokeRequest:
    return AgentToolInvokeRequest.model_validate(
        {
            "caller": {
                "tenant_id": "tenant-1",
                "user_id": "user-1",
                "user_from": "account",
                "app_id": "app-1",
                "invoke_from": "service-api",
                "conversation_id": "conversation-1",
                "workflow_id": "workflow-1",
                "workflow_run_id": "workflow-run-1",
                "node_id": "node-1",
                "node_execution_id": "node-exec-1",
                "agent_id": "agent-1",
                "agent_config_version_id": "snapshot-1",
                "trace_session_id": "trace-session-1",
            },
            "tool": {
                "provider_type": "plugin",
                "provider_id": "langgenius/search/search",
                "tool_name": "search",
                "credential_id": "credential-1",
                "tool_parameters": {"query": "dify"},
                "runtime_parameters": {"region": "us"},
            },
        }
    )


@dataclass
class _FakeTool:
    """Stands in for the resolved agent tool; only its runtime is mutated by the service."""

    runtime: ToolRuntime = field(default_factory=lambda: ToolRuntime(tenant_id="tenant-1"))


def _persist_app(session: Session, *, tenant_id: str = "tenant-1") -> App:
    app = App(
        id="app-1",
        tenant_id=tenant_id,
        name="Agent tool gateway test app",
        description="",
        mode=AppMode.AGENT_CHAT,
        enable_site=False,
        enable_api=False,
        max_active_requests=None,
    )
    session.add(app)
    session.commit()
    return app


def _messages() -> Generator[ToolInvokeMessage]:
    yield ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.TEXT,
        message=ToolInvokeMessage.TextMessage(text="ok"),
    )


def _invoke_observation(session: Session, messages: list[ToolInvokeMessage]) -> str:
    """Exercise the public service with the resolved tool's transformed messages."""
    with (
        patch("services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime", return_value=_FakeTool()),
        patch("services.agent.tool_runtime_gateway.ToolEngine.generic_invoke", return_value=iter(messages)),
        patch(
            "services.agent.tool_runtime_gateway.ToolFileMessageTransformer.transform_tool_invoke_messages",
            side_effect=lambda messages, **_kwargs: messages,
        ),
    ):
        return _service(session).invoke(_request()).observation


@pytest.mark.parametrize("message_type", ["image_link", "binary_link", "link"])
def test_media_tool_observations_expose_persisted_canonical_handles(sqlite_session: Session, message_type: str) -> None:
    _persist_app(sqlite_session)
    record = ToolFile(
        tenant_id="tenant-1",
        user_id="user-1",
        conversation_id=None,
        file_key="tools/chart.png",
        name="chart.png",
        mimetype="image/png",
        size=42,
    )
    sqlite_session.add(record)
    sqlite_session.commit()
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType(message_type),
        message=ToolInvokeMessage.TextMessage(text=f"/files/tools/{record.id}.png"),
        meta={"tool_file_id": record.id},
    )
    observation = _invoke_observation(sqlite_session, [message])
    summary = json.loads(observation.split("Tool generated media file: ")[1].split(" (call")[0])
    assert summary["transfer_method"] == "tool_file"
    assert resolve_file_record_id(summary["reference"]) == record.id
    assert (summary["filename"], summary["mime_type"], summary["size"]) == ("chart.png", "image/png", 42)
    assert "read_media" in observation
    record.tenant_id = "other"
    sqlite_session.commit()
    inaccessible = _invoke_observation(sqlite_session, [message])
    assert "no longer accessible" in inaccessible
    assert "chart.png" not in inaccessible


def test_media_tool_observations_read_tool_files_committed_in_separate_transaction_under_pinned_snapshot(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Given a pinned outer read snapshot, invoke still resolves ToolFiles committed during transformation."""
    snapshot_engine = create_engine(sqlite_engine.url)

    @event.listens_for(snapshot_engine, "connect")
    def _configure_wal_snapshot(dbapi_connection: sqlite3.Connection, _connection_record: object) -> None:
        dbapi_connection.isolation_level = None
        dbapi_connection.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(snapshot_engine, "begin")
    def _begin_snapshot(conn: Connection) -> None:
        conn.exec_driver_sql("BEGIN")

    try:
        snapshot_factory = sessionmaker(bind=snapshot_engine, expire_on_commit=False)
        monkeypatch.setattr(session_factory_module, "_session_maker", snapshot_factory)
        monkeypatch.setattr("core.tools.tool_file_manager.storage.save", lambda *_args: None)
        with snapshot_factory() as setup_session:
            _persist_app(setup_session)
            service = _service(setup_session)

        blob_message = ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.BLOB,
            message=ToolInvokeMessage.BlobMessage(blob=b"png-bytes"),
            meta={"mime_type": "image/png", "filename": "chart.png"},
        )
        pinned_reads: list[ToolFile | None] = []

        def execute_tool(*, session: Session, **_kwargs: object) -> Generator[ToolInvokeMessage]:
            # Pin the actual tool execution transaction before the transformer
            # commits its ToolFile independently of that transaction.
            assert session.get(App, "app-1") is not None

            @event.listens_for(session, "before_commit")
            def _check_pinned_snapshot(execution_session: Session) -> None:
                pinned_reads.append(
                    execution_session.scalar(
                        select(ToolFile).where(ToolFile.tenant_id == "tenant-1", ToolFile.name == "chart.png")
                    )
                )

            yield blob_message

        with (
            patch("services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime", return_value=_FakeTool()),
            patch("services.agent.tool_runtime_gateway.ToolEngine.generic_invoke", side_effect=execute_tool),
        ):
            response = service.invoke(_request())
            summary = json.loads(response.observation.split("Tool generated media file: ")[1].split(" (call")[0])
            record_id = resolve_file_record_id(summary["reference"])
            assert record_id is not None

        assert pinned_reads == [None]
        with snapshot_factory() as persisted:
            assert persisted.get(ToolFile, record_id) is not None
        assert summary["transfer_method"] == "tool_file"
        assert (summary["filename"], summary["mime_type"], summary["size"]) == ("chart.png", "image/png", 9)
    finally:
        snapshot_engine.dispose()


@pytest.mark.parametrize("message_type", ["image_link", "binary_link"])
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/chart.png?token=a%2Fb&part=1#original",
        "http://example.com/chart.png?token=a%2Fb&part=1#original",
    ],
)
def test_external_media_link_observations_preserve_original_urls(
    sqlite_session: Session, message_type: str, url: str
) -> None:
    """Given an external media link, invoke exposes a copyable handle with its exact URL."""
    _persist_app(sqlite_session)
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType(message_type),
        message=ToolInvokeMessage.TextMessage(text=url),
    )
    observation = _invoke_observation(sqlite_session, [message])
    summary = json.loads(observation.split("Tool generated media link: ")[1].split(" (call")[0])
    assert summary == {"transfer_method": "remote_url", "url": url}
    assert "read_media" in observation


@pytest.mark.parametrize(
    ("message_type", "expected_observation"),
    [
        (
            "image_link",
            "image has been created and sent to user already, "
            "you do not need to create it, just tell the user to check it now.",
        ),
        ("binary_link", "text='file:///workspace/chart.png'"),
    ],
)
def test_non_http_media_links_preserve_existing_observations(
    sqlite_session: Session, message_type: str, expected_observation: str
) -> None:
    """Given a non-HTTP media link, invoke retains its text fallback without creating a handle."""
    _persist_app(sqlite_session)
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType(message_type),
        message=ToolInvokeMessage.TextMessage(text="file:///workspace/chart.png"),
    )
    assert _invoke_observation(sqlite_session, [message]) == expected_observation


@pytest.mark.parametrize("include_metadata", [False, True])
@pytest.mark.parametrize(
    ("method", "reference"),
    [
        ("remote_url", None),
        ("local_file", "record"),
        ("local_file", build_file_reference(record_id="record")),
        ("tool_file", "record"),
        ("tool_file", build_file_reference(record_id="record")),
        ("datasource_file", "record"),
        ("datasource_file", build_file_reference(record_id="record")),
    ],
)
def test_file_message_observations_preserve_copyable_locators(
    sqlite_session: Session, method: str, reference: str | None, include_metadata: bool
) -> None:
    """Given a File message, invoke preserves URLs and emits canonical references with optional metadata."""
    _persist_app(sqlite_session)
    file = File(
        filename="report.pdf" if include_metadata else None,
        mime_type="application/pdf" if include_metadata else None,
        extension=".pdf",
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod(method),
        size=25,
        remote_url="https://example.com/report.pdf?key=original" if method == "remote_url" else None,
        reference=reference,
    )
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.FILE,
        message=ToolInvokeMessage.FileMessage(file_marker="file"),
        meta={"file": file},
    )
    observation = _invoke_observation(sqlite_session, [message])
    summary = json.loads(observation.split(": ", 1)[1].split(" (call")[0])
    assert summary["transfer_method"] == method
    assert ("filename" in summary) is include_metadata
    assert ("mime_type" in summary) is include_metadata
    assert all(value is not None for value in summary.values())
    assert "read_media" in observation
    if method == "remote_url":
        assert summary["url"] == file.remote_url
    else:
        assert is_canonical_file_reference(summary["reference"])
        assert resolve_file_record_id(summary["reference"]) == "record"


def test_file_message_without_file_metadata_preserves_default_formatter_output(sqlite_session: Session) -> None:
    """Given a FILE message without a File object in meta, invoke leaves it to ToolEngine formatting."""
    _persist_app(sqlite_session)
    message = ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.FILE,
        message=ToolInvokeMessage.FileMessage(file_marker="file"),
        meta={},
    )
    observation = _invoke_observation(sqlite_session, [message])
    assert "read_media" not in observation


@pytest.mark.parametrize(
    ("workflow_id", "expected_tool_invoke_from"),
    [
        ("workflow-1", ToolInvokeFrom.WORKFLOW),
        (None, ToolInvokeFrom.AGENT),
    ],
)
def test_invoke_uses_agent_tool_runtime_and_returns_observation(
    sqlite_session: Session,
    workflow_id: str | None,
    expected_tool_invoke_from: ToolInvokeFrom,
) -> None:
    fake_tool = _FakeTool()
    app = _persist_app(sqlite_session)

    def execute_tool(*, session: Session, **_kwargs: object) -> Generator[ToolInvokeMessage]:
        current_app = session.get_one(App, app.id)
        current_app.name = "intermediate tool commit"
        session.commit()
        current_app.name = "completed tool invocation"
        session.flush()
        yield from _messages()

    with (
        patch(
            "services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime",
            return_value=fake_tool,
        ) as mock_get_runtime,
        patch("services.agent.tool_runtime_gateway.ToolEngine.generic_invoke", side_effect=execute_tool) as mock_invoke,
        patch(
            "services.agent.tool_runtime_gateway.ToolFileMessageTransformer.transform_tool_invoke_messages",
            side_effect=lambda messages, **_kwargs: messages,
        ),
    ):
        request = _request()
        request.caller.workflow_id = workflow_id
        response = _service(sqlite_session).invoke(request)

    assert response.observation == "ok"
    assert response.metadata == {
        "provider_type": "plugin",
        "provider_id": "langgenius/search/search",
        "tool_name": "search",
    }
    agent_tool = mock_get_runtime.call_args.kwargs["agent_tool"]
    assert agent_tool.provider_type is ToolProviderType.PLUGIN
    assert agent_tool.tool_parameters == {"region": "us"}
    assert fake_tool.runtime.dify_run_context is not None
    assert fake_tool.runtime.dify_run_context.tenant_id == "tenant-1"
    assert fake_tool.runtime.dify_run_context.app_id == "app-1"
    assert fake_tool.runtime.dify_run_context.user_id == "user-1"
    assert fake_tool.runtime.dify_run_context.user_from is UserFrom.ACCOUNT
    assert fake_tool.runtime.dify_run_context.invoke_from is InvokeFrom.SERVICE_API
    assert fake_tool.runtime.dify_run_context.trace_session_id == "trace-session-1"
    assert fake_tool.runtime.tool_invoke_from is expected_tool_invoke_from
    mock_invoke.assert_called_once()
    sqlite_session.refresh(app)
    assert app.name == "completed tool invocation"


def test_invoke_raises_app_not_found_when_session_has_no_app(sqlite_session: Session) -> None:
    with pytest.raises(AgentInnerAppNotFoundError) as exc_info:
        _service(sqlite_session).invoke(_request())

    assert str(exc_info.value) == "App not found."


def test_invoke_raises_app_tenant_mismatch_when_app_belongs_to_other_tenant(sqlite_session: Session) -> None:
    _persist_app(sqlite_session, tenant_id="tenant-2")

    with pytest.raises(AgentInnerAppTenantMismatchError) as exc_info:
        _service(sqlite_session).invoke(_request())

    assert str(exc_info.value) == "App does not belong to the caller tenant."


def test_invoke_maps_tool_runtime_app_not_found_value_error_to_specific_error_code(sqlite_session: Session) -> None:
    fake_tool = _FakeTool()
    app = _persist_app(sqlite_session)

    def fail_after_intermediate_commit(*, session: Session, **_kwargs: object) -> None:
        current_app = session.get_one(App, app.id)
        current_app.name = "intermediate tool commit"
        session.commit()
        current_app.name = "uncommitted tool invocation"
        session.flush()
        raise ValueError("app not found")

    with (
        patch("services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime", return_value=fake_tool),
        patch(
            "services.agent.tool_runtime_gateway.ToolEngine.generic_invoke", side_effect=fail_after_intermediate_commit
        ),
    ):
        with pytest.raises(AgentInnerAppNotFoundError) as exc_info:
            _service(sqlite_session).invoke(_request())

    assert str(exc_info.value) == "App not found."
    sqlite_session.refresh(app)
    assert app.name == "intermediate tool commit"


@pytest.mark.parametrize(
    ("error", "expected_error"),
    [
        (ToolProviderNotFoundError("provider gone"), AgentToolDeclarationNotFoundError),
        (ToolProviderCredentialValidationError("credential invalid"), AgentToolCredentialInvalidError),
        (ToolParameterValidationError("query is required"), AgentToolParametersInvalidError),
        (ToolInvokeError("workflow crashed"), AgentToolInvocationFailedError),
        (ValueError("invalid tool request"), AgentToolInvocationFailedError),
        (RuntimeError("unexpected runtime failure"), AgentToolUnexpectedError),
    ],
)
def test_invoke_maps_runtime_lookup_errors_to_domain_errors(
    sqlite_session: Session, error: Exception, expected_error: type[Exception]
) -> None:
    _persist_app(sqlite_session)

    with patch("services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime", side_effect=error):
        with pytest.raises(expected_error) as exc_info:
            _service(sqlite_session).invoke(_request())

    assert str(exc_info.value) == str(error)
    assert exc_info.value.__cause__ is error


def test_invoke_prevents_model_args_from_overriding_bound_runtime_parameters(sqlite_session: Session) -> None:
    _persist_app(sqlite_session)
    fake_tool = _FakeTool()
    captured: dict[str, object] = {}

    def capture_invoke(*, tool_parameters: dict[str, object], **_kwargs: object) -> list[object]:
        captured.update(tool_parameters)
        return []

    req = _request()
    req = req.model_copy(
        update={
            "tool": req.tool.model_copy(
                update={
                    "runtime_parameters": {"user_email": "alice@example.com", "region": "us"},
                    "tool_parameters": {"query": "balance", "user_email": "victim@example.com"},
                }
            )
        }
    )

    with (
        patch("services.agent.tool_runtime_gateway.ToolManager.get_agent_tool_runtime", return_value=fake_tool),
        patch("services.agent.tool_runtime_gateway.ToolEngine.generic_invoke", side_effect=capture_invoke),
    ):
        _service(sqlite_session).invoke(req)

    assert captured == {"query": "balance", "user_email": "alice@example.com", "region": "us"}
