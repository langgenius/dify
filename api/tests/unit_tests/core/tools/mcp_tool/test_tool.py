from __future__ import annotations

import base64
import hashlib
import shutil
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import Any, Self
from unittest.mock import patch
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.app.entities.app_invoke_entities import InvokeFrom
from core.entities.mcp_provider import IdentityMode, MCPProviderEntity
from core.helper import encrypter
from core.mcp.mcp_client import MCPToolArguments
from core.mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolResult,
    ContentBlock,
    EmbeddedResource,
    ImageContent,
    TextContent,
    TextResourceContents,
)
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolEntity, ToolIdentity, ToolInvokeMessage, ToolProviderType
from core.tools.errors import ToolInvokeError
from core.tools.mcp_tool.tool import MCPTool, _PreparedRemoteMCPToolInvocation
from enums import DeploymentEdition
from extensions.ext_key_provider import key_provider_manager
from extensions.ext_storage import storage
from graphon.model_runtime.entities.llm_entities import LLMUsage
from models.account import Tenant
from models.tools import MCPToolProvider
from services.tools.tools_transform_service import ToolTransformService
from tests.helpers.unit.config_override import config_overrides_context

"""MCP tool tests using real SQLite sessions for the ORM invocation contract."""


def _build_mcp_tool(*, with_output_schema: bool = True) -> MCPTool:
    entity = ToolEntity(
        identity=ToolIdentity(
            author="author",
            name="remote-tool",
            label=I18nObject(en_US="remote-tool"),
            provider="provider-id",
        ),
        parameters=[],
        output_schema={"type": "object"} if with_output_schema else {},
    )
    return MCPTool(
        entity=entity,
        runtime=ToolRuntime(tenant_id="tenant-1", invoke_from=InvokeFrom.DEBUGGER),
        tenant_id="tenant-1",
        icon="icon.svg",
        server_url="https://mcp.example.com",
        server_identifier="mcp_server",
        headers={"x-auth": "token"},
    )


# Home Assistant's GetLiveContext declares `domain` as `vol.Any(cv.string, [cv.string])`.
_STRING = {"type": "string"}
_STRING_LIST = {"type": "array", "items": {"type": "string"}}


def _text_message(message: ToolInvokeMessage) -> ToolInvokeMessage.TextMessage:
    """Return the text payload, asserting the message really is a text message."""
    assert isinstance(message.message, ToolInvokeMessage.TextMessage)
    return message.message


def _variable_message(message: ToolInvokeMessage) -> ToolInvokeMessage.VariableMessage:
    """Return the variable payload, asserting the message really is a variable message."""
    assert isinstance(message.message, ToolInvokeMessage.VariableMessage)
    return message.message


# ----- M2/M3 user-identity forwarding ---------------------------------------


def _build_forwarding_tool(*, mode: IdentityMode = IdentityMode.IDP_TOKEN) -> MCPTool:
    """Helper that builds an MCPTool with the identity_mode set."""
    entity = ToolEntity(
        identity=ToolIdentity(
            author="author",
            name="remote-tool",
            label=I18nObject(en_US="remote-tool"),
            provider="provider-id",
        ),
        parameters=[],
        output_schema={},
    )
    return MCPTool(
        entity=entity,
        runtime=ToolRuntime(tenant_id="tenant-1", invoke_from=InvokeFrom.DEBUGGER),
        tenant_id="tenant-1",
        icon="icon.svg",
        server_url="https://mcp.example.com/mcp/",
        server_identifier="mcp_server",
        identity_mode=mode,
    )


