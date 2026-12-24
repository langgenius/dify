"""Session history, checkpoint restoration and pause/resume through the workflow handlers."""

from datetime import datetime

from core.dify_builder.contract import RunStatus
from core.dify_builder.models import (
    Action,
    Actor,
    Checkpoint,
    ConversationItem,
    DifyBuilderContext,
    EntryMode,
    Graph,
    Session,
    Snapshot,
    Turn,
)
from core.dify_builder.state import PcState
from services.dify_builder.application.handlers_build import handle_review
from services.dify_builder.application.handlers_edit import handle_apply_changes
from services.dify_builder.application.handlers_fix import handle_await_decision, perform_revert
from services.dify_builder.application.runner import Env
from services.dify_builder.service import _run_status
from tests.helpers.builder_placeholder_agent import PlaceholderAgent
from tests.unit_tests.core.dify_builder.fakes import (
    FakeBuildDifyPort,
    FakeDifyPort,
    FakeEditDifyPort,
    InMemoryRepository,
)


def _actor() -> Actor:
    return Actor(account_id="a", tenant_id="t")


def test_fix_await_decision_undo_restores_draft_and_invalidates() -> None:
    repo = InMemoryRepository()
    dify = FakeDifyPort()
    events: list[dict[str, object]] = []
    env = Env(dify=dify, agent=PlaceholderAgent(), repo=repo, now=lambda: datetime.min, emit_canvas=events.append)

    # seed a session at await_decision with a minted checkpoint (pre-fix snapshot)
    # and an approval assistant_turn at seq 1 (checkpoint_seq boundary = 1).

    s = Session(
        app_id="app",
        tenant_id="t",
        owner_account_id="a",
        entry_mode=EntryMode.FIX,
        current_state=PcState.FIX_AWAIT_DECISION,
    )
    fc = DifyBuilderContext(checkpoint_seq=1)
    items = [
        ConversationItem(seq=0, kind="run_context", payload={}),
        ConversationItem(seq=2, kind="assistant_turn", payload={"turn_id": "approve"}),
    ]
    repo.create_session(s, fc, items)
    cp = Checkpoint(session_id=s.id, state=PcState.FIX_PROPOSE)
    repo.create_checkpoint(cp, Snapshot(session_id=s.id, hash="h0", graph={"nodes": [{"id": "start"}]}))
    _s, fc = repo.get_session(s.id)
    fc.checkpoint_id = cp.id
    # the draft was mutated by the (now-reverted) fix:
    dify.graph = {"nodes": [{"id": "start"}, {"id": "added-by-fix"}]}

    res = handle_await_decision(env, Turn(action=Action(kind="undo", base_version=1), actor=_actor()), s, fc)

    assert res.next == PcState.SUCCESS
    # draft restored to the checkpoint snapshot
    assert dify.read_graph("app", _actor())[0] == {"nodes": [{"id": "start"}]}
    # active restore point cleared
    assert res.context is not None
    assert res.context.checkpoint_id == ""
    # The restored graph is announced after the checkpoint is applied.
    assert events == [{"event": "graph_changed", "cause": "restore"}]
    # approval assistant_turn (seq 2 >= boundary 1) invalidated
    by_seq = {i.seq: i for i in repo.list_conversation(s.id)}
    assert by_seq[2].payload["card_state"] == "invalidated"


def test_perform_revert_without_checkpoint_is_graceful_noop() -> None:
    dify = FakeDifyPort()
    dify.graph = {"nodes": [{"id": "keep"}]}
    events: list[dict[str, object]] = []
    env = Env(
        dify=dify,
        agent=PlaceholderAgent(),
        repo=InMemoryRepository(),
        now=lambda: datetime.min,
        emit_canvas=events.append,
    )
    s = Session(
        app_id="app",
        tenant_id="t",
        owner_account_id="a",
        entry_mode=EntryMode.FIX,
        current_state=PcState.FIX_AWAIT_DECISION,
    )
    fc = DifyBuilderContext()  # no checkpoint_id

    perform_revert(env, Turn(action=None, actor=_actor()), s, fc)

    assert events == [{"event": "edit_targets_changed", "node_ids": []}]
    assert dify.read_graph("app", _actor())[0] == {"nodes": [{"id": "keep"}]}  # no restore


