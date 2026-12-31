from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Unpack, cast
from uuid import uuid4

import pytest
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.protocol.knowledge_fs import (
    KnowledgeFsBinding,
    KnowledgeFsCitation,
    KnowledgeFsCommand,
    KnowledgeFsCommandName,
    KnowledgeFsError,
    KnowledgeFsPrepareRequest,
)
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from core.app.file_access import FileAccessScope
from enums import DeploymentEdition
from models.account import TenantAccountJoin
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.enums import AppStatus, EndUserType
from models.knowledge_fs import KnowledgeFSAppSpaceJoinType
from models.model import App, AppMode, EndUser
from repositories.agent.agent_config_repository import AgentConfigRepository
from repositories.agent.agent_knowledge_repository import AgentKnowledgeRepository
from repositories.knowledge_fs.query_image_file_repository import SQLAlchemyQueryImageFileRepository
from services.agent import knowledge_gateway as gateway
from services.agent.config_assets_store import AgentConfigTargetError
from services.agent.knowledge_citations import knowledge_sources_from_tool_part
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.errors import KnowledgeFSWorkflowQueryImageReference
from services.knowledge_fs.query_images import KnowledgeFSQueryImageMetadata
from services.knowledge_fs.runtime import KnowledgeFSRuntime
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.services.knowledge_fs_services_b_fakes import RecordingCallable

SPACE = "00000000-0000-4000-8000-000000000001"
NODE = "00000000-0000-4000-8000-000000000002"
DOC = "00000000-0000-4000-8000-000000000003"
BINDING = KnowledgeFsBinding(id="docs", control_space_id=SPACE, name="产品说明")
SOUL = AgentSoulConfig.model_validate({"knowledge": {"spaces": [BINDING.model_dump()]}})
CONTEXT = DifyExecutionContextLayerConfig(
    tenant_id="tenant",
    app_id="app",
    agent_id="agent",
    user_id="account",
    user_from="account",
    agent_mode="agent_app",
    invoke_from="published",
    agent_config_version_id="snapshot",
    agent_config_version_kind="snapshot",
)
CITATION = KnowledgeFsCitation(
    id="kfs_" + "a" * 32,
    control_space_id=SPACE,
    space_name=BINDING.name,
    node_id=NODE,
    document_asset_id=DOC,
    artifact_hash="a" * 64,
    parse_artifact_id="parse",
    document_version=2,
    document_title="说明.pdf",
)


ISSUED = KnowledgeFSIssuedProductCapability(
    token="private-token",
    expires_at=datetime(2026, 7, 21, tzinfo=UTC),
    operation_id="operation",
    knowledge_space_id=SPACE,
    knowledge_space_revision=1,
    trace_id="trace",
    authorization_fingerprint="a" * 64,
)


@dataclass
class FakeBroker:
    issued: KnowledgeFSIssuedProductCapability = ISSUED
    issue_interactive_calls: list[dict[str, object]] = field(default_factory=list)

    def issue_interactive(self, **kwargs: object) -> KnowledgeFSIssuedProductCapability:
        self.issue_interactive_calls.append(kwargs)
        return self.issued


@dataclass
class FakeAppCapabilities:
    """Issues `issued` unless `issue_failure` is set; records issuance and investigation captures."""

    issued: KnowledgeFSIssuedProductCapability = ISSUED
    issue_failure: Exception | None = None
    issue_calls: list[dict[str, object]] = field(default_factory=list)
    capture_calls: list[dict[str, object]] = field(default_factory=list)

    def issue(self, **kwargs: object) -> KnowledgeFSIssuedProductCapability:
        self.issue_calls.append(kwargs)
        if self.issue_failure is not None:
            raise self.issue_failure
        return self.issued

    def capture_agent_investigation(self, **kwargs: object) -> dict[str, object]:
        self.capture_calls.append(kwargs)
        return {}


@dataclass
class FakeRuntime:
    broker: FakeBroker = field(default_factory=FakeBroker)
    app_capabilities: FakeAppCapabilities = field(default_factory=FakeAppCapabilities)


