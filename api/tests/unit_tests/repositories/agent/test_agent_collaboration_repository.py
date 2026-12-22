"""Exercise durable shared drafts through independent Loro clients and SQL sessions.

SQLite verifies transaction outcomes here; PostgreSQL's row-lock scheduling is
covered separately by the locking query contract, not claimed as a live DB race.
"""

import base64
from dataclasses import dataclass
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from loro import ExportMode, LoroDoc
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.agent import _register_shared_draft_events
from extensions.ext_socketio import sio
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentScope,
    AgentSource,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import AppMode, Conversation
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_collaboration_repository import AgentCollaborationRepository
from repositories.agent.agent_debug_conversations import stage_agent_preview_rotation
from services.agent.app_composer_store import AgentComposerSharedDraftError
from services.agent.build_session_store import AgentBuildHomeSnapshot, AgentBuildSharedDraftChangedError
from services.agent.collaboration_document import decode, encode, materialize, synchronize
from services.agent.collaboration_service import AgentCollaborationCheckpoint, AgentCollaborationInvalidUpdateError
from services.enterprise.rbac_service import RBACService
from tests.helpers.unit.model_factories import make_app


@dataclass(frozen=True)
class SharedDraft:
    tenant_id: str
    agent_id: str
    account_id: str
    draft_id: str
    repository: AgentCollaborationRepository
    apps: AgentAppRepository


@pytest.fixture
def shared_draft(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> SharedDraft:
    tenant_id, agent_id, account_id, app_id, snapshot_id = (str(uuid4()) for _ in range(5))
    soul = AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": "Hello"},
            "model": {"plugin_id": "test/model", "model_provider": "test/model/provider", "model": "small"},
        }
    )
    agent = Agent(
        id=agent_id,
        tenant_id=tenant_id,
        app_id=app_id,
        name="Shared Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        active_config_snapshot_id=snapshot_id,
    )
    snapshot = AgentConfigSnapshot(
        id=snapshot_id, tenant_id=tenant_id, agent_id=agent_id, version=1, config_snapshot=soul
    )
    draft = AgentConfigDraft(
        tenant_id=tenant_id,
        agent_id=agent_id,
        draft_type=AgentConfigDraftType.DRAFT,
        base_snapshot_id=snapshot_id,
        config_snapshot=soul,
    )
    sqlite_session.add_all([agent, snapshot, draft, make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.AGENT)])
    sqlite_session.commit()
    monkeypatch.setattr(RBACService.CheckAccess, "check", lambda *_args, **_kwargs: True)
    return SharedDraft(
        tenant_id,
        agent_id,
        account_id,
        draft.id,
        AgentCollaborationRepository(session_factory=sqlite_session_factory, authorize_knowledge=MagicMock()),
        AgentAppRepository(
            session_factory=sqlite_session_factory,
            stage_evaluation_cleanup=MagicMock(),
            stage_publication_bindings=MagicMock(),
        ),
    )


def checkpoint(target: SharedDraft) -> AgentCollaborationCheckpoint:
    """Load a committed checkpoint using the editor's admitted owner identifiers."""
    return target.repository.synchronize(target.tenant_id, target.account_id, target.agent_id, None)


def submit(target: SharedDraft, doc: LoroDoc) -> AgentCollaborationCheckpoint:
    """Send a complete client operation history, as a reconnect retry does."""
    return target.repository.synchronize(target.tenant_id, target.account_id, target.agent_id, encode(doc))


def test_two_clients_merge_and_legacy_whole_draft_cannot_overwrite(shared_draft: SharedDraft) -> None:
    initial = checkpoint(shared_draft)
    alice = decode(initial["snapshot"])
    bob = decode(initial["snapshot"])
    alice.get_text("prompt").insert(0, "Alice ")
    bob.get_map("config").insert("/config_note", '"Bob configuration"')
    submit(shared_draft, alice)
    merged = submit(shared_draft, bob)

    assert merged["state"]["agent_soul"]["prompt"]["system_prompt"] == "Alice Hello"
    assert merged["state"]["agent_soul"]["config_note"] == "Bob configuration"
    assert checkpoint(shared_draft)["state"] == merged["state"]
    with pytest.raises(AgentComposerSharedDraftError):
        shared_draft.apps.save_composer(
            tenant_id=shared_draft.tenant_id,
            agent_id=shared_draft.agent_id,
            account_id=shared_draft.account_id,
            soul=AgentSoulConfig.model_validate(initial["state"]["agent_soul"]),
        )
    assert checkpoint(shared_draft)["state"]["agent_soul"] == merged["state"]["agent_soul"]


