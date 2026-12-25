"""BE-00 evidence for existing BYOA dispatch/context policy over real SQLite owners.

The deterministic gateway port records Send/Get/Cancel decisions, not real A2A
network traffic. These tests do not enable or deploy BYOA, or establish that a
future Agent Call entry point already uses these native Workflow contracts.
"""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select

from models.enums import ConversationFromSource
from models.external_agent import ExternalAgentCommand, ExternalAgentContextSlot
from models.model import AppMode, Conversation
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from services.external_agents.context_service import ExternalContextService, context_key
from services.external_agents.invocation_agg import ExternalInvocationAgg
from services.external_agents.observability import MonitoringQuery, MonitoringScope
from services.external_agents.protocol import GatewayReceipt, GatewayReceiptKind
from services.external_agents.runtime_contracts import ContextBusyError, LocalState, RuntimeSettings, WaitPolicy
from services.external_agents.traceability import TraceLimits
from tests.unit_tests.repositories.external_agents.test_runtime_repository import (
    NOW,
    RemoteAgent,
    SQLContextPort,
    WorkflowDomain,
    _replace_connection,
    command,
    draft,
    persist_caller,
    present,
    required_id,
    service,
    uid,
)

pytest_plugins = ("tests.unit_tests.repositories.external_agents.test_runtime_repository",)


def test_inflight_get_cancel_remain_pinned_while_new_production_dispatch_uses_current_revision(
    workflow_domain: WorkflowDomain,
) -> None:
    domain, identity, workflow_id, _ = workflow_domain
    repo, sessions, scope, agent_id, old_revision = domain
    with sessions.begin() as session:
        conversation = Conversation(
            app_id=required_id(scope.app_id),
            mode=AppMode.ADVANCED_CHAT,
            name="BE-00 connection scope",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=scope.initiator_id,
        )
        session.add(conversation)
    identity = replace(identity, conversation_id=conversation.id, binding_epoch="epoch")
    gateway = RemoteAgent()
    gateway.context_id, gateway.task_id = "old-context", "old-task"
    runtime, clock, *_ = service(domain, gateway)
    first = runtime.start(scope, draft(agent_id, identity=identity, job={}))
    first_dispatch = command(domain, runtime, clock, "dispatch")
    assert repo.get(scope, first.id).connection_revision_id == old_revision
    old_endpoint = gateway.last_connection.endpoint

    new_revision = _replace_connection(domain, streaming=False)
    next_identity = replace(identity, execution_id=uid())
    persist_caller(domain, next_identity, workflow_id)
    queued = runtime.start(scope, draft(agent_id, identity=next_identity, job={}))
    assert queued.connection_revision_id is None

    clock.value += timedelta(seconds=6)
    command(domain, runtime, clock, "poll")
    assert gateway.reads == 1
    assert gateway.last_connection.endpoint == old_endpoint
    runtime.cancel(scope, first.id)
    command(domain, runtime, clock, "cancel")
    assert gateway.cancels == 1
    assert gateway.last_connection.endpoint == old_endpoint
    assert repo.get(scope, first.id).connection_revision_id == old_revision

    gateway.context_id, gateway.task_id = "new-context", "new-task"
    command(domain, runtime, clock, "dispatch")
    current = repo.get(scope, queued.id)
    assert current.connection_revision_id == new_revision
    assert gateway.last_connection.endpoint == repo.read(scope, agent_id, new_revision).endpoint
    assert gateway.last_connection.endpoint != old_endpoint
    assert current.carried_context_id is None
    assert gateway.sent[-1].context_id is None
    runtime.run_command(scope, first_dispatch)
    assert len(gateway.sent) == 2

    metrics = ExternalObservabilityRepository(sessions=sessions, limits=TraceLimits()).metrics(
        tenant_id=scope.tenant_id,
        agent_id=agent_id,
        scope=MonitoringScope(normal_aggregate=False, app_ids=None),
        query=MonitoringQuery(start=NOW - timedelta(seconds=1), end=NOW + timedelta(minutes=1)),
        now=clock.value,
    )
    assert {metric.id for metric in metrics} == {first.id, queued.id}
    assert all(metric.call_total_tokens is None for metric in metrics)


