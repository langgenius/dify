import json
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import JsonValue, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from core.agent.workspace import AgentWorkspaceBindingGenerationMismatchError, AgentWorkspaceNotFoundError
from core.app.apps.agent_app import session_store
from core.app.apps.agent_app.session_store import AgentAppSessionScope, AgentAppWorkspaceStore
from core.workflow.file_reference import build_file_reference
from models.agent import (
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.enums import ConversationFromSource
from models.model import App, AppMode, Conversation
from models.tools import ToolFile
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from services.agent.workspace_service import AgentWorkspaceService
from services.errors.file import UploadFileReferenceNotFoundError
from tests.helpers.unit.model_factories import make_upload_file


def _scope(
    *,
    kind: AgentConfigVersionKind = AgentConfigVersionKind.SNAPSHOT,
    build_draft_id: str | None = None,
    home_snapshot_id: str | None = "home-1",
) -> AgentAppSessionScope:
    return AgentAppSessionScope(
        tenant_id="tenant-1",
        app_id="app-1",
        conversation_id="conversation-1",
        agent_id="agent-1",
        agent_config_snapshot_id="config-1",
        home_snapshot_id=home_snapshot_id,
        agent_config_version_kind=kind,
        build_draft_id=build_draft_id,
    )


def _binding() -> AgentWorkspaceBinding:
    return AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workspace_id="workspace-1",
        backend_binding_ref="backend-binding-1",
        agent_id="agent-1",
        agent_config_version_id="config-1",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        base_home_snapshot_id="home-1",
        session_snapshot=None,
        pending_form_id=None,
        pending_tool_call_id=None,
    )


def _persist_conversation(session: Session, *, binding_id: str | None = None) -> Conversation:
    app = App(
        id="app-1",
        tenant_id="tenant-1",
        name="Agent App",
        description="",
        mode=AppMode.AGENT_CHAT,
        icon_type=None,
        icon=None,
        icon_background=None,
        app_model_config_id=None,
        workflow_id=None,
        enable_site=True,
        enable_api=True,
        max_active_requests=None,
        created_by=None,
    )
    conversation = Conversation(
        id="conversation-1",
        app_id=app.id,
        app_model_config_id=None,
        agent_workspace_binding_id=binding_id,
        model_provider=None,
        override_model_configs=None,
        model_id=None,
        mode=AppMode.AGENT_CHAT,
        name="Agent conversation",
        summary=None,
        _inputs={},
        introduction="",
        system_instruction="",
        invoke_from=None,
        from_source=ConversationFromSource.API,
        from_end_user_id="user-1",
        from_account_id=None,
        read_at=None,
        read_account_id=None,
    )
    session.add_all([app, conversation])
    session.commit()
    return conversation


def test_scope_selects_conversation_or_build_draft_workspace_owner() -> None:
    assert _scope().workspace_owner.owner_type is AgentWorkspaceOwnerType.CONVERSATION
    build_owner = _scope(
        kind=AgentConfigVersionKind.BUILD_DRAFT,
        build_draft_id="build-draft-1",
    ).workspace_owner
    assert build_owner.owner_type is AgentWorkspaceOwnerType.BUILD_DRAFT
    assert build_owner.owner_id == "build-draft-1"