def test_missing_dependencies_are_not_acknowledged_or_persisted(shared_draft: SharedDraft) -> None:
    initial = checkpoint(shared_draft)
    editor = decode(initial["snapshot"])
    editor.get_text("prompt").insert(5, " first")
    editor.commit()
    before_second = editor.oplog_vv
    editor.get_text("prompt").insert(11, " second")
    editor.commit()
    incomplete = base64.b64encode(editor.export(ExportMode.Updates(before_second))).decode()

    with pytest.raises(AgentCollaborationInvalidUpdateError):
        shared_draft.repository.synchronize(
            shared_draft.tenant_id, shared_draft.account_id, shared_draft.agent_id, incomplete
        )
    assert checkpoint(shared_draft)["state"]["agent_soul"]["prompt"]["system_prompt"] == "Hello"
    assert submit(shared_draft, editor)["state"]["agent_soul"]["prompt"]["system_prompt"] == "Hello first second"


@pytest.mark.parametrize("invalid_root", [False, True], ids=["prototype-path", "unknown-root"])
def test_untrusted_crdt_paths_and_roots_roll_back(shared_draft: SharedDraft, invalid_root: bool) -> None:
    initial = checkpoint(shared_draft)
    editor = decode(initial["snapshot"])
    if invalid_root:
        editor.get_map("not-agent-config").insert("sneaky", True)
    else:
        editor.get_map("config").insert("/__proto__/polluted", '"bad"')

    with pytest.raises(AgentCollaborationInvalidUpdateError):
        submit(shared_draft, editor)
    assert checkpoint(shared_draft)["state"]["agent_soul"] == initial["state"]["agent_soul"]


def test_concurrent_model_clear_and_selection_remain_a_valid_atomic_register(shared_draft: SharedDraft) -> None:
    initial = checkpoint(shared_draft)
    alice, bob = decode(initial["snapshot"]), decode(initial["snapshot"])
    alice.get_map("config").insert("/model", "null")
    bob_soul = materialize(bob)
    bob_soul["model"]["model"] = "large"
    synchronize(bob, bob_soul)

    submit(shared_draft, alice)
    final = submit(shared_draft, bob)["state"]["agent_soul"]

    assert final["model"] is None or final["model"]["model"] == "large"


def test_server_specific_edit_survives_an_offline_client_retry(
    shared_draft: SharedDraft, sqlite_session: Session
) -> None:
    offline = decode(checkpoint(shared_draft)["snapshot"])
    draft = sqlite_session.get_one(AgentConfigDraft, shared_draft.draft_id)
    soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
    soul.config_note = "server file command"
    draft.config_snapshot = soul
    sqlite_session.commit()
    offline.get_text("prompt").insert(5, " offline")

    merged = submit(shared_draft, offline)

    assert merged["state"]["agent_soul"]["config_note"] == "server file command"
    assert merged["state"]["agent_soul"]["prompt"]["system_prompt"] == "Hello offline"


def test_publish_uses_only_committed_merged_edits_and_edit_after_publish_stays_draft(
    shared_draft: SharedDraft, sqlite_session_factory: sessionmaker[Session]
) -> None:
    initial = checkpoint(shared_draft)
    alice = decode(initial["snapshot"])
    bob = decode(initial["snapshot"])
    alice.get_text("prompt").insert(0, "received ")
    bob.get_text("prompt").insert(5, " unsent")
    submit(shared_draft, alice)
    source = shared_draft.apps.prepare_publication(tenant_id=shared_draft.tenant_id, agent_id=shared_draft.agent_id)
    published = shared_draft.apps.publish_composer(
        tenant_id=shared_draft.tenant_id,
        agent_id=shared_draft.agent_id,
        account_id=shared_draft.account_id,
        source=source,
        version_note=None,
    )
    with sqlite_session_factory() as reader:
        snapshot = reader.get_one(AgentConfigSnapshot, published.active_config_snapshot_id)
        assert snapshot.config_snapshot_dict["prompt"]["system_prompt"] == "received Hello"
    after_publish = submit(shared_draft, bob)
    assert after_publish["state"]["agent_soul"]["prompt"]["system_prompt"] == "received Hello unsent"
    assert after_publish["state"]["active_config_is_published"] is False


def test_build_conflict_keeps_result_and_shared_draft(shared_draft: SharedDraft, sqlite_session: Session) -> None:
    initial = checkpoint(shared_draft)
    checked_out = shared_draft.apps.checkout_build_draft(
        force=False,
        tenant_id=shared_draft.tenant_id,
        agent_id=shared_draft.agent_id,
        account_id=shared_draft.account_id,
    )
    build = sqlite_session.get_one(AgentConfigDraft, checked_out.draft.summary.id)
    built = AgentSoulConfig.model_validate(build.config_snapshot_dict)
    built.config_note = "retained generated result"
    build.config_snapshot = built
    sqlite_session.commit()
    source = shared_draft.apps.prepare_build_apply(
        tenant_id=shared_draft.tenant_id, agent_id=shared_draft.agent_id, account_id=shared_draft.account_id
    )
    collaborator = decode(initial["snapshot"])
    collaborator.get_text("prompt").insert(0, "another editor ")
    submit(shared_draft, collaborator)

    with pytest.raises(AgentBuildSharedDraftChangedError):
        shared_draft.apps.prepare_build_apply(
            tenant_id=shared_draft.tenant_id, agent_id=shared_draft.agent_id, account_id=shared_draft.account_id
        )
    with pytest.raises(AgentBuildSharedDraftChangedError):
        shared_draft.apps.commit_build_apply(
            source=source,
            snapshot=None,
            tenant_id=shared_draft.tenant_id,
            agent_id=shared_draft.agent_id,
            account_id=shared_draft.account_id,
        )
    sqlite_session.expire_all()
    retained = sqlite_session.get_one(AgentConfigDraft, build.id)
    assert retained.config_snapshot_dict["config_note"] == "retained generated result"
    sqlite_session.rollback()
    assert checkpoint(shared_draft)["state"]["agent_soul"]["prompt"]["system_prompt"] == "another editor Hello"


