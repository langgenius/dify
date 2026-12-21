from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import override

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from events.event_handlers import sync_knowledge_fs_bindings_when_app_published_workflow_updated as handler
from models.enums import AppStatus
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
)
from models.model import App, AppMode
from models.workflow import Workflow
from repositories.knowledge_fs.app_bindings import SQLAlchemyAppBindings, SQLKnowledgeFSAppCatalog
from repositories.knowledge_fs.authorization import SQLAlchemyKnowledgeFSAuthorization
from repositories.knowledge_fs.product_spaces import SQLAlchemyProductSpaces
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from services.knowledge_fs.app_binding_management import (
    KnowledgeFSAppBindingManagementService,
)
from services.knowledge_fs.batch_capability import KnowledgeFSBatchCapabilityBroker
from services.knowledge_fs.cutover import KnowledgeFSWorkspaceCutoverService
from services.knowledge_fs.cutover_runtime_gate import SQLKnowledgeFSWorkspaceRuntimeGate
from services.knowledge_fs.greenfield_initializer import KnowledgeFSWorkspaceGreenfieldInitializer
from services.knowledge_fs.knowledge_retrieval_v2.validation import missing_control_space_ids
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.product_remote import UnavailableKnowledgeFSProductRemote
from services.knowledge_fs.product_service import KnowledgeFSProductService
from services.knowledge_fs.remote_registry import get_knowledge_fs_lifecycle_remote
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.fixture(autouse=True)
def enabled_knowledge_fs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing binding synchronization cases exercise an enabled deployment."""
    apply_config_overrides(monkeypatch, KNOWLEDGE_FS_ENABLED=True, KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True)


@dataclass
class _RecordingAppBindings:
    calls: list[dict[str, object]] = field(default_factory=list)

    def authorize_bindings(self, *, control_space_ids: list[str], **_kwargs: object) -> list[str]:
        return control_space_ids

    def stage_authorized_bindings(self, **kwargs: object) -> list[object]:
        self.calls.append(kwargs)
        return []


@dataclass
class _Runtime:
    app_bindings: _RecordingAppBindings | KnowledgeFSAppBindingManagementService
    binding_store: _RecordingAppBindings | SQLAlchemyAppBindings


class _FlushRecordingSession(Session):
    def __init__(self) -> None:
        super().__init__()
        self.flush_count = 0

    @override
    def flush(self, objects: Sequence[object] | None = None) -> None:
        self.flush_count += 1
        super().flush(objects)


def _app() -> App:
    return App(id="app-1", tenant_id="tenant-1")


def _workflow(*space_groups: list[str]) -> Workflow:
    return Workflow(
        created_by="account-1",
        graph=json.dumps(
            {
                "nodes": [
                    {
                        "data": {
                            "control_space_ids": spaces,
                            "query_variable_selector": ["start", "query"],
                            "title": "KnowledgeFS Retrieval",
                            "type": "knowledge-retrieval-v2",
                        }
                    }
                    for spaces in space_groups
                ]
            }
        ),
    )


def test_extracts_deduplicated_control_spaces_in_graph_order() -> None:
    workflow = _workflow(["space-a", "space-b"], ["space-b", "space-c"])

    assert handler.get_control_space_ids_from_workflow(workflow) == (
        "space-a",
        "space-b",
        "space-c",
    )


def test_missing_space_validation_preserves_requested_order(sqlite_session: Session) -> None:
    active_space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="account-1",
        provisioning_key="provision-b",
        knowledge_space_id="knowledge-space-b",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    active_space.id = "space-b"
    sqlite_session.add(active_space)
    sqlite_session.flush()
    workflow = _workflow(["space-a", "space-b", "space-c"])

    assert missing_control_space_ids(
        session=sqlite_session,
        tenant_id="tenant-1",
        graph=workflow.graph_dict,
    ) == ("space-a", "space-c")


def test_publish_handler_exactly_syncs_workflow_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    bindings = _RecordingAppBindings()
    monkeypatch.setattr(handler, "get_knowledge_fs_runtime", lambda _session_maker: _Runtime(bindings, bindings))
    workflow = _workflow(["space-a", "space-b"])
    publish_session = Session()

    handler.handle(_app(), published_workflow=workflow, session=publish_session)

    assert bindings.calls == [
        {
            "tenant_id": "tenant-1",
            "actor_account_id": "account-1",
            "app_id": "app-1",
            "control_space_ids": ["space-a", "space-b"],
            "session": publish_session,
            "caller_kind": KnowledgeFSAppSpaceJoinType.WORKFLOW,
        }
    ]


def test_publish_union_includes_modern_agent_and_uses_the_publish_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    bindings = _RecordingAppBindings()
    monkeypatch.setattr(handler, "get_knowledge_fs_runtime", lambda _: _Runtime(bindings, bindings))
    publish_session = _FlushRecordingSession()

    def frozen_spaces(**kwargs: object) -> tuple[str, ...]:
        assert publish_session.flush_count == 1
        assert kwargs["session"] is publish_session
        return ("space-b", "space-c")

    monkeypatch.setattr(handler, "collect_workflow_agent_knowledge_space_ids", frozen_spaces)
    workflow = _workflow(["space-a", "space-b"])
    graph = workflow.graph_dict
    graph["nodes"].append({"data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}})
    workflow.graph = json.dumps(graph)
    handler.handle(_app(), published_workflow=workflow, session=publish_session)
    assert len(bindings.calls) == 1
    assert bindings.calls[0]["control_space_ids"] == ["space-a", "space-b", "space-c"]
    assert bindings.calls[0]["session"] is publish_session


def _real_app_bindings(session_maker: sessionmaker[Session]) -> _Runtime:
    cutover = KnowledgeFSWorkspaceCutoverService(
        session_maker,
        remote_factory=get_knowledge_fs_lifecycle_remote,
    )
    initializer = KnowledgeFSWorkspaceGreenfieldInitializer(session_maker, cutover=cutover)
    cutover_gate = SQLKnowledgeFSWorkspaceRuntimeGate(session_maker, initializer=initializer)
    product = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(session_maker),
        batch_capabilities=KnowledgeFSBatchCapabilityBroker(
            SQLAlchemyKnowledgeFSAuthorization(session_maker), cutover_gate=cutover_gate, issuer=None
        ),
        cutover_gate=cutover_gate,
        remote=UnavailableKnowledgeFSProductRemote(),
        rbac=DifyKnowledgeFSProductRBACPort(),
    )
    store = SQLAlchemyAppBindings(
        session_maker, apps=SQLKnowledgeFSAppCatalog(), revocations=KnowledgeFSRevocationCommandProducer()
    )
    return _Runtime(KnowledgeFSAppBindingManagementService(store, product=product), store)


def test_publish_without_control_spaces_or_workflow_binding_skips_sync(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handler, "get_knowledge_fs_runtime", lambda _: _real_app_bindings(sqlite_session_factory))

    # _app() is not persisted in sqlite_session, so staging a binding would fail app eligibility.
    handler.handle(_app(), published_workflow=_workflow(), session=sqlite_session)

    assert sqlite_session.scalars(select(AppKnowledgeFSSpaceJoin)).all() == []


def test_publish_without_control_spaces_syncs_an_empty_set_when_a_workflow_binding_exists(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = App(
        id="app-1",
        tenant_id="tenant-1",
        name="Published Workflow App",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
    )
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="account-1",
        provisioning_key="provision-a",
        knowledge_space_id="knowledge-space-a",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    space.id = "space-a"
    revision = KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id="space-a")
    binding = AppKnowledgeFSSpaceJoin(
        tenant_id="tenant-1",
        control_space_id="space-a",
        app_id="app-1",
        join_type=KnowledgeFSAppSpaceJoinType.WORKFLOW,
        created_by_account_id="account-1",
    )
    sqlite_session.add_all([app, space, revision, binding])
    # Flushed but not committed: only a lookup and sync through the publish session can see and revoke this binding.
    sqlite_session.flush()
    monkeypatch.setattr(handler, "get_knowledge_fs_runtime", lambda _: _real_app_bindings(sqlite_session_factory))

    handler.handle(app, published_workflow=_workflow(), session=sqlite_session)

    assert binding.status is KnowledgeFSAppSpaceJoinStatus.REVOKED
    assert binding.revoked_by_account_id == "account-1"
    assert revision.external_access_epoch == 1