class CommandArgs(TypedDict, total=False, closed=True):
    query: str
    path: str
    old_path: str
    new_path: str
    cursor: str
    limit: int
    depth: int
    node_id: str
    receipt_id: str
    item_id: str
    image_file_ids: list[str]


def request(
    name: KnowledgeFsCommandName = "spaces",
    context: DifyExecutionContextLayerConfig = CONTEXT,
    **args: Unpack[CommandArgs],
) -> KnowledgeFsPrepareRequest:
    cmd = KnowledgeFsCommand.model_validate(
        {"command_id": uuid4(), "command": name, **({"space": "docs"} if name != "spaces" else {}), **args}
    )
    return KnowledgeFsPrepareRequest(
        execution_context=context,
        bindings=[BINDING],
        command=cmd,
        agent_supports_vision=True,
        citation=CITATION if cmd.receipt_id else None,
    )


@pytest.fixture
def authorized_configs(sqlite_session_factory: sessionmaker[Session]) -> AgentConfigRepository:
    """Persist an admitted Agent and both config kinds used by the gateway tests."""
    snapshot = AgentConfigSnapshot(tenant_id="tenant", agent_id="agent", version=1, config_snapshot=SOUL)
    snapshot.id = "snapshot"
    draft = AgentConfigDraft(
        tenant_id="tenant", agent_id="agent", draft_type=AgentConfigDraftType.DRAFT, config_snapshot=SOUL
    )
    draft.id = "snapshot"
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                App(
                    id="app",
                    tenant_id="tenant",
                    name="Agent",
                    mode=AppMode.AGENT,
                    status=AppStatus.NORMAL,
                    enable_site=True,
                    enable_api=True,
                    max_active_requests=0,
                ),
                Agent(
                    id="agent",
                    tenant_id="tenant",
                    name="Agent",
                    app_id="app",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.AGENT_APP,
                ),
                TenantAccountJoin(tenant_id="tenant", account_id="account"),
                snapshot,
                draft,
            ]
        )
    return AgentConfigRepository(session_factory=sqlite_session_factory)


@pytest.fixture
def authorized_gateway(
    monkeypatch: pytest.MonkeyPatch,
    authorized_configs: AgentConfigRepository,
    sqlite_session_factory: sessionmaker[Session],
) -> tuple[gateway.AgentKnowledgeGateway, FakeRuntime]:
    """Use real owner and config reads while recording external capability requests."""
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        KNOWLEDGE_FS_ENABLED=True,
        KNOWLEDGE_FS_BASE_URL="http://kfs:8000",
    )
    runtime = FakeRuntime()
    return (
        gateway.AgentKnowledgeGateway(
            contexts=AgentKnowledgeRepository(session_factory=sqlite_session_factory),
            configs=authorized_configs,
            load_runtime=lambda: cast(KnowledgeFSRuntime, runtime),
            validate_query_images=SQLAlchemyQueryImageFileRepository(
                session_maker=sqlite_session_factory
            ).check_references,
        ),
        runtime,
    )


@pytest.mark.parametrize(
    "context",
    [CONTEXT, CONTEXT.model_copy(update={"agent_config_version_kind": "draft", "invoke_from": "debugger"})],
    ids=("published", "preview"),
)
@pytest.mark.parametrize("command", ["search", "spaces"])
def test_disabled_feature_blocks_agent_commands_before_capability_issuance(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    monkeypatch: pytest.MonkeyPatch,
    context: DifyExecutionContextLayerConfig,
    command: KnowledgeFsCommandName,
) -> None:
    service, runtime = authorized_gateway
    apply_config_overrides(monkeypatch, KNOWLEDGE_FS_ENABLED=False)
    context = context.model_copy(update={"tenant_id": "unavailable"})
    prepared_request = (
        request("search", context=context, query="hello") if command == "search" else request("spaces", context=context)
    )

    with pytest.raises(KnowledgeFsError) as error:
        service.prepare(prepared_request)

    assert error.value.code == "KNOWLEDGE_UNAVAILABLE"
    assert error.value.status_code == 503
    assert runtime.app_capabilities.issue_calls == []
    assert runtime.broker.issue_interactive_calls == []