def test_build_apply_only_retires_applying_editors_preview_binding(
    shared_draft: SharedDraft, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Applying Build changes the shared Home but preserves the other editor's exact Preview binding."""
    checkpoint(shared_draft)
    tenant_id, agent_id, account_id = shared_draft.tenant_id, shared_draft.agent_id, shared_draft.account_id
    checkout = shared_draft.apps.checkout_build_draft(
        tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, force=False
    )
    with sqlite_session_factory.begin() as session:
        app_id = session.get_one(Agent, agent_id).app_id
        assert app_id is not None
        build = session.get_one(AgentConfigDraft, checkout.draft.summary.id)

        def bind(
            owner_type: AgentWorkspaceOwnerType, owner_id: str, kind: AgentConfigVersionKind, config_id: str
        ) -> str:
            """Persist one active, owner-scoped binding and return its ID."""
            workspace = AgentWorkspace(
                tenant_id=tenant_id,
                app_id=app_id,
                owner_type=owner_type,
                owner_id=owner_id,
                owner_scope_key="root",
                backend_workspace_ref=str(uuid4()),
            )
            binding = AgentWorkspaceBinding(
                tenant_id=tenant_id,
                app_id=app_id,
                workspace_id=workspace.id,
                agent_id=agent_id,
                agent_config_version_id=config_id,
                agent_config_version_kind=kind,
                backend_binding_ref=str(uuid4()),
            )
            session.add_all([workspace, binding])
            return binding.id

        def preview(editor_id: str) -> tuple[str, str]:
            """Populate the editor's Preview mapping and return its conversation and binding IDs."""
            conversation_id, _ = stage_agent_preview_rotation(
                session, tenant_id=tenant_id, agent_id=agent_id, app_id=app_id, account_id=editor_id
            )
            binding_id = bind(
                AgentWorkspaceOwnerType.CONVERSATION,
                conversation_id,
                AgentConfigVersionKind.DRAFT,
                shared_draft.draft_id,
            )
            session.get_one(Conversation, conversation_id).agent_workspace_binding_id = binding_id
            return conversation_id, binding_id

        build_binding = bind(
            AgentWorkspaceOwnerType.BUILD_DRAFT, build.id, AgentConfigVersionKind.BUILD_DRAFT, build.id
        )
        build.agent_workspace_binding_id = build_binding
        own_id, own_binding = preview(account_id)
        other_id, other_binding = preview(str(uuid4()))

    source = shared_draft.apps.prepare_build_apply(tenant_id=tenant_id, agent_id=agent_id, account_id=account_id)
    home = AgentBuildHomeSnapshot(str(uuid4()), "applied-home")
    result = shared_draft.apps.commit_build_apply(
        tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, source=source, snapshot=home
    )
    assert result.retired_binding_ids == (own_binding, build_binding)
    with sqlite_session_factory() as session:
        assert session.get_one(AgentConfigDraft, shared_draft.draft_id).home_snapshot_id == home.id
        assert session.get_one(Conversation, own_id).agent_workspace_binding_id is None
        assert session.get_one(Conversation, other_id).agent_workspace_binding_id == other_binding


def test_server_mutations_broadcast_after_commit_and_rollback_is_silent(
    shared_draft: SharedDraft, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint(shared_draft)
    _register_shared_draft_events(sqlite_session_factory)
    _register_shared_draft_events(sqlite_session_factory)
    emit = MagicMock()
    monkeypatch.setattr(sio, "emit", emit)
    with sqlite_session_factory() as writer:
        draft = writer.get_one(AgentConfigDraft, shared_draft.draft_id)
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        soul.config_note = "server command"
        draft.config_snapshot = soul
        writer.flush()
        emit.assert_not_called()
        writer.commit()
        emit.assert_called_once()
        name, payload = emit.call_args.args
        assert name == "agent_update"
        assert materialize(decode(payload["snapshot"]))["config_note"] == "server command"
        assert payload["state"]["agent_soul"]["config_note"] == "server command"
        emit.reset_mock()
        soul.config_note = "rolled back"
        draft.config_snapshot = soul.model_copy(deep=True)
        writer.flush()
        writer.rollback()
        writer.commit()
        emit.assert_not_called()
