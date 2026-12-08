"""Verify Agent Call file ownership and publication against actual SQL rows."""

from dataclasses import dataclass, field, replace
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import build_file_reference
from libs.datetime_utils import naive_utc_now
from models.external_agent import ExternalAgentInvocation
from models.tools import ToolFile
from repositories.agent_calls.files import AgentCallFileRepository
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchInput,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.files import CallFile, CallFileError, RunFileOwner
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.model_factories import make_upload_file


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Policy:
    revision_id: str = field(default_factory=_id)

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        del scope, request
        return PolicyDecision(True, pinned_snapshot_id)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        del scope
        return PolicyDecision(True, queued.pinned_snapshot_id or self.revision_id)


@dataclass(frozen=True)
class _FileStore:
    sessions: sessionmaker[Session]
    service: AgentCallService
    files: AgentCallFileRepository
    scope: ParentScope

    def parent(self, scope: ParentScope | None = None, *, uploads: frozenset[str] = frozenset()) -> RunFileOwner:
        parent = scope or self.scope
        self.service.register_parent(
            ParentRegistration(
                parent,
                naive_utc_now() + timedelta(minutes=10),
                ParentCallConfig(_id(), frozenset(), False, granted_upload_ids=uploads),
            )
        )
        native_run_id = _id()
        assert (
            AgentCallRuntimeRegistration(self.sessions).bind_native_run(parent.parent_run_id, native_run_id) == parent
        )
        return RunFileOwner(parent, native_run_id)

    def dispatch(
        self, parent: RunFileOwner, target_kind: TargetKind, *, materials: tuple[str, ...] = ()
    ) -> DispatchInput:
        scope = parent.scope
        receipt = self.service.admit(
            scope,
            AdmissionRequest(_id(), Target(target_kind, _id()), {"input": "read files"}, material_ids=materials),
        )
        permit = self.service.dispatch(scope, receipt.call_id)
        assert permit is not None
        return self.service.get_dispatch(scope, permit.call_id, permit.dispatch_token)

    def upload(self, owner: RunFileOwner, name: str) -> CallFile:
        identity = _id()
        return self.files.owned_upload(
            owner, identity, key=f"owned/{identity}/initial", name=name, mime_type="text/plain", size=5
        )


@pytest.fixture
def file_store(sqlite_session_factory: sessionmaker[Session]) -> _FileStore:
    workflow_run_id = _id()
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=workflow_run_id,
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=workflow_run_id,
        parent_node_execution_id=_id(),
    )
    return _FileStore(
        sqlite_session_factory,
        AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), _Policy()),
        AgentCallFileRepository(sqlite_session_factory),
        scope,
    )


def test_workflow_output_requires_exact_parent_production_or_delivery(file_store: _FileStore) -> None:
    parent = file_store.parent()
    sibling = file_store.parent(
        replace(parent.scope, parent_run_id=_id(), parent_agent_id=_id(), parent_node_execution_id=_id())
    )
    own_file = file_store.upload(parent, "own.txt")
    sibling_file = file_store.upload(sibling, "sibling.txt")
    attempt = file_store.dispatch(parent, TargetKind.DIFY)
    permit = attempt.permit
    child_run_id = _id()
    file_store.service.record_started(parent.scope, permit.call_id, permit.dispatch_token, child_run_id)
    child = RunFileOwner(parent.scope, child_run_id, permit.call_id)
    handed = file_store.upload(child, "handed.txt")
    unhanded = file_store.upload(child, "unhanded.txt")
    assert file_store.files.publish_child(child, handed.id) == handed
    legacy = ToolFile(
        user_id=parent.scope.principal_id,
        tenant_id=parent.scope.tenant_id,
        conversation_id=None,
        file_key="legacy/file",
        mimetype="text/plain",
    )
    with file_store.sessions.begin() as session:
        session.add(legacy)

    files = file_store.files
    candidates = frozenset({own_file.id, sibling_file.id, handed.id, unhanded.id, legacy.id})
    assert not files.workflow_output_tool_ids(parent.scope, parent.run_id, frozenset())
    assert files.workflow_output_tool_ids(parent.scope, parent.run_id, candidates) == {own_file.id, handed.id}
    assert files.workflow_output_tool_ids(sibling.scope, sibling.run_id, candidates) == {sibling_file.id}
    with pytest.raises(CallFileError, match="permission_denied"):
        files.workflow_output_tool_ids(parent.scope, sibling.run_id, candidates)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.publish_child(parent, own_file.id)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.resolve_owner(_id(), parent.run_id, None)

    file_store.service.close_parent(parent.scope)

    assert files.resolve_owner(parent.scope.parent_run_id, parent.run_id, None) == parent
    assert files.content(parent, handed.id, local_file=False).description == handed
    assert files.workflow_output_tool_ids(parent.scope, parent.run_id, candidates) == {own_file.id, handed.id}
    with pytest.raises(CallFileError, match="permission_denied"):
        files.require_live(parent)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.publish_child(child, unhanded.id)