@pytest.mark.parametrize(
    ("name", "args", "operation", "query"),
    [
        ("capabilities", {}, "getSettings", {}),
        ("search", {"query": "hello"}, "retrieveEvidence", {}),
        ("ls", {"path": "/knowledge"}, "listKnowledgeFs", {"path": "/knowledge", "limit": "10"}),
        (
            "tree",
            {"path": "/knowledge", "cursor": "next", "depth": 3},
            "treeKnowledgeFs",
            {"path": "/knowledge", "limit": "10", "cursor": "next", "depth": "3"},
        ),
        (
            "find",
            {"path": "/knowledge", "query": "manual"},
            "findKnowledgeFs",
            {"path": "/knowledge", "limit": "10", "nameContains": "manual"},
        ),
        (
            "grep",
            {"path": "/knowledge", "query": "manual"},
            "grepKnowledgeFs",
            {"path": "/knowledge", "limit": "10", "q": "manual", "timeoutMs": "5000"},
        ),
        ("cat", {"path": "/knowledge/a", "limit": 5}, "catKnowledgeFs", {"path": "/knowledge/a", "limit": "5"}),
        ("stat", {"path": "/knowledge/a"}, "statKnowledgeFs", {"path": "/knowledge/a"}),
        (
            "diff",
            {"old_path": "/knowledge/a", "new_path": "/knowledge/b"},
            "diffKnowledgeFs",
            {"oldPath": "/knowledge/a", "newPath": "/knowledge/b", "mode": "line"},
        ),
        ("open", {"node_id": NODE}, "openNodeKnowledgeFs", {"nodeId": NODE}),
        ("images", {"receipt_id": CITATION.id}, "getDocumentMultimodalManifest", {}),
        (
            "image",
            {"receipt_id": CITATION.id, "item_id": "image-1"},
            "getDocumentMultimodalAsset",
            {"variant": "thumbnail", "expectedArtifactHash": CITATION.artifact_hash},
        ),
    ],
)
def test_every_command_maps_to_exact_current_product_contract(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    name: KnowledgeFsCommandName,
    args: CommandArgs,
    operation: str,
    query: dict[str, str],
) -> None:
    service, runtime = authorized_gateway
    result = service.prepare(request(name, **args))
    assert result.operation == operation
    assert result.query == query
    assert result.url is not None
    assert result.url.startswith(f"http://kfs:8000/knowledge-spaces/{SPACE}/")
    assert runtime.app_capabilities.issue_calls[-1]["caller_kind"] is KnowledgeFSAppSpaceJoinType.AGENT
    assert "private-token" not in repr(result)
    if name == "search":
        assert result.payload is not None
        assert result.payload["mode"] == "fast"
        assert result.payload["includeText"] is True
        assert "plan" not in result.payload
        assert "answer" not in result.payload


def test_space_subset_changed_config_and_receipt_scope_fail_closed(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
) -> None:
    service, runtime = authorized_gateway
    value = request("search", query="x")
    value.command.space = "another-space"
    with pytest.raises(KnowledgeFsError, match="Choose an Agent Knowledge Base"):
        service.prepare(value)
    value = request()
    value.bindings = [BINDING.model_copy(update={"name": "swapped"})]
    with pytest.raises(KnowledgeFsError, match="bindings changed"):
        service.prepare(value)
    value = request("image", receipt_id=CITATION.id, item_id="image-1")
    value.citation = CITATION.model_copy(update={"control_space_id": DOC})
    with pytest.raises(KnowledgeFsError, match="receipt"):
        service.prepare(value)
    value = request("image", receipt_id=CITATION.id, item_id="image-1")
    value.agent_supports_vision = False
    with pytest.raises(KnowledgeFsError, match="cannot consume images"):
        service.prepare(value)
    assert runtime.app_capabilities.issue_calls == []