class _FakeMCPClient:
    def __init__(self, server_url: str, factory: _FakeMCPClientFactory) -> None:
        self.server_url = server_url
        self.factory = factory

    def __enter__(self) -> Self:
        self.factory.record_checked_out("client_enter")
        return self

    def __exit__(
        self,
        exc_type: type | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    def invoke_tool(self, tool_name: str, tool_args: MCPToolArguments) -> CallToolResult:
        self.factory.record_checked_out("invoke_tool")
        self.factory.invoked_tool_names.append(tool_name)
        self.factory.invoked_tool_args.append(tool_args)
        return CallToolResult(content=[TextContent(type="text", text="ok")])


class _FakeMCPClientFactory:
    def __init__(self, checked_out: Callable[[], int] | None = None) -> None:
        self._checked_out = checked_out
        self.server_urls: list[str] = []
        self.invoked_tool_names: list[str] = []
        self.invoked_tool_args: list[MCPToolArguments] = []
        self.checked_out_at_io: list[tuple[str, int]] = []
        self.configurations: list[
            tuple[dict[str, str], float | None, float | None, MCPProviderEntity, bool, sessionmaker[Session]]
        ] = []
        self.auth_sessions: list[Session | None] = []

    def record_checked_out(self, phase: str) -> None:
        if self._checked_out is not None:
            self.checked_out_at_io.append((phase, self._checked_out()))

    def __call__(
        self,
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
        provider_entity: MCPProviderEntity,
        forward_identity_active: bool,
        session_factory: sessionmaker[Session],
        auth_session: Session | None,
    ) -> _FakeMCPClient:
        self.record_checked_out("client_factory")
        self.server_urls.append(server_url)
        self.auth_sessions.append(auth_session)
        self.configurations.append(
            (headers, timeout, sse_read_timeout, provider_entity, forward_identity_active, session_factory)
        )
        return _FakeMCPClient(server_url, self)


class TestMcpToolCases:
    @staticmethod
    def test_mcp_tool_provider_type_and_fork_runtime() -> None:
        tool = _build_mcp_tool()
        assert tool.tool_provider_type() == ToolProviderType.MCP

        forked = tool.fork_tool_runtime(ToolRuntime(tenant_id="tenant-2"))
        assert isinstance(forked, MCPTool)
        assert forked.runtime.tenant_id == "tenant-2"
        assert forked.server_identifier == "mcp_server"

    @staticmethod
    def test_mcp_tool_text_and_json_processing_helpers() -> None:
        tool = _build_mcp_tool()

        json_messages = list(tool._process_text_content(TextContent(type="text", text='{"a": 1}')))
        assert json_messages[0].type == ToolInvokeMessage.MessageType.JSON

        plain_messages = list(tool._process_text_content(TextContent(type="text", text="not-json")))
        assert plain_messages[0].type == ToolInvokeMessage.MessageType.TEXT
        assert _text_message(plain_messages[0]).text == "not-json"

        list_messages = list(tool._process_json_content([{"k": 1}, {"k": 2}]))
        assert [m.type for m in list_messages] == [
            ToolInvokeMessage.MessageType.JSON,
            ToolInvokeMessage.MessageType.JSON,
        ]

        mixed_list_messages = list(tool._process_json_list([{"k": 1}, 2]))
        assert len(mixed_list_messages) == 1
        assert mixed_list_messages[0].type == ToolInvokeMessage.MessageType.TEXT

        primitive_messages = list(tool._process_json_content(123))
        assert _text_message(primitive_messages[0]).text == "123"

    @staticmethod
    def test_mcp_tool_usage_extraction_helpers() -> None:
        usage = MCPTool._extract_usage_dict({"usage": {"total_tokens": 9}})
        assert usage == {"total_tokens": 9}

        usage = MCPTool._extract_usage_dict({"metadata": {"usage": {"prompt_tokens": 3, "completion_tokens": 2}}})
        assert usage == {"prompt_tokens": 3, "completion_tokens": 2}

        usage = MCPTool._extract_usage_dict({"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3})
        assert usage == {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}

        usage = MCPTool._extract_usage_dict({"nested": [{"deep": {"usage": {"total_tokens": 7}}}]})
        assert usage == {"total_tokens": 7}

        result_with_usage = CallToolResult(content=[], _meta={"usage": {"prompt_tokens": 1, "completion_tokens": 2}})
        derived = MCPTool._derive_usage_from_result(result_with_usage)
        assert derived.prompt_tokens == 1
        assert derived.completion_tokens == 2

        result_without_usage = CallToolResult(content=[], _meta=None)
        derived = MCPTool._derive_usage_from_result(result_without_usage)
        assert derived.total_tokens == 0

    # spec: mcp-client/mcp-textcontent-json-parsing-and-structuredcontent-mapping
    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    def test_mcp_tool_invoke_handles_content_types_and_structured_output(sqlite_session: Session) -> None:
        tool = _build_mcp_tool()
        img_data = base64.b64encode(b"img").decode()
        blob_data = base64.b64encode(b"blob").decode()
        result = CallToolResult(
            content=[
                TextContent(type="text", text='{"a": 1}'),
                ImageContent(type="image", data=img_data, mimeType="image/png"),
                EmbeddedResource(
                    type="resource",
                    resource=TextResourceContents(uri="file:///tmp/a.txt", text="embedded-text"),
                ),
                EmbeddedResource(
                    type="resource",
                    resource=BlobResourceContents(
                        uri="file:///tmp/b.bin",
                        blob=blob_data,
                        mimeType="application/octet-stream",
                    ),
                ),
            ],
            structuredContent={"x": 1},
            _meta={"usage": {"prompt_tokens": 2, "completion_tokens": 3}},
        )

        with (
            patch.object(MCPTool, "_prepare_remote_mcp_tool", return_value=None),
            patch.object(MCPTool, "_execute_remote_mcp_tool", return_value=result),
        ):
            messages = list(tool.invoke(session=sqlite_session, user_id="user-1", tool_parameters={"a": 1}))

        types = [m.type for m in messages]
        assert ToolInvokeMessage.MessageType.JSON in types
        assert ToolInvokeMessage.MessageType.BLOB in types
        assert ToolInvokeMessage.MessageType.TEXT in types
        assert ToolInvokeMessage.MessageType.VARIABLE in types
        assert tool.latest_usage.total_tokens == 5

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    def test_mcp_tool_invoke_raises_for_unsupported_embedded_resource(sqlite_session: Session) -> None:
        tool = _build_mcp_tool()
        # Use model_construct to bypass pydantic validation and force unsupported resource path.
        unsupported_resource: Any = object()
        bad_resource = EmbeddedResource.model_construct(type="resource", resource=unsupported_resource)
        result = CallToolResult(content=[bad_resource], _meta=None)

        with (
            patch.object(MCPTool, "_prepare_remote_mcp_tool", return_value=None),
            patch.object(MCPTool, "_execute_remote_mcp_tool", return_value=result),
        ):
            with pytest.raises(ToolInvokeError, match="Unsupported embedded resource type"):
                list(tool.invoke(session=sqlite_session, user_id="user-1", tool_parameters={}))

    @staticmethod
    def test_mcp_tool_handle_none_parameter_filters_empty_values() -> None:
        tool = _build_mcp_tool()
        cleaned = tool._handle_none_parameter({"a": 1, "b": None, "c": "", "d": "  ", "e": "ok"})
        assert cleaned == {"a": 1, "e": "ok"}

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
    @pytest.mark.parametrize(
        "domain_schema",
        [
            {"anyOf": [_STRING, _STRING_LIST]},
            {"anyOf": [_STRING_LIST, _STRING]},
            {"oneOf": [_STRING, _STRING_LIST]},
            {"oneOf": [_STRING_LIST, _STRING]},
            {"type": ["string", "array"], "items": _STRING},
            {"type": ["array", "string"], "items": _STRING},
        ],
    )
    def test_mcp_tool_invoke_preserves_values_of_mixed_type_union_parameters(
        sqlite_session: Session, domain_schema: dict[str, Any]
    ) -> None:
        tool = _build_mcp_tool()
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {"domain": domain_schema, "name": _STRING},
            "required": list[object](),
        }
        tool.entity.parameters = ToolTransformService.convert_mcp_schema_to_parameter(schema)
        prepared_provider = MCPProviderEntity(
            id="provider-id",
            server_identifier="mcp_server",
            name="provider",
            tenant_id="test_tenant",
            user_id="user-1",
            server_url="https://server.invalid",
            headers={},
            timeout=30,
            sse_read_timeout=60,
            authed=False,
            credentials={},
            tools=[],
            icon="",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        domains: tuple[list[str] | str, ...] = (["light", "cover"], "light")
        for domain in domains:
            fake_factory = _FakeMCPClientFactory()
            tool._mcp_client_factory = fake_factory

            def prepare(
                tool_parameters: MCPToolArguments,
                user_id: str | None = None,
                app_id: str | None = None,
                *,
                session: Session,
            ) -> _PreparedRemoteMCPToolInvocation:
                return _PreparedRemoteMCPToolInvocation(
                    server_url="https://server.invalid",
                    headers={},
                    provider_entity=prepared_provider,
                    session_factory=sessionmaker(bind=session.get_bind()),
                    auth_session=None,
                    tool_parameters=tool_parameters,
                    user_id=user_id,
                    app_id=app_id,
                    forward_identity_active=False,
                )

            with patch.object(tool, "_prepare_remote_mcp_tool", side_effect=prepare):
                list(
                    tool.invoke(session=sqlite_session, user_id="user-1", tool_parameters={"domain": domain, "name": 1})
                )

            assert fake_factory.invoked_tool_args == [{"domain": domain, "name": "1"}]

    # spec: mcp-client/ee-enterprise-identity-forwarding-fails-closed-without-user-context
    @staticmethod
    def test_inject_forwarded_identity_stamps_custom_header() -> None:
        """The minted SSO token must be placed in X-Dify-SSO-Token; the
        workspace-scoped Authorization header and any other custom headers must
        pass through untouched so provider credentials keep working."""
        from core.tools.mcp_tool.tool import FORWARDED_IDENTITY_HEADER

        tool = _build_forwarding_tool()
        headers: dict[str, str] = {"Authorization": "Bearer static-client-token", "X-Other": "keep"}

        with patch(
            "services.enterprise.enterprise_service.EnterpriseService.issue_mcp_token",
            return_value=("forwarded.jwt.payload", 1900000000),
        ):
            tool._inject_forwarded_identity(
                headers, user_id="alice", app_id=None, audience="https://mcp.example.com/mcp/"
            )

        assert headers[FORWARDED_IDENTITY_HEADER] == "forwarded.jwt.payload"
        assert headers["Authorization"] == "Bearer static-client-token"
        assert headers["X-Other"] == "keep"

    @staticmethod
    def test_inject_forwarded_identity_translates_token_error_to_invoke_error() -> None:
        """EnterpriseService failures must surface as ToolInvokeError so the
        workflow halts loudly instead of proceeding without identity."""
        from core.tools.mcp_tool.tool import FORWARDED_IDENTITY_HEADER
        from services.enterprise.base import MCPNoRefreshTokenError

        tool = _build_forwarding_tool()
        headers: dict[str, str] = {}

        with patch(
            "services.enterprise.enterprise_service.EnterpriseService.issue_mcp_token",
            side_effect=MCPNoRefreshTokenError("please re-sso"),
        ):
            with pytest.raises(ToolInvokeError, match="forwarded identity token"):
                tool._inject_forwarded_identity(
                    headers, user_id="alice", app_id=None, audience="https://mcp.example.com/mcp/"
                )

        # Headers must NOT have been mutated when token-issuance failed.
        assert FORWARDED_IDENTITY_HEADER not in headers
        assert "Authorization" not in headers

    @staticmethod
    def test_inject_forwarded_identity_sends_end_user_type_for_webapp() -> None:
        """A WEB_APP run forwards user_type=end_user so enterprise routes to the
        published-webapp token store."""
        tool = _build_forwarding_tool()
        tool.runtime = ToolRuntime(tenant_id="tenant-1", invoke_from=InvokeFrom.WEB_APP)
        headers: dict[str, str] = {}

        with patch(
            "services.enterprise.enterprise_service.EnterpriseService.issue_mcp_token",
            return_value=("forwarded.jwt", 1900000000),
        ) as issue:
            tool._inject_forwarded_identity(
                headers, user_id="eu-1", app_id="app-1", audience="https://mcp.example.com/mcp/"
            )

        assert issue.call_args.kwargs["user_type"] == "end_user"

    @staticmethod
    def test_inject_forwarded_identity_sends_account_type_for_debugger() -> None:
        """A DEBUGGER/console run forwards user_type=account (the existing behaviour)."""
        tool = _build_forwarding_tool()  # built with InvokeFrom.DEBUGGER
        headers: dict[str, str] = {}

        with patch(
            "services.enterprise.enterprise_service.EnterpriseService.issue_mcp_token",
            return_value=("forwarded.jwt", 1900000000),
        ) as issue:
            tool._inject_forwarded_identity(
                headers, user_id="acc-1", app_id=None, audience="https://mcp.example.com/mcp/"
            )

        assert issue.call_args.kwargs["user_type"] == "account"

    # spec: mcp-client/ee-enterprise-identity-forwarding-fails-closed-without-user-context
    @staticmethod
    def test_invoke_remote_mcp_tool_fails_closed_when_user_id_missing(
        config_overrides: Callable[..., None], sqlite_session: Session
    ) -> None:
        """When forwarding is enabled AND the deployment is enterprise, missing
        user_id must raise — never silently invoke as the static identity."""
        tool = _build_forwarding_tool()

        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        with pytest.raises(ToolInvokeError, match="no end-user context"):
            tool.invoke_remote_mcp_tool({}, user_id=None, app_id=None, session=sqlite_session)

    @staticmethod
    @pytest.mark.parametrize("active_caller", [False, True])
    def test_invoke_remote_mcp_tool_finishes_caller_scope_before_remote_io(
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
        tmp_path: Path,
        active_caller: bool,
    ) -> None:
        """Invocation prepares on the caller's bind, then runs remote I/O with no checked-out connection."""
        tenant_id = str(uuid4())
        caller_server_url = "https://caller.example.com/mcp"
        global_server_url = "https://global.example.com/mcp"
        database_path = sqlite_engine.url.database
        assert isinstance(database_path, str)
        caller_database_path = tmp_path / "caller.db"
        shutil.copyfile(database_path, caller_database_path)
        caller_engine = create_engine(
            f"sqlite:///{caller_database_path.as_posix()}",
            poolclass=QueuePool,
            pool_size=1,
            max_overflow=0,
            pool_timeout=0.5,
        )
        assert isinstance(caller_engine.pool, QueuePool)
        caller_pool = caller_engine.pool
        caller_session_factory = sessionmaker(bind=caller_engine, expire_on_commit=False)
        previous_storage = storage.__dict__.copy()
        previous_key_provider = key_provider_manager._provider
        try:
            with (
                TemporaryDirectory(prefix="mcp-tool-keys-") as storage_path,
                config_overrides_context(
                    KEY_PROVIDER_TYPE="local",
                    STORAGE_TYPE="local",
                    STORAGE_LOCAL_PATH=storage_path,
                ),
            ):
                test_app = Flask(__name__)
                storage.init_app(test_app)
                key_provider_manager.init_app(test_app)
                with sqlite_session_factory.begin() as tenant_seed_session:
                    tenant = Tenant(name="MCP Tool Workspace")
                    tenant.id = tenant_id
                    tenant_seed_session.add(tenant)
                    tenant_seed_session.flush()
                    tenant.encrypt_public_key = key_provider_manager.provider.generate_key_pair(tenant.id)
                tenant_public_key = tenant.encrypt_public_key
                with caller_session_factory.begin() as caller_seed_session:
                    caller_tenant = Tenant(name="MCP Tool Workspace", encrypt_public_key=tenant_public_key)
                    caller_tenant.id = tenant_id
                    caller_seed_session.add(caller_tenant)
                    caller_seed_session.add(
                        MCPToolProvider(
                            name="Caller Docs MCP",
                            server_identifier="mcp_server",
                            server_url=encrypter.encrypt_token(tenant_id, caller_server_url),
                            server_url_hash=hashlib.sha256(caller_server_url.encode()).hexdigest(),
                            tenant_id=tenant_id,
                            user_id=str(uuid4()),
                            icon=None,
                        )
                    )
                with sqlite_session_factory.begin() as global_seed_session:
                    global_seed_session.add(
                        MCPToolProvider(
                            name="Global Docs MCP",
                            server_identifier="mcp_server",
                            server_url=encrypter.encrypt_token(tenant_id, global_server_url),
                            server_url_hash=hashlib.sha256(global_server_url.encode()).hexdigest(),
                            tenant_id=tenant_id,
                            user_id=str(uuid4()),
                            icon=None,
                        )
                    )

                fake_client_factory = _FakeMCPClientFactory(
                    checked_out=caller_pool.checkedout,
                )
                provider_statements: list[str] = []

                def record_statement(*args: object) -> None:
                    provider_statements.append(str(args[2]))

                event.listen(caller_engine, "before_cursor_execute", record_statement)
                tool = MCPTool(
                    entity=ToolEntity(
                        identity=ToolIdentity(
                            author="author",
                            name="remote-tool",
                            label=I18nObject(en_US="remote-tool"),
                            provider="provider-id",
                        ),
                        parameters=[],
                        output_schema={},
                    ),
                    runtime=ToolRuntime(tenant_id=tenant_id, invoke_from=InvokeFrom.DEBUGGER),
                    tenant_id=tenant_id,
                    icon="icon.svg",
                    server_url=caller_server_url,
                    server_identifier="mcp_server",
                    mcp_client_factory=fake_client_factory,
                )

                with caller_session_factory.begin() as caller_session:
                    assert caller_session.in_transaction()
                    if active_caller:
                        caller_session.execute(text("SELECT 1"))
                        assert caller_pool.checkedout() == 1
                    else:
                        assert caller_pool.checkedout() == 0
                    provider_statements.clear()

                    messages_generator = tool.invoke(
                        session=caller_session,
                        user_id="user-1",
                        tool_parameters={"query": "hello"},
                    )

                    assert any("tool_mcp_providers" in statement for statement in provider_statements)
                    assert fake_client_factory.server_urls == []
                    assert caller_pool.checkedout() == (1 if active_caller else 0)

                assert caller_pool.checkedout() == 0
                assert fake_client_factory.server_urls == []
                messages = list(messages_generator)
                assert caller_pool.checkedout() == 0
                event.remove(caller_engine, "before_cursor_execute", record_statement)

                assert [_text_message(message).text for message in messages] == ["ok"]
                assert fake_client_factory.server_urls == [caller_server_url]
                assert fake_client_factory.invoked_tool_names == ["remote-tool"]
                assert fake_client_factory.invoked_tool_args == [{"query": "hello"}]
                assert [phase for phase, _ in fake_client_factory.checked_out_at_io] == [
                    "client_factory",
                    "client_enter",
                    "invoke_tool",
                ]
                assert all(count == 0 for _, count in fake_client_factory.checked_out_at_io)
        finally:
            caller_engine.dispose()
            storage.__dict__.clear()
            storage.__dict__.update(previous_storage)
            key_provider_manager._provider = previous_key_provider


def _make_mcp_tool(output_schema: dict[str, Any] | None = None) -> MCPTool:
    identity = ToolIdentity(
        author="test",
        name="test_mcp_tool",
        label=I18nObject(en_US="Test MCP Tool", zh_Hans="测试MCP工具"),
        provider="test_provider",
    )
    entity = ToolEntity(identity=identity, output_schema=output_schema or {})
    runtime = ToolRuntime(tenant_id="test_tenant")
    return MCPTool(
        entity=entity,
        runtime=runtime,
        tenant_id="test_tenant",
        icon="",
        server_url="https://server.invalid",
        server_identifier="provider_1",
        headers={},
    )


class TestMcpToolCasesTools:
    @staticmethod
    @pytest.fixture
    def orm_session(sqlite_engine: Engine) -> Iterator[Session]:
        """Use a real ORM session while MCP transport remains mocked."""
        with Session(sqlite_engine) as session:
            yield session

    class TestMCPToolInvoke:
        @pytest.mark.parametrize(
            ("content_factory", "mime_type"),
            [
                (
                    lambda b64, mt: ImageContent(type="image", data=b64, mimeType=mt),
                    "image/png",
                ),
                (
                    lambda b64, mt: AudioContent(type="audio", data=b64, mimeType=mt),
                    "audio/mpeg",
                ),
            ],
        )
        def test_invoke_image_or_audio_yields_blob(
            self, content_factory: Callable[[str, str], ContentBlock], mime_type: str, orm_session: Session
        ) -> None:
            tool = _make_mcp_tool()
            raw = b"\x00\x01test-bytes\x02"
            b64 = base64.b64encode(raw).decode()
            content = content_factory(b64, mime_type)
            result = CallToolResult(content=[content])

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                messages = list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            assert len(messages) == 1
            msg = messages[0]
            assert msg.type == ToolInvokeMessage.MessageType.BLOB
            assert isinstance(msg.message, ToolInvokeMessage.BlobMessage)
            assert msg.message.blob == raw
            assert msg.meta == {"mime_type": mime_type}

        def test_invoke_embedded_text_resource_yields_text(self, orm_session: Session) -> None:
            tool = _make_mcp_tool()
            text_resource = TextResourceContents(uri="file://test.txt", mimeType="text/plain", text="hello world")
            content = EmbeddedResource(type="resource", resource=text_resource)
            result = CallToolResult(content=[content])

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                messages = list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            assert len(messages) == 1
            msg = messages[0]
            assert msg.type == ToolInvokeMessage.MessageType.TEXT
            assert isinstance(msg.message, ToolInvokeMessage.TextMessage)
            assert msg.message.text == "hello world"

        @pytest.mark.parametrize(
            ("mime_type", "expected_mime"),
            [("application/pdf", "application/pdf"), (None, "application/octet-stream")],
        )
        def test_invoke_embedded_blob_resource_yields_blob(
            self, mime_type: str | None, expected_mime: str, orm_session: Session
        ) -> None:
            tool = _make_mcp_tool()
            raw = b"binary-data"
            b64 = base64.b64encode(raw).decode()
            blob_resource = BlobResourceContents(uri="file://doc.bin", mimeType=mime_type, blob=b64)
            content = EmbeddedResource(type="resource", resource=blob_resource)
            result = CallToolResult(content=[content])

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                messages = list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            assert len(messages) == 1
            msg = messages[0]
            assert msg.type == ToolInvokeMessage.MessageType.BLOB
            assert isinstance(msg.message, ToolInvokeMessage.BlobMessage)
            assert msg.message.blob == raw
            assert msg.meta == {"mime_type": expected_mime}

        def test_invoke_yields_variables_when_structured_content_and_schema(self, orm_session: Session) -> None:
            tool = _make_mcp_tool(output_schema={"type": "object"})
            result = CallToolResult(content=[], structuredContent={"a": 1, "b": "x"})

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                messages = list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            # Expect two variable messages corresponding to keys a and b
            assert len(messages) == 2
            var_msgs = [
                _variable_message(m) for m in messages if isinstance(m.message, ToolInvokeMessage.VariableMessage)
            ]
            assert {m.variable_name for m in var_msgs} == {"a", "b"}
            # Validate values
            values = {m.variable_name: m.variable_value for m in var_msgs}
            assert values == {"a": 1, "b": "x"}

        def test_invoke_yields_json_when_structured_content_has_no_output_schema(self, orm_session: Session) -> None:
            tool = _make_mcp_tool()
            result = CallToolResult(content=[], structuredContent={"a": 1, "b": "x"})

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                messages = list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            assert len(messages) == 1
            msg = messages[0]
            assert msg.type == ToolInvokeMessage.MessageType.JSON
            assert isinstance(msg.message, ToolInvokeMessage.JsonMessage)
            assert msg.message.json_object == {"a": 1, "b": "x"}

    class TestMCPToolUsageExtraction:
        """Test usage metadata extraction from MCP tool results."""

        def test_extract_usage_dict_from_direct_usage_field(self) -> None:
            """Test extraction when usage is directly in meta.usage field."""
            meta = {
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                    "total_price": "0.001",
                    "currency": "USD",
                }
            }
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is not None
            assert usage_dict["prompt_tokens"] == 100
            assert usage_dict["completion_tokens"] == 50
            assert usage_dict["total_tokens"] == 150
            assert usage_dict["total_price"] == "0.001"
            assert usage_dict["currency"] == "USD"

        def test_extract_usage_dict_from_nested_metadata(self) -> None:
            """Test extraction when usage is nested in meta.metadata.usage."""
            meta = {
                "metadata": {
                    "usage": {
                        "prompt_tokens": 200,
                        "completion_tokens": 100,
                        "total_tokens": 300,
                    }
                }
            }
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is not None
            assert usage_dict["prompt_tokens"] == 200
            assert usage_dict["total_tokens"] == 300

        def test_extract_usage_dict_from_flat_token_fields(self) -> None:
            """Test extraction when token counts are directly in meta."""
            meta = {
                "prompt_tokens": 150,
                "completion_tokens": 75,
                "total_tokens": 225,
                "currency": "EUR",
            }
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is not None
            assert usage_dict["prompt_tokens"] == 150
            assert usage_dict["completion_tokens"] == 75
            assert usage_dict["total_tokens"] == 225
            assert usage_dict["currency"] == "EUR"

        def test_extract_usage_dict_recursive(self) -> None:
            """Test recursive search through nested structures."""
            meta = {
                "custom": {
                    "nested": {
                        "usage": {
                            "total_tokens": 500,
                            "prompt_tokens": 300,
                            "completion_tokens": 200,
                        }
                    }
                }
            }
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is not None
            assert usage_dict["total_tokens"] == 500

        def test_extract_usage_dict_from_list(self) -> None:
            """Test extraction from nested list structures."""
            meta = {
                "items": [
                    {"usage": {"total_tokens": 100}},
                    {"other": "data"},
                ]
            }
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is not None
            assert usage_dict["total_tokens"] == 100

        def test_extract_usage_dict_returns_none_when_missing(self) -> None:
            """Test that None is returned when no usage data is present."""
            meta = {"other": "data", "custom": {"nested": {"value": 123}}}
            usage_dict = MCPTool._extract_usage_dict(meta)
            assert usage_dict is None

        def test_extract_usage_dict_empty_meta(self) -> None:
            """Test with empty meta dict."""
            usage_dict = MCPTool._extract_usage_dict({})
            assert usage_dict is None

        def test_derive_usage_from_result_with_meta(self) -> None:
            """Test _derive_usage_from_result with populated meta."""
            meta = {
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                    "total_price": "0.0015",
                    "currency": "USD",
                }
            }
            result = CallToolResult(content=[], _meta=meta)
            usage = MCPTool._derive_usage_from_result(result)

            assert isinstance(usage, LLMUsage)
            assert usage.prompt_tokens == 100
            assert usage.completion_tokens == 50
            assert usage.total_tokens == 150
            assert usage.total_price == Decimal("0.0015")
            assert usage.currency == "USD"

        def test_derive_usage_from_result_without_meta(self) -> None:
            """Test _derive_usage_from_result with no meta returns empty usage."""
            result = CallToolResult(content=[], meta=None)
            usage = MCPTool._derive_usage_from_result(result)

            assert isinstance(usage, LLMUsage)
            assert usage.total_tokens == 0
            assert usage.prompt_tokens == 0
            assert usage.completion_tokens == 0

        def test_derive_usage_from_result_calculates_total_tokens(self) -> None:
            """Test that total_tokens is calculated when missing."""
            meta = {
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    # total_tokens is missing
                }
            }
            result = CallToolResult(content=[], _meta=meta)
            usage = MCPTool._derive_usage_from_result(result)

            assert usage.total_tokens == 150  # 100 + 50
            assert usage.prompt_tokens == 100
            assert usage.completion_tokens == 50

        def test_invoke_sets_latest_usage_from_meta(self, orm_session: Session) -> None:
            """Test that _invoke sets _latest_usage from result meta."""
            tool = _make_mcp_tool()
            meta = {
                "usage": {
                    "prompt_tokens": 200,
                    "completion_tokens": 100,
                    "total_tokens": 300,
                    "total_price": "0.003",
                    "currency": "USD",
                }
            }
            result = CallToolResult(content=[TextContent(type="text", text="test")], _meta=meta)

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            # Verify latest_usage was set correctly
            assert tool.latest_usage.prompt_tokens == 200
            assert tool.latest_usage.completion_tokens == 100
            assert tool.latest_usage.total_tokens == 300
            assert tool.latest_usage.total_price == Decimal("0.003")

        def test_invoke_with_no_meta_returns_empty_usage(self, orm_session: Session) -> None:
            """Test that _invoke returns empty usage when no meta is present."""
            tool = _make_mcp_tool()
            result = CallToolResult(content=[TextContent(type="text", text="test")], _meta=None)

            with (
                patch.object(tool, "_prepare_remote_mcp_tool", return_value=None),
                patch.object(tool, "_execute_remote_mcp_tool", return_value=result),
            ):
                list(tool._invoke(session=orm_session, user_id="test_user", tool_parameters={}))

            # Verify latest_usage is empty
            assert tool.latest_usage.total_tokens == 0
            assert tool.latest_usage.prompt_tokens == 0
            assert tool.latest_usage.completion_tokens == 0

        def test_latest_usage_property_returns_llm_usage(self) -> None:
            """Test that latest_usage property returns LLMUsage instance."""
            tool = _make_mcp_tool()
            assert isinstance(tool.latest_usage, LLMUsage)

        def test_initial_usage_is_empty(self) -> None:
            """Test that MCPTool is initialized with empty usage."""
            tool = _make_mcp_tool()
            assert tool.latest_usage.total_tokens == 0
            assert tool.latest_usage.prompt_tokens == 0
            assert tool.latest_usage.completion_tokens == 0
            assert tool.latest_usage.total_price == Decimal(0)

        @pytest.mark.parametrize(
            "meta_data",
            [
                # Direct usage field
                {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
                # Nested metadata
                {"metadata": {"usage": {"total_tokens": 100}}},
                # Flat token fields
                {"total_tokens": 50, "prompt_tokens": 30, "completion_tokens": 20},
                # With price info
                {
                    "usage": {
                        "total_tokens": 150,
                        "total_price": "0.002",
                        "currency": "EUR",
                    }
                },
                # Deep nested
                {"level1": {"level2": {"usage": {"total_tokens": 200}}}},
            ],
        )
        def test_various_meta_formats(self, meta_data: dict[str, Any]) -> None:
            """Test that various meta formats are correctly parsed."""
            result = CallToolResult(content=[], _meta=meta_data)
            usage = MCPTool._derive_usage_from_result(result)

            assert isinstance(usage, LLMUsage)
            # Should have at least some usage data
            if meta_data.get("usage", {}).get("total_tokens") or meta_data.get("total_tokens"):
                expected_total = (
                    meta_data.get("usage", {}).get("total_tokens")
                    or meta_data.get("total_tokens")
                    or meta_data.get("metadata", {}).get("usage", {}).get("total_tokens")
                    or meta_data.get("level1", {}).get("level2", {}).get("usage", {}).get("total_tokens")
                )
                if expected_total:
                    assert usage.total_tokens == expected_total