def test_parent_upload_grants_reach_only_the_exact_child_before_close(file_store: _FileStore) -> None:
    uploaded = make_upload_file(tenant_id=file_store.scope.tenant_id, key="scoped/source", name="shared.txt")
    sibling = make_upload_file(tenant_id=file_store.scope.tenant_id, key="scope/second", name="extra.txt")
    with file_store.sessions.begin() as session:
        session.add_all((uploaded, sibling))
    parent = file_store.parent(uploads=frozenset({uploaded.id, sibling.id}))
    reference = build_file_reference(record_id=uploaded.id)
    attempt = file_store.dispatch(parent, TargetKind.DIFY, materials=(reference,))
    permit = attempt.permit
    child_run_id = _id()
    file_store.service.record_started(parent.scope, permit.call_id, permit.dispatch_token, child_run_id)
    child = RunFileOwner(parent.scope, child_run_id, permit.call_id)
    files = file_store.files

    assert files.content(parent, uploaded.id, local_file=True).storage_key == uploaded.key
    authorized = files.content(child, uploaded.id, local_file=True)
    assert authorized.description.reference == reference
    assert authorized.storage_key == uploaded.key
    with pytest.raises(CallFileError, match="permission_denied"):
        files.content(child, sibling.id, local_file=True)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.content(child, uploaded.id, local_file=False)
    with pytest.raises(CallFileError, match="permission_denied"):
        files.content(replace(child, run_id=_id()), uploaded.id, local_file=True)

    file_store.service.close_parent(parent.scope)
    assert files.content(parent, uploaded.id, local_file=True).description == authorized.description
    with pytest.raises(CallFileError, match="permission_denied"):
        files.content(child, uploaded.id, local_file=True)
    with file_store.sessions.begin() as session:
        session.delete(session.get_one(type(uploaded), uploaded.id))
    with pytest.raises(CallFileError, match="file_deleted"):
        files.content(parent, uploaded.id, local_file=True)


def test_external_file_publication_requires_the_exact_completed_invocation(file_store: _FileStore) -> None:
    parent = file_store.parent()
    attempt = file_store.dispatch(parent, TargetKind.EXTERNAL)
    permit, files = attempt.permit, file_store.files
    file_id = _id()

    def publish(key: str = f"BYOA/{file_id}/initial") -> CallFile:
        return files.publish_external(
            attempt,
            file_id,
            key=key,
            name="confirmed.pdf",
            mime_type="application/pdf",
            size=12,
            source_url="https://files.example",
        )

    with pytest.raises(CallFileError, match="permission_denied"):
        publish()
    with file_store.sessions.begin() as session:
        session.add(
            ExternalAgentInvocation(
                id=permit.call_id,
                tenant_id=parent.scope.tenant_id,
                app_id=parent.scope.app_id,
                agent_id=permit.target.id,
                initiator_id=_id(),
                origin="agent_call",
                request_key=permit.call_id,
                execution_key=permit.call_id,
                binding_epoch=permit.context_id,
                connection_revision_id=permit.snapshot_id,
                remote_state="completed",
                runtime_snapshot={"scope": {"actor_role": parent.scope.principal_kind.value}},
            )
        )
    with pytest.raises(CallFileError, match="permission_denied"):
        publish()
    with file_store.sessions.begin() as session:
        invocation = session.get_one(ExternalAgentInvocation, permit.call_id)
        invocation.initiator_id = parent.scope.principal_id
        invocation.remote_state = "working"
    with pytest.raises(CallFileError, match="permission_denied"):
        publish()
    with file_store.sessions.begin() as session:
        assert not list(session.scalars(select(ToolFile.id).where(ToolFile.id == file_id)))
        session.get_one(ExternalAgentInvocation, permit.call_id).remote_state = "completed"

    published = publish()
    assert published.source_url == "https://files.example"
    assert publish(f"BYOA/{file_id}/replayed") == published
    with pytest.raises(CallFileError, match="file_receipt_conflict"):
        publish(f"BYOA/changed/{file_id}")
    assert files.list_delivered(parent.scope, permit.call_id) == (published,)
    assert files.content(parent, file_id, local_file=False).description == published

    file_store.service.record_external_started(parent.scope, permit.call_id, permit.dispatch_token, permit.call_id)
    file_store.service.finish_call(
        parent.scope, permit.call_id, permit.dispatch_token, TerminalResult("final", CallStatus.SUCCEEDED, "done")
    )
    with pytest.raises(CallFileError, match="permission_denied"):
        publish()

    with file_store.sessions.begin() as session:
        session.delete(session.get_one(ToolFile, file_id))
    assert files.list_delivered(parent.scope, permit.call_id) == (published,)
    with pytest.raises(CallFileError, match="file_deleted"):
        files.content(parent, file_id, local_file=False)