def test_classic_bindings_do_not_block_knowledge_fs_authorization(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    soul = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "spaces": [BINDING.model_dump()],
                "sets": [
                    {
                        "id": "classic",
                        "name": "Classic Docs",
                        "datasets": [{"id": "dataset-1"}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {"mode": "multiple", "top_k": 3},
                    }
                ],
            }
        }
    )
    with sqlite_session_factory.begin() as session:
        session.get_one(AgentConfigSnapshot, "snapshot").config_snapshot = soul
    service, runtime = authorized_gateway

    result = service.prepare(request("search", query="hello"))

    assert result.operation == "retrieveEvidence"
    assert len(runtime.app_capabilities.issue_calls) == 1


def test_missing_space_is_excluded_and_binding_description_is_preserved(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    bound = KnowledgeFsBinding(id="docs", control_space_id=SPACE, name="产品说明", description="API reference")
    soul = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "spaces": [
                    bound.model_dump(),
                    {"id": "missing", "control_space_id": DOC, "name": "Imported", "is_missing": True},
                ]
            }
        }
    )
    with sqlite_session_factory.begin() as session:
        session.get_one(AgentConfigSnapshot, "snapshot").config_snapshot = soul
    service, runtime = authorized_gateway

    prepared_request = request("search", query="hello")
    prepared_request.bindings = [bound]
    result = service.prepare(prepared_request)
    assert result.binding == bound
    assert len(runtime.app_capabilities.issue_calls) == 1

    prepared_request.bindings = [bound.model_copy(update={"description": "other"})]
    with pytest.raises(KnowledgeFsError, match="bindings changed"):
        service.prepare(prepared_request)


def test_preview_never_issues_app_grants_and_revocation_is_rechecked(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
) -> None:
    service, runtime = authorized_gateway
    preview = CONTEXT.model_copy(update={"agent_config_version_kind": "draft", "invoke_from": "debugger"})
    service.prepare(request("search", context=preview, query="x"))
    assert len(runtime.broker.issue_interactive_calls) == 1
    assert runtime.app_capabilities.issue_calls == []
    runtime.app_capabilities.issue_failure = PermissionError("revoked")
    with pytest.raises(PermissionError):
        service.prepare(request("search", query="x"))
    assert service.prepare(request()).data == {"spaces": [{"id": "docs", "name": "产品说明", "available": False}]}


def test_preview_query_images_use_current_account_authorization_without_app_grants(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime], monkeypatch: pytest.MonkeyPatch
) -> None:
    service, runtime = authorized_gateway
    image_id = str(uuid4())
    validate = RecordingCallable(
        result=[KnowledgeFSQueryImageMetadata(upload_file_id=image_id, byte_size=10, mime_type="image/png")]
    )
    monkeypatch.setattr(service, "_validate_query_images", validate)
    preview = CONTEXT.model_copy(update={"agent_config_version_kind": "draft", "invoke_from": "debugger"})
    result = service.prepare(request("search", context=preview, image_file_ids=[image_id]))
    assert [call.kwargs for call in validate.calls] == [
        {"tenant_id": "tenant", "account_id": "account", "upload_file_ids": [image_id], "mark_used": False}
    ]
    assert result.payload is not None
    assert result.payload["queryImages"] == [{"uploadFileId": image_id}]
    assert result.payload["query"] == ""
    assert runtime.app_capabilities.issue_calls == []
    validate.failure = PermissionError("revoked")
    with pytest.raises(PermissionError):
        service.prepare(request("search", context=preview, image_file_ids=[image_id]))