@pytest.mark.parametrize("home_snapshot_id", ["home-1", None])
def test_load_or_create_persists_new_binding_on_caller(
    monkeypatch: pytest.MonkeyPatch,
    home_snapshot_id: str | None,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Commit the caller's pointer and its participant together with the configured base Home."""
    _persist_conversation(sqlite_session)
    scope = _scope(home_snapshot_id=home_snapshot_id)
    if home_snapshot_id is not None:
        sqlite_session.add(
            AgentHomeSnapshot(
                id=home_snapshot_id,
                tenant_id=scope.tenant_id,
                agent_id=scope.agent_id,
                snapshot_ref="backend-home-1",
            )
        )
        sqlite_session.commit()
    requests: list[CreateExecutionBindingRequest] = []

    def allocate(request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        requests.append(request)
        return CreateExecutionBindingResponse(binding_ref="backend-binding-1", workspace_ref="backend-workspace-1")

    monkeypatch.setattr(session_store, "allocate_execution_binding", allocate)

    stored = AgentAppWorkspaceStore().load_or_create(scope)

    (request,) = requests
    assert stored.binding_id == request.binding_id
    assert stored.workspace_id == request.workspace_id
    assert stored.backend_binding_ref == "backend-binding-1"
    assert request.home_snapshot_ref == ("backend-home-1" if home_snapshot_id is not None else None)
    with sqlite_session_factory() as observer:
        caller = observer.get_one(Conversation, scope.conversation_id)
        workspace = observer.get_one(AgentWorkspace, stored.workspace_id)
        binding = observer.get_one(AgentWorkspaceBinding, stored.binding_id)
        assert caller.agent_workspace_binding_id == binding.id
        assert (workspace.tenant_id, workspace.app_id) == (scope.tenant_id, scope.app_id)
        assert (workspace.owner_type, workspace.owner_id) == (AgentWorkspaceOwnerType.CONVERSATION, caller.id)
        assert (binding.workspace_id, binding.agent_id) == (workspace.id, scope.agent_id)
        assert binding.base_home_snapshot_id == home_snapshot_id


def test_load_or_create_uses_exact_caller_binding(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    """Use the stored participant when the caller's Workspace has another binding."""
    _persist_conversation(sqlite_session, binding_id="binding-1")
    binding = _binding()
    workspace = AgentWorkspace(
        id=binding.workspace_id,
        tenant_id=binding.tenant_id,
        app_id=binding.app_id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id="conversation-1",
        owner_scope_key="root",
        backend_workspace_ref="backend-workspace-1",
    )
    decoy = _binding()
    decoy.id = "other-binding"
    decoy.backend_binding_ref = "other-backend-binding"
    sqlite_session.add_all([workspace, decoy, binding])
    sqlite_session.commit()

    create = MagicMock()
    store = AgentAppWorkspaceStore()
    monkeypatch.setattr(AgentWorkspaceService, "create_binding", create)

    stored = store.load_or_create(_scope())

    assert stored.binding_id == "binding-1"
    assert stored.backend_binding_ref == "backend-binding-1"
    create.assert_not_called()


def test_normal_conversation_pointer_does_not_create_replacement_binding(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    """An unavailable participant raises before making a replacement binding."""
    caller = _persist_conversation(sqlite_session, binding_id="unavailable-binding")
    create = MagicMock()
    store = AgentAppWorkspaceStore()
    monkeypatch.setattr(AgentWorkspaceService, "create_binding", create)

    with pytest.raises(AgentWorkspaceNotFoundError, match="Caller participant Binding is unavailable"):
        store.load_or_create(_scope())

    sqlite_session.refresh(caller)
    assert caller.agent_workspace_binding_id == "unavailable-binding"
    create.assert_not_called()


def test_shared_draft_home_change_preserves_existing_preview_session(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    _persist_conversation(sqlite_session, binding_id="binding-1")
    binding = _binding()
    binding.agent_config_version_kind = AgentConfigVersionKind.DRAFT
    binding.session_snapshot = SessionSnapshot(layers={}).model_dump_json()
    monkeypatch.setattr(session_store.AgentWorkspaceRepository, "get_active_binding", MagicMock(return_value=binding))
    create = MagicMock()
    monkeypatch.setattr(AgentWorkspaceService, "create_binding", create)

    stored = AgentAppWorkspaceStore().load_or_create(
        _scope(kind=AgentConfigVersionKind.DRAFT, home_snapshot_id="another-editors-home")
    )

    assert stored.binding_id == "binding-1"
    assert stored.workspace_id == "workspace-1"
    assert stored.session_snapshot == SessionSnapshot(layers={})
    assert binding.base_home_snapshot_id == "home-1"
    create.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "config_id"),
    [(AgentConfigVersionKind.SNAPSHOT, "config-1"), (AgentConfigVersionKind.DRAFT, "other-config")],
)
def test_preview_reuse_still_rejects_other_config_or_published_home(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    kind: AgentConfigVersionKind,
    config_id: str,
) -> None:
    _persist_conversation(sqlite_session, binding_id="binding-1")
    binding = _binding()
    binding.agent_config_version_kind = kind
    binding.agent_config_version_id = config_id
    monkeypatch.setattr(session_store.AgentWorkspaceRepository, "get_active_binding", MagicMock(return_value=binding))

    with pytest.raises(AgentWorkspaceBindingGenerationMismatchError):
        AgentAppWorkspaceStore().load_or_create(_scope(kind=kind, home_snapshot_id="changed-home"))


def test_save_snapshot_targets_binding(sqlite_session: Session) -> None:
    binding = _binding()
    upload = make_upload_file(tenant_id=binding.tenant_id)
    sqlite_session.add_all([binding, upload])
    sqlite_session.commit()
    snapshot = SessionSnapshot(layers={"history": {"file": build_file_reference(record_id=upload.id)}})

    AgentAppWorkspaceStore().save_active_snapshot(scope=_scope(), binding_id=binding.id, snapshot=snapshot)

    sqlite_session.refresh(binding)
    assert binding.session_snapshot == snapshot.model_dump_json()


@pytest.mark.parametrize(
    ("binding_tenant_id", "status"),
    [
        pytest.param("tenant-2", AgentWorkingResourceStatus.ACTIVE, id="foreign-tenant"),
        pytest.param("tenant-1", AgentWorkingResourceStatus.RETIRED, id="retired"),
    ],
)
def test_save_snapshot_rejects_unavailable_binding(
    sqlite_session: Session, binding_tenant_id: str, status: AgentWorkingResourceStatus
) -> None:
    binding = _binding()
    binding.tenant_id = binding_tenant_id
    binding.status = status
    sqlite_session.add(binding)
    sqlite_session.commit()

    with pytest.raises(AgentWorkspaceNotFoundError, match="ACTIVE Binding is unavailable"):
        AgentAppWorkspaceStore().save_active_snapshot(
            scope=_scope(), binding_id=binding.id, snapshot=SessionSnapshot(layers={})
        )

    sqlite_session.refresh(binding)
    assert binding.session_snapshot is None


def test_save_snapshot_rejects_foreign_upload_reference(sqlite_session: Session) -> None:
    binding = _binding()
    previous = SessionSnapshot(layers={"history": {"turn": 1}}).model_dump_json()
    binding.session_snapshot = previous
    upload = make_upload_file(tenant_id="tenant-2")
    sqlite_session.add_all([binding, upload])
    sqlite_session.commit()
    snapshot = SessionSnapshot(layers={"history": {"file": build_file_reference(record_id=upload.id)}})

    with pytest.raises(UploadFileReferenceNotFoundError):
        AgentAppWorkspaceStore().save_active_snapshot(scope=_scope(), binding_id=binding.id, snapshot=snapshot)

    sqlite_session.refresh(binding)
    assert binding.session_snapshot == previous


def test_snapshot_keeps_known_tool_locators_and_validates_typed_uploads(sqlite_session: Session) -> None:
    binding = _binding()
    tool = ToolFile(
        tenant_id=binding.tenant_id,
        user_id=str(uuid4()),
        conversation_id=None,
        file_key="staged-call-output",
        mimetype="text/plain",
        name="output.txt",
        size=4,
    )
    sqlite_session.add_all([binding, tool])
    sqlite_session.commit()
    opaque = build_file_reference(record_id=tool.id)
    stored = SessionSnapshot(layers={"history": {"shell": f"Uploaded {opaque}"}})
    AgentAppWorkspaceStore().save_active_snapshot(scope=_scope(), binding_id=binding.id, snapshot=stored)
    sqlite_session.refresh(binding)
    assert binding.session_snapshot == stored.model_dump_json()

    typed_as_upload = SessionSnapshot(layers={"history": {"transfer_method": "local_file", "reference": opaque}})
    with pytest.raises(UploadFileReferenceNotFoundError):
        AgentAppWorkspaceStore().save_active_snapshot(scope=_scope(), binding_id=binding.id, snapshot=typed_as_upload)


def test_dropped_or_invalid_snapshot_slots_cannot_exempt_a_new_upload(sqlite_session: Session) -> None:
    binding = _binding()
    foreign = make_upload_file(tenant_id="tenant-2")
    sqlite_session.add_all([binding, foreign])
    sqlite_session.commit()
    history: dict[str, JsonValue] = {"file_kind": "upload_file", "file_id": foreign.id}
    current = SessionSnapshot(layers={"history": history})
    for previous in (
        {"schema_version": 1, "layers": [{"name": "history", "lifecycle_state": "closed", "runtime_state": history}]},
        {"schema_version": 3, "layers": {"history": history}},
    ):
        binding.session_snapshot = json.dumps(previous)
        sqlite_session.commit()
        with pytest.raises(UploadFileReferenceNotFoundError):
            AgentAppWorkspaceStore().save_active_snapshot(scope=_scope(), binding_id=binding.id, snapshot=current)
        sqlite_session.refresh(binding)
        assert binding.session_snapshot == json.dumps(previous)


def test_invalid_current_snapshot_cannot_replace_saved_state(sqlite_session: Session) -> None:
    binding = _binding()
    previous = SessionSnapshot(layers={"history": {"turn": 2}}).model_dump_json()
    binding.session_snapshot = previous
    sqlite_session.add(binding)
    sqlite_session.commit()
    with pytest.raises(ValidationError):
        AgentWorkspaceRepository(session=sqlite_session).save_binding_session_snapshot(
            tenant_id=binding.tenant_id,
            binding_id=binding.id,
            session_snapshot='{"schema_version":2,"layers":"broken"}',
        )
    assert binding.session_snapshot == previous