@pytest.mark.parametrize("remote_state", ["TASK_STATE_WORKING", None])
def test_ended_local_wait_cannot_reuse_context_without_authoritative_terminal(
    workflow_domain: WorkflowDomain, remote_state: str | None
) -> None:
    """Known nonterminal and absent terminal evidence both retain the original reservation."""
    domain, identity, workflow_id, _ = workflow_domain
    repo, sessions, scope, agent_id, _ = domain
    with sessions.begin() as session:
        conversation = Conversation(
            app_id=required_id(scope.app_id),
            mode=AppMode.ADVANCED_CHAT,
            name="BE-00 unresolved scope",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=scope.initiator_id,
        )
        session.add(conversation)
    identity = replace(identity, conversation_id=conversation.id, binding_epoch="epoch")
    value = repo.create(scope, draft(agent_id, identity=identity, job={}, policy=WaitPolicy(wait_seconds=60)), now=NOW)
    permitted = present(repo.acquire_dispatch(scope, value.id, now=NOW))
    sent = present(repo.begin_send(scope, permitted, now=NOW))
    observation = GatewayReceipt(
        kind=GatewayReceiptKind.TASK,
        task_id="original-task",
        context_id="retained-context",
        state=remote_state,
        payload={},
    )
    observed = ExternalInvocationAgg(sent, RuntimeSettings()).receive(observation, NOW + timedelta(seconds=1))
    assert repo.save(scope, sent, observed.invocation, commands=observed.commands)
    ended = ExternalInvocationAgg(observed.invocation, RuntimeSettings()).expire(NOW + timedelta(seconds=61))
    assert repo.save(scope, observed.invocation, ended.invocation, commands=ended.commands)
    assert ended.invocation.local_state == LocalState.ENDED
    assert ended.invocation.outputs is None
    contexts = ExternalContextService(SQLContextPort(repo))
    assert contexts.observe(ended.invocation, observation)
    with sessions() as session:
        slot = session.scalars(select(ExternalAgentContextSlot)).one()
        assert slot.reserved_invocation_id == value.id
        assert slot.unresolved
        assert slot.server_context_id == "retained-context"

    next_identity = replace(identity, execution_id=uid())
    persist_caller(domain, next_identity, workflow_id)
    following = repo.create(scope, draft(agent_id, identity=next_identity, job={}), now=NOW + timedelta(seconds=62))
    with pytest.raises(ContextBusyError):
        repo.acquire_dispatch(scope, following.id, now=NOW + timedelta(seconds=62))
    with sessions() as session:
        assert not session.scalars(
            select(ExternalAgentCommand.id).where(
                ExternalAgentCommand.invocation_id == value.id, ExternalAgentCommand.kind == "retry"
            )
        ).all()

    completed = GatewayReceipt(
        kind=GatewayReceiptKind.TASK,
        task_id="original-task",
        context_id="retained-context",
        state="TASK_STATE_COMPLETED",
        payload={},
    )
    late = ExternalInvocationAgg(ended.invocation, RuntimeSettings()).receive(completed, NOW + timedelta(seconds=63))
    assert late.invocation.local_state == LocalState.ENDED
    assert late.invocation.outputs is None
    assert late.commands == ()
    assert repo.save(scope, ended.invocation, late.invocation, commands=late.commands)
    next_permit = present(repo.acquire_dispatch(scope, following.id, now=NOW + timedelta(seconds=64)))
    assert next_permit.carried_context_id == "retained-context"
    assert context_key(next_permit) == context_key(late.invocation)
    assert not contexts.observe(ended.invocation, completed)