def test_published_query_images_use_file_scope_and_keep_grants_out_of_public_payload(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime], monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.knowledge_fs.product_remote import KNOWLEDGE_FS_QUERY_IMAGE_GRANTS_HEADER

    service, _ = authorized_gateway
    image_id = str(uuid4())
    file = object()
    resolve = RecordingCallable(result=file)
    grant = RecordingCallable(
        result=KnowledgeFSWorkflowQueryImageReference(
            upload_file_id=image_id, access_grant="private-image-grant", byte_size=10, mime_type="image/png"
        )
    )
    scope = RecordingCallable[AbstractContextManager[None]](result=nullcontext())
    monkeypatch.setattr(gateway, "build_from_mapping", resolve)
    monkeypatch.setattr(gateway, "issue_workflow_query_image_reference", grant)
    monkeypatch.setattr(gateway, "bind_file_access_scope", scope)
    context = CONTEXT.model_copy(update={"invoke_from": "web-app"})
    result = service.prepare(request("search", context=context, query="diagram", image_file_ids=[image_id]))
    assert resolve.calls[-1].kwargs["mapping"] == {
        "type": "image",
        "transfer_method": "local_file",
        "upload_file_id": image_id,
    }
    bound_scope = scope.calls[-1].args[0]
    assert isinstance(bound_scope, FileAccessScope)
    assert bound_scope.user_id == "account"
    assert [call.kwargs for call in grant.calls] == [{"app_id": "app", "tenant_id": "tenant", "file": file}]
    assert result.payload is not None
    assert result.payload["queryImages"] == [{"uploadFileId": image_id}]
    assert result.headers[KNOWLEDGE_FS_QUERY_IMAGE_GRANTS_HEADER]
    assert "private-image-grant" not in repr(result)


def test_real_context_scope_rejects_foreign_tenant_wrong_agent_and_changed_workflow(
    sqlite_session_factory: sessionmaker[Session], authorized_configs: AgentConfigRepository
) -> None:
    service = gateway.AgentKnowledgeGateway(
        contexts=AgentKnowledgeRepository(session_factory=sqlite_session_factory),
        configs=authorized_configs,
        load_runtime=lambda: pytest.fail("Context authorization must not load the runtime"),
        validate_query_images=SQLAlchemyQueryImageFileRepository(session_maker=sqlite_session_factory).check_references,
    )
    assert service._authorize_context(request()) == SOUL
    with pytest.raises(AgentConfigTargetError):
        service._authorize_context(request(context=CONTEXT.model_copy(update={"agent_config_version_id": "unknown"})))
    for changes in (
        {"tenant_id": "foreign"},
        {"agent_id": "foreign-agent"},
        {"agent_mode": "workflow_run", "workflow_id": "wf", "node_id": "node"},
    ):
        with pytest.raises(KnowledgeFsError):
            service._authorize_context(request(context=CONTEXT.model_copy(update=changes)))
    with sqlite_session_factory.begin() as session:
        session.get_one(Agent, "agent").status = AgentStatus.ARCHIVED
    with pytest.raises(KnowledgeFsError, match="unavailable"):
        service._authorize_context(request())


