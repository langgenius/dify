"""CI-only PostgreSQL schedules for shared Agent edits and publication.

These tests use independent database sessions and CRDT peers. They intentionally
live with container integration tests: SQLite does not implement FOR UPDATE.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from models.agent import Agent, AgentConfigDraft, AgentConfigDraftType, AgentConfigSnapshot, AgentScope, AgentSource
from models.agent_config_entities import AgentSoulConfig
from models.model import App, AppMode
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_collaboration_repository import AgentCollaborationRepository
from services.agent.app_composer_store import AgentPublication, AgentPublicationChangedError
from services.agent.collaboration_document import decode, encode
from services.agent.collaboration_service import AgentCollaborationCheckpoint
from services.enterprise.rbac_service import RBACService


def test_two_clients_merge_while_publish_serializes_on_shared_agent(
    db_session_with_containers: Session,
    flask_app_with_containers: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two simultaneous writes survive; a racing publish contains exactly one serialized prefix."""
    tenant_id, agent_id, account_id, app_id, snapshot_id = (str(uuid4()) for _ in range(5))
    session = db_session_with_containers
    soul = AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": "Hello"},
            "model": {"plugin_id": "test/model", "model_provider": "test/model/provider", "model": "small"},
        }
    )
    session.add_all(
        [
            App(id=app_id, tenant_id=tenant_id, name="Concurrent Agent", mode=AppMode.AGENT),
            Agent(
                id=agent_id,
                tenant_id=tenant_id,
                app_id=app_id,
                name="Concurrent Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                active_config_snapshot_id=snapshot_id,
            ),
            AgentConfigSnapshot(
                id=snapshot_id, tenant_id=tenant_id, agent_id=agent_id, version=1, config_snapshot=soul
            ),
            AgentConfigDraft(
                tenant_id=tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DRAFT,
                base_snapshot_id=snapshot_id,
                config_snapshot=soul,
            ),
        ]
    )
    session.commit()
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    repository = AgentCollaborationRepository(session_factory=factory, authorize_knowledge=MagicMock())
    apps = AgentAppRepository(
        session_factory=factory, stage_evaluation_cleanup=MagicMock(), stage_publication_bindings=MagicMock()
    )
    monkeypatch.setattr(RBACService.CheckAccess, "check", lambda *_args, **_kwargs: True)
    initial = repository.synchronize(tenant_id, account_id, agent_id, None)
    alice, bob = decode(initial["snapshot"]), decode(initial["snapshot"])
    alice.get_text("prompt").insert(0, "Alice ")
    bob.get_map("config").insert("/config_note", '"Bob"')
    ready = Barrier(2)

    def edit(update: str) -> AgentCollaborationCheckpoint:
        with flask_app_with_containers.app_context():
            ready.wait(timeout=10)
            return repository.synchronize(tenant_id, account_id, agent_id, update)

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(edit, encode(doc)) for doc in (alice, bob)]
        for future in futures:
            assert future.result(timeout=30)["state"]["agent_soul"]
    merged = repository.synchronize(tenant_id, account_id, agent_id, None)
    assert merged["state"]["agent_soul"]["prompt"]["system_prompt"] == "Alice Hello"
    assert merged["state"]["agent_soul"]["config_note"] == "Bob"
    late_editor = decode(merged["snapshot"])
    late_editor.get_text("prompt").insert(11, " late")
    ready = Barrier(2)

    def publish() -> AgentPublication | None:
        with flask_app_with_containers.app_context():
            ready.wait(timeout=10)
            source = apps.prepare_publication(tenant_id=tenant_id, agent_id=agent_id)
            try:
                return apps.publish_composer(
                    tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, source=source, version_note=None
                )
            except AgentPublicationChangedError:
                # Publication rejects a draft modified during detached validation.
                return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        edit_future = workers.submit(edit, encode(late_editor))
        publish_future = workers.submit(publish)
        edit_future.result(timeout=30)
        publication = publish_future.result(timeout=30)
    if publication is None:
        final = repository.synchronize(tenant_id, account_id, agent_id, None)["state"]
        assert final["agent"]["active_config_snapshot_id"] == snapshot_id
        assert final["agent_soul"]["prompt"]["system_prompt"] == "Alice Hello late"
        assert final["active_config_is_published"] is False
        return
    with factory() as reader:
        published = reader.get(AgentConfigSnapshot, publication.active_config_snapshot_id)
        assert published is not None
        published_prompt = published.config_snapshot_dict["prompt"]["system_prompt"]
        assert published_prompt in {"Alice Hello", "Alice Hello late"}
    final = repository.synchronize(tenant_id, account_id, agent_id, None)["state"]
    assert final["agent_soul"]["prompt"]["system_prompt"] == "Alice Hello late"
    assert final["agent_soul"]["config_note"] == "Bob"
    assert final["active_config_is_published"] is (published_prompt == "Alice Hello late")