def test_build_review_undo_restores_pre_build_graph() -> None:
    repo = InMemoryRepository()
    dify = FakeBuildDifyPort()
    events: list[dict[str, object]] = []
    env = Env(dify=dify, agent=PlaceholderAgent(), repo=repo, now=lambda: datetime.min, emit_canvas=events.append)

    s = Session(
        app_id="app",
        tenant_id="t",
        owner_account_id="a",
        entry_mode=EntryMode.BUILD,
        current_state=PcState.BUILD_REVIEW,
    )
    fc = DifyBuilderContext(checkpoint_seq=0, built_node_ids=["start", "llm", "end"])
    repo.create_session(s, fc, [ConversationItem(seq=0, kind="assistant_turn", payload={"turn_id": "approve"})])
    cp = Checkpoint(session_id=s.id, state=PcState.BUILD_PLAN_APPROVAL)
    repo.create_checkpoint(cp, Snapshot(session_id=s.id, hash="h0", graph={"nodes": [], "edges": []}))
    _s, fc = repo.get_session(s.id)
    fc.checkpoint_id = cp.id
    dify.graph = {
        "nodes": [{"id": "start"}, {"id": "llm"}, {"id": "end"}],
        "edges": [{"source": "start", "target": "llm"}],
    }

    res = handle_review(env, Turn(action=Action(kind="undo", base_version=1), actor=_actor()), s, fc)

    assert res.next == PcState.BUILD_REVERTED
    assert dify.read_graph("app", _actor())[0] == {"nodes": [], "edges": []}  # pre-build graph restored
    assert res.context is not None
    assert res.context.checkpoint_id == ""
    assert events == [{"event": "graph_changed", "cause": "restore"}]
    by_seq = {i.seq: i for i in repo.list_conversation(s.id)}
    assert by_seq[0].payload["card_state"] == "invalidated"


def test_edit_apply_changes_undo_restores_pre_edit_graph() -> None:
    repo = InMemoryRepository()
    dify = FakeEditDifyPort()
    events: list[dict[str, object]] = []
    env = Env(dify=dify, agent=PlaceholderAgent(), repo=repo, now=lambda: datetime.min, emit_canvas=events.append)

    s = Session(
        app_id="app",
        tenant_id="t",
        owner_account_id="a",
        entry_mode=EntryMode.EDIT,
        current_state=PcState.EDIT_APPLY_CHANGES,
    )
    fc = DifyBuilderContext(checkpoint_seq=0, edit_target_node_ids=["llm"])
    repo.create_session(s, fc, [ConversationItem(seq=0, kind="assistant_turn", payload={"turn_id": "approve"})])
    pre_edit: Graph = {"nodes": [{"id": "llm", "data": {}}], "edges": []}
    cp = Checkpoint(session_id=s.id, state=PcState.EDIT_PLAN_APPROVAL)
    repo.create_checkpoint(cp, Snapshot(session_id=s.id, hash="h0", graph=pre_edit))
    _s, fc = repo.get_session(s.id)
    fc.checkpoint_id = cp.id
    dify.graph = {"nodes": [{"id": "llm", "data": {"risk_threshold": "high"}}], "edges": []}

    res = handle_apply_changes(env, Turn(action=Action(kind="undo", base_version=1), actor=_actor()), s, fc)

    assert res.next == PcState.EDIT_REVERTED
    assert dify.read_graph("app", _actor())[0] == pre_edit  # config edit undone
    assert res.context is not None
    assert res.context.checkpoint_id == ""
    assert events == [{"event": "graph_changed", "cause": "restore"}]
    by_seq = {i.seq: i for i in repo.list_conversation(s.id)}
    assert by_seq[0].payload["card_state"] == "invalidated"


def test_run_status_paused_when_flag_set() -> None:
    assert _run_status(PcState.BUILD_REVIEW, paused=True) == RunStatus.PAUSED
    assert _run_status(PcState.BUILD_REVIEW, paused=False) == RunStatus.WAITING_CONFIRMATION
    # paused never overrides terminal/failed
    assert _run_status(PcState.BUILD_COMPLETE, paused=True) == RunStatus.COMPLETE