def test_execution_admission_rechecks_workspace_membership(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Revoking the caller's membership blocks new grants until that exact membership is restored."""
    service, runtime = authorized_gateway
    service.prepare(request())
    assert len(runtime.app_capabilities.issue_calls) == 1

    with sqlite_session_factory.begin() as session:
        session.delete(session.scalars(select(TenantAccountJoin)).one())
        session.add_all(
            [
                TenantAccountJoin(tenant_id="foreign", account_id="account"),
                TenantAccountJoin(tenant_id="tenant", account_id="other-account"),
            ]
        )
    with pytest.raises(KnowledgeFsError, match="membership") as error:
        service.prepare(request())
    assert error.value.code == "KNOWLEDGE_CONTEXT_INVALID"
    assert error.value.status_code == 403
    assert len(runtime.app_capabilities.issue_calls) == 1

    with sqlite_session_factory.begin() as session:
        session.add(TenantAccountJoin(tenant_id="tenant", account_id="account"))
    service.prepare(request())
    assert len(runtime.app_capabilities.issue_calls) == 2


@pytest.mark.usefixtures("authorized_configs")
def test_execution_admission_closes_its_session_before_config_reads(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Complete admission before opening the exact version read; rejected owners never read config."""
    admission_sessions: list[Session] = []
    config_sessions: list[Session] = []

    def admission_session() -> Session:
        session = sqlite_session_factory()
        admission_sessions.append(session)
        return session

    def config_session() -> Session:
        assert admission_sessions
        assert all(not session.in_transaction() for session in admission_sessions)
        session = sqlite_session_factory()
        config_sessions.append(session)
        return session

    service = gateway.AgentKnowledgeGateway(
        contexts=AgentKnowledgeRepository(session_factory=admission_session),
        configs=AgentConfigRepository(session_factory=config_session),
        load_runtime=lambda: pytest.fail("Context authorization must not load the runtime"),
        validate_query_images=SQLAlchemyQueryImageFileRepository(session_maker=sqlite_session_factory).check_references,
    )
    assert service._authorize_context(request()) == SOUL
    assert len(admission_sessions) == len(config_sessions) == 1
    assert not config_sessions[0].in_transaction()

    context = CONTEXT.model_copy(update={"user_id": "unavailable", "agent_config_version_id": "missing"})
    with pytest.raises(KnowledgeFsError, match="Workspace membership is unavailable.") as error:
        service._authorize_context(request(context=context))
    assert error.value.code == "KNOWLEDGE_CONTEXT_INVALID"
    assert error.value.status_code == 403
    assert len(admission_sessions) == 2
    assert not admission_sessions[-1].in_transaction()
    assert len(config_sessions) == 1

    with pytest.raises(KnowledgeFsError, match="Complete Agent execution context is required."):
        service._authorize_context(request(context=CONTEXT.model_copy(update={"user_id": None})))
    assert len(admission_sessions) == 2


def test_execution_admission_requires_tenant_and_app_scoped_end_user(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Only a matching application end user can issue a published capability."""
    service, runtime = authorized_gateway
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                EndUser(
                    id="local-user", tenant_id="tenant", app_id="app", type=EndUserType.BROWSER, session_id="local"
                ),
                EndUser(
                    id="foreign-user", tenant_id="foreign", app_id="app", type=EndUserType.BROWSER, session_id="foreign"
                ),
                EndUser(
                    id="other-app-user",
                    tenant_id="tenant",
                    app_id="other",
                    type=EndUserType.BROWSER,
                    session_id="other",
                ),
            ]
        )

    context = CONTEXT.model_copy(update={"user_from": "end-user", "user_id": "local-user"})
    service.prepare(request(context=context))
    assert len(runtime.app_capabilities.issue_calls) == 1
    for user_id in ("foreign-user", "other-app-user", "missing-user"):
        with pytest.raises(KnowledgeFsError, match="Application user is unavailable.") as error:
            service.prepare(request(context=context.model_copy(update={"user_id": user_id})))
        assert error.value.code == "KNOWLEDGE_CONTEXT_INVALID"
        assert error.value.status_code == 403
    assert len(runtime.app_capabilities.issue_calls) == 1


def test_execution_admission_requires_the_workflow_binding_snapshot(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Only the current tenant, node, Agent and snapshot can receive a Workflow grant."""
    service, runtime = authorized_gateway
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                App(
                    id="workflow-app",
                    tenant_id="tenant",
                    name="Workflow",
                    mode=AppMode.WORKFLOW,
                    status=AppStatus.NORMAL,
                    enable_site=True,
                    enable_api=True,
                    max_active_requests=0,
                ),
                WorkflowAgentNodeBinding(
                    id="binding",
                    tenant_id="tenant",
                    app_id="workflow-app",
                    workflow_id="workflow",
                    workflow_version="published",
                    node_id="node",
                    binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                    agent_id="agent",
                    current_snapshot_id="snapshot",
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )
    context = CONTEXT.model_copy(
        update={"app_id": "workflow-app", "agent_mode": "workflow_run", "workflow_id": "workflow", "node_id": "node"}
    )
    service.prepare(request(context=context))
    assert len(runtime.app_capabilities.issue_calls) == 1
    assert runtime.app_capabilities.issue_calls[0]["caller_kind"] is KnowledgeFSAppSpaceJoinType.WORKFLOW
    for changes in (
        {"app_id": "app"},
        {"workflow_id": "other"},
        {"node_id": "other"},
        {"agent_config_version_id": "other"},
    ):
        with pytest.raises(KnowledgeFsError, match="Workflow Agent binding changed.") as error:
            service.prepare(request(context=context.model_copy(update=changes)))
        assert error.value.code == "KNOWLEDGE_CONTEXT_INVALID"
        assert error.value.status_code == 403

    # Keep the admitted context and snapshot intact while changing one persisted owner at a time.
    for tenant_id, agent_id in (("foreign", "agent"), ("tenant", "other-agent")):
        with sqlite_session_factory.begin() as session:
            binding = session.get_one(WorkflowAgentNodeBinding, "binding")
            binding.tenant_id = tenant_id
            binding.agent_id = agent_id
        with pytest.raises(KnowledgeFsError, match="Workflow Agent binding changed.") as error:
            service.prepare(request(context=context))
        assert error.value.code == "KNOWLEDGE_CONTEXT_INVALID"
        assert error.value.status_code == 403
    assert len(runtime.app_capabilities.issue_calls) == 1


def test_only_trusted_tool_metadata_produces_sources() -> None:
    content = {"knowledge_results": [{"data": {"items": [{"receipt_id": CITATION.id, "text": "evidence"}]}}]}
    assert knowledge_sources_from_tool_part({"part_kind": "tool-return", "content": content}) == []
    part = {
        "part_kind": "tool-return",
        "content": content,
        "metadata": {"knowledge_fs_citations": [CITATION.model_dump(), CITATION.model_dump(), {"id": "forged"}]},
    }
    sources = knowledge_sources_from_tool_part(part)
    assert len(sources) == 1
    assert sources[0].knowledge_fs_citation == CITATION
    assert sources[0].content == "evidence"
    assert sources[0].score is None


def test_investigation_capture_reauthorizes_agent_and_keeps_stable_id(
    authorized_gateway: tuple[gateway.AgentKnowledgeGateway, FakeRuntime],
) -> None:
    from dify_agent.protocol.knowledge_investigation import KnowledgeAttempt, KnowledgeInvestigationPayload

    service, runtime = authorized_gateway
    report = KnowledgeInvestigationPayload(
        investigation_id=uuid4(),
        execution_context=CONTEXT,
        bindings=[BINDING],
        query="refund",
        answer="unknown",
        status="completed",
        attempts=[
            KnowledgeAttempt(
                command_id=uuid4(),
                control_space_id=SPACE,
                command="search",
                query="refund",
                outcome="empty",
                started_at_ms=1,
                elapsed_ms=4,
                delivered=True,
                authorization_fingerprint="a" * 64,
            )
        ],
    )
    service.capture_investigation(report, SPACE)
    first = runtime.app_capabilities.capture_calls[-1]["payload"]
    service.capture_investigation(report, SPACE)
    assert runtime.app_capabilities.capture_calls[-1]["payload"] == first
    assert isinstance(first, dict)
    assert first["query"] == "refund"
    assert len(first["attempts"]) == 1
    assert runtime.app_capabilities.issue_calls[-1]["caller_kind"] == KnowledgeFSAppSpaceJoinType.AGENT
    assert runtime.app_capabilities.issue_calls[-1]["operation_id"] == "captureAgentKnowledgeInvestigation"
    runtime.app_capabilities.issued = ISSUED._replace(authorization_fingerprint="b" * 64)
    with pytest.raises(KnowledgeFsError, match="authorization changed"):
        service.capture_investigation(report, SPACE)
    assert len(runtime.app_capabilities.capture_calls) == 2
    with pytest.raises(KnowledgeFsError, match="not bound"):
        service.capture_investigation(report, str(uuid4()))
