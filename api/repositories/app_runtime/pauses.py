"""Checkpoint storage and atomic workflow pause transitions."""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

from dify_runner_core.approval_frames import ApprovalFrame
from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    PauseType,
)
from sqlalchemy import CursorResult, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from constants import UUID_NIL
from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.layers.pause_state_persist_layer import (
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from core.workflow.nodes.human_input.boundary import human_input_container_selector
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input.session_binding import default_session_binding
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.entities.pause_reason import (
    ExternalWait,
    HitlRequired,  # pyrefly: ignore[deprecated]
    SchedulingPause,
)
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.runtime import RuntimeState
from graphon.variables import StringSegment
from libs.datetime_utils import naive_utc_now
from models.enums import (
    MessageStatus,
    WorkflowTriggerStatus,
)
from models.execution_extra_content import HumanInputContent
from models.human_input_v2 import HumanInputForm as HumanInputV2Form
from models.model import AppMode, Message
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from models.workflow import (
    WorkflowNodeExecutionModel as NodeRow,
)
from repositories.entities.standalone_checkpoint import StandaloneCheckpoint
from repositories.workflow.runtime_forms import (
    CreateApproval,
    approval_frame,
    human_input_node_data,
    settled_approval,
)
from repositories.workflow.runtime_pins import (
    approval_source_graph,
)
from services.app_runtime import (
    STANDALONE_PAUSE_KEY_PREFIX,
    ApprovalOutcome,
    MissingPublicationError,
    Run,
    RunConflictError,
    RunnerOwner,
    SecretHandleFn,
    StandaloneResume,
    UnsupportedWorkflowError,
    is_standalone_pause_key,
)

from .publications import SQLWorkflowPublicationStore, execution_environment
from .scope import (
    _TRIGGER_RUN_SOURCES,
    _require_run_actor,
    active_snapshot,
    attempt_route,
    run_message_scope,
    run_owner,
    upsert_route,
)


def _chat_message(session: Session, run: Run) -> Message:
    """Load the original message of an already owner-checked Chatflow; reject missing or ambiguous turns."""
    message = session.scalars(
        select(Message).where(
            *run_message_scope(run),
            or_(Message.from_end_user_id == run.end_user_id, Message.from_account_id == run.end_user_id),
        )
    ).one_or_none()
    if message is None:
        raise MissingPublicationError("Chat message unavailable")
    return message


def _encode_pause(
    run: Run,
    checkpoint: bytes,
    last_seq: int,
    *,
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    message: Message | None = None,
    allow_containers: bool = False,
    is_draft: bool = False,
) -> StandaloneCheckpoint:
    """Validate a root or HITL pause and wrap its bytes with the authenticated run identity or reject it."""
    state = RuntimeState.from_snapshot(checkpoint.decode())
    graph = state.graph_execution
    owner = state.variable_pool.get(("sys", "workflow_run_id"))
    external = _external_waits(state)
    valid_reasons = bool(graph.pause_reasons) and all(
        isinstance(r, ExternalWait)
        or (
            isinstance(r, SchedulingPause)
            and (
                (allow_containers and r.message == "human-input")
                if external
                else (allow_containers or len(graph.pause_reasons) == 1)
            )
        )
        for r in graph.pause_reasons
    )
    if (
        graph.workflow_id != run.revision.revision_id
        or not isinstance(owner, StringSegment)
        or owner.value != run.run_id
        or not graph.started
        or not graph.paused
        or graph.completed
        or graph.aborted
        or not valid_reasons
        or (not external and not allow_containers and (state.container_frames() or state.container_runs()))
    ):
        raise UnsupportedWorkflowError("Invalid scheduling checkpoint")
    is_account = created_by_role == CreatorUserRole.ACCOUNT
    if message is not None:
        return StandaloneCheckpoint(
            generate_entity=_AdvancedChatAppGenerateEntityWrapper(
                entity=AdvancedChatAppGenerateEntity(
                    app_config=WorkflowUIBasedAppConfig(
                        tenant_id=run.revision.tenant_id,
                        app_id=run.revision.app_id,
                        app_mode=AppMode.ADVANCED_CHAT,
                        workflow_id=run.revision.revision_id,
                    ),
                    invoke_from=InvokeFrom(message.invoke_from),
                    user_id=run.end_user_id,
                    task_id=run.task_id,
                    workflow_run_id=run.run_id,
                    conversation_id=message.conversation_id,
                    parent_message_id=message.parent_message_id or UUID_NIL,
                    query=message.query,
                    inputs={},
                    files=[],
                    stream=True,
                )
            ),
            serialized_graph_runtime_state=checkpoint.decode(),
            last_seq=last_seq,
            generation=run.revision.generation,
            attempt_id=run.attempt_id,
        )
    entity = WorkflowAppGenerateEntity(
        app_config=WorkflowUIBasedAppConfig(
            tenant_id=run.revision.tenant_id,
            app_id=run.revision.app_id,
            app_mode=AppMode.WORKFLOW,
            workflow_id=run.revision.revision_id,
        ),
        invoke_from=InvokeFrom.DEBUGGER if is_draft else (InvokeFrom.EXPLORE if is_account else InvokeFrom.SERVICE_API),
        user_from=UserFrom.ACCOUNT if is_account else UserFrom.END_USER,
        user_id=run.end_user_id,
        task_id=run.task_id,
        workflow_execution_id=run.run_id,
        inputs={},
        files=[],
        stream=True,
    )
    return StandaloneCheckpoint(
        generate_entity=_WorkflowGenerateEntityWrapper(entity=entity),
        serialized_graph_runtime_state=checkpoint.decode(),
        last_seq=last_seq,
        generation=run.revision.generation,
        attempt_id=run.attempt_id,
    )


def _external_waits(state: RuntimeState) -> tuple[ExternalWait, ...]:
    """Extract only external reasons; reject duplicate or unbound executions before any delivery."""
    from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE

    graph = state.graph_execution
    waits = tuple(r for r in graph.pause_reasons if isinstance(r, ExternalWait))
    if (
        len(graph.pause_reasons) > 32
        or len({r.wait_id for r in waits}) != len(waits)
        or len({r.node_execution_id for r in waits}) != len(waits)
        or not all(
            reason.wait_type == EXTERNAL_AGENT_WAIT_TYPE
            and reason.wait_id
            and (execution := graph.node_executions.get((reason.frame_id, reason.node_id))) is not None
            and execution.execution_id == reason.node_execution_id
            for reason in waits
        )
    ):
        raise UnsupportedWorkflowError("Invalid external wait")
    return waits


def external_waits_ready(
    session: Session, waits: tuple[ExternalWait, ...], *, tenant_id: str, app_id: str, run_id: str, user_id: str
) -> bool:
    """Given checked graph executions, reject foreign invocations and report whether all results are terminal."""
    from models.external_agent import ExternalAgentInvocation as Invocation
    from services.external_agents.runtime_contracts import LocalState

    if not waits:
        return True
    rows = session.execute(
        select(
            Invocation.id,
            Invocation.node_id,
            Invocation.frame_id,
            Invocation.runtime_snapshot["identity"]["execution_id"].as_string(),
            Invocation.local_state,
        ).where(
            Invocation.tenant_id == tenant_id,
            Invocation.app_id == app_id,
            Invocation.workflow_run_id == run_id,
            Invocation.initiator_id == user_id,
            Invocation.deleted_at.is_(None),
            Invocation.id.in_([r.wait_id for r in waits]),
        )
    ).all()
    if {(i, n, f, e) for i, n, f, e, _ in rows} != {
        (r.wait_id, r.node_id, r.frame_id, r.node_execution_id) for r in waits
    }:
        raise UnsupportedWorkflowError("External invocation does not belong to checkpoint")
    return all(
        row.local_state in (LocalState.SUCCEEDED, LocalState.FAILED, LocalState.ENDED, LocalState.STOPPED)
        for row in rows
    )


def _checkpoint_key(pause_id: str, data: bytes) -> str:
    """Bind the stored envelope to its pause row and exact bytes."""
    return f"{STANDALONE_PAUSE_KEY_PREFIX}{pause_id}/{hashlib.sha256(data).hexdigest()}.json"


type DeliveredForm = tuple[str, str, str, HumanInputNodeData]


@dataclass(frozen=True)
class _PausePlan:
    state: StandaloneCheckpoint
    snapshot: RuntimeState
    role: CreatorUserRole
    created: datetime | None
    message_id: str | None
    approvals: list[tuple[ApprovalFrame, HumanInputNodeData]]
    external: tuple[ExternalWait, ...]
    external_titles: dict[str, str]
    is_trigger_run: bool


@dataclass
class SQLWorkflowPauseStore:
    _sessions: sessionmaker[Session]
    _publications: SQLWorkflowPublicationStore
    _create_approval: CreateApproval | None

    def _remove_unreferenced(self, key: str) -> None:
        """After replacement or an ambiguous commit, delete only objects proven to be unreferenced."""
        try:
            with self._sessions() as session:
                referenced = session.scalar(select(WorkflowPause.id).where(WorkflowPause.state_object_key == key))
            if not referenced:
                storage.delete(key)
        except Exception:
            logging.getLogger(__name__).exception("Could not clean standalone pause storage")

    def _expire_orphaned_form(self, run: Run, form_id: str, execution_id: str) -> None:
        """Mark an uncommitted pause's WAITING HITL v2 form as EXPIRED so it cannot be submitted."""
        if not execution_id:
            return
        try:
            with self._sessions.begin() as session:
                session.execute(
                    update(HumanInputV2Form)
                    .where(
                        HumanInputV2Form.node_execution_id == execution_id,
                        *([HumanInputV2Form.id == form_id] if form_id else []),
                        ~select(WorkflowPause.id)
                        .where(WorkflowPause.workflow_run_id == run.run_id, WorkflowPause.resumed_at.is_(None))
                        .exists(),
                        HumanInputV2Form.tenant_id == run.revision.tenant_id,
                        HumanInputV2Form.app_id == run.revision.app_id,
                        HumanInputV2Form.workflow_run_id == run.run_id,
                        HumanInputV2Form.status == HumanInputFormStatus.WAITING,
                    )
                    .values(status=HumanInputFormStatus.EXPIRED)
                )
        except Exception:
            logging.getLogger(__name__).exception("Could not expire orphaned approval form")

    def pause(
        self,
        run: Run,
        checkpoint: bytes,
        last_seq: int,
        node_id: str,
        *,
        paused_node_ids: Sequence[str] = (),
        trigger_delivery_id: str = "",
        partial_answer: str = "",
        response_stream_filter_state: str = "",
    ) -> tuple[str, tuple[str, ...]]:
        """Validate the running owner before delivery. Only a committed pause enables submission or claim.

        Storage and form creation precede the atomic transition; a failed transition leaves no claimable snapshot.
        External dispatch requires a persisted caller, committed together with its owning checkpoint.
        """
        target_nids = list(dict.fromkeys([*(paused_node_ids or ()), *([node_id] if node_id else ())]))
        plan = self._prepare_pause(
            run, checkpoint, last_seq, target_nids, response_stream_filter_state, trigger_delivery_id
        )
        pause_id = str(uuid4())
        key: str | None = None
        created_forms: list[DeliveredForm] = []
        try:
            state, paused_nodes = self._deliver(run, plan, created_forms)
            data = state.dumps().encode()
            key = _checkpoint_key(pause_id, data)
            storage.save(key, data)
            previous_key = self._commit_pause(
                run, plan, pause_id, key, created_forms, paused_nodes, partial_answer, trigger_delivery_id
            )
        except Exception:
            if key is not None:
                self._remove_unreferenced(key)
            for fid, exec_id, _, _ in created_forms:
                self._expire_orphaned_form(run, fid, exec_id)
            raise
        if previous_key:
            self._remove_unreferenced(previous_key)
        return pause_id, tuple(fid for fid, _, _, _ in created_forms)

    def _prepare_pause(
        self,
        run: Run,
        checkpoint: bytes,
        last_seq: int,
        target_nids: list[str],
        response_stream_filter_state: str,
        trigger_delivery_id: str,
    ) -> _PausePlan:
        with self._sessions() as session:
            row = active_snapshot(session, run)
            message = _chat_message(session, run) if row.type == WorkflowType.CHAT else None
            state = _encode_pause(
                run,
                checkpoint,
                last_seq,
                created_by_role=row.created_by_role,
                message=message,
                allow_containers=bool(target_nids),
                is_draft=row.version == Workflow.VERSION_DRAFT,
            )
            if message is not None:
                state.serialized_response_stream_filter_state = response_stream_filter_state or None
            self._publications.scheduling_graph(session, run)
            has_form = any(
                isinstance(n, dict)
                and n.get("type") != CUSTOM_NOTE_NODE_TYPE
                and n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT
                for n in json.loads(row.graph).get("nodes", [])
            )
            snapshot = RuntimeState.from_snapshot(state.serialized_graph_runtime_state)
            external = _external_waits(snapshot)
            external_titles: dict[str, str] = {}
            if external:
                external_titles = {
                    n["id"]: n["data"].get("title") or n["id"]
                    for n in json.loads(row.graph)["nodes"]
                    if n.get("data", {}).get("agent_node_kind") == "external_a2a"
                }
                if len(target_nids) + len(external) != len(snapshot.graph_execution.pause_reasons) or any(
                    reason.node_id not in external_titles for reason in external
                ):
                    raise UnsupportedWorkflowError("Invalid external wait")
                external_waits_ready(
                    session,
                    external,
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    run_id=run.run_id,
                    user_id=run.end_user_id,
                )
            elif has_form and not target_nids:
                raise UnsupportedWorkflowError("Mismatched pause type")
            if len(target_nids) > 32:
                raise UnsupportedWorkflowError("Too many approval nodes")
            approvals = []
            for nid in target_nids:
                frame = approval_frame(snapshot, nid)
                source = approval_source_graph(session, run.revision, row.graph, frame)
                approvals.append((frame, human_input_node_data(source, nid)))
            created = session.scalar(select(WorkflowRun.created_at).where(*run_owner(run)))
            is_trigger_run = row.triggered_from in _TRIGGER_RUN_SOURCES
            return _PausePlan(
                state,
                snapshot,
                row.created_by_role,
                created,
                message.id if message else None,
                approvals,
                external,
                external_titles,
                is_trigger_run,
            )

    def _deliver(
        self, run: Run, plan: _PausePlan, created_forms: list[DeliveredForm]
    ) -> tuple[StandaloneCheckpoint, list[NodeRow]]:
        """Track each form immediately so a later failure can expire partial deliveries."""
        if not plan.approvals:
            return plan.state, []
        target_nids = [frame.node_id for frame, _ in plan.approvals]
        snapshot, created = plan.snapshot, plan.created
        paused_nodes: list[NodeRow] = []
        if not self._create_approval or not created or len(plan.approvals) > 32:
            raise UnsupportedWorkflowError("Invalid approval pause")
        base_idx = max(1, snapshot.node_run_steps - len(target_nids) + 1)
        for offset, (frame, definition) in enumerate(plan.approvals):
            nid, exec_id = frame.node_id, frame.execution_id
            fid = self._create_approval(run, created, exec_id, definition, frame.pool)
            created_forms.append((fid, exec_id, nid, definition))
            if frame.callers:
                # The parent canvas knows only the outer Tool. Keep the child ID for reentry.
                snapshot.variable_pool.add(human_input_container_selector(fid), frame.callers[0][0])
            if plan.message_id is not None:
                paused_nodes.append(
                    NodeRow(
                        id=exec_id,
                        node_execution_id=exec_id,
                        node_id=nid,
                        tenant_id=run.revision.tenant_id,
                        app_id=run.revision.app_id,
                        workflow_id=run.revision.revision_id,
                        workflow_run_id=run.run_id,
                        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                        index=base_idx + offset,
                        node_type=BuiltinNodeTypes.HUMAN_INPUT,
                        title=definition.title,
                        created_by=run.end_user_id,
                        created_by_role=plan.role,
                        status=WorkflowNodeExecutionStatus.PAUSED,
                    )
                )
        created_fids = [fid for fid, _, _, _ in created_forms]
        # Reconnect uses the same run-scoped v2 lookup as Celery. Never save a delivery token.
        snapshot.graph_execution.pause_reasons[:] = [
            HitlRequired(  # pyrefly: ignore[deprecated]
                session_id=default_session_binding.issue_session_id_for_form("2", fid),
                node_id=nid,
                node_title=defn.title,
            )
            for fid, _, nid, defn in created_forms
        ]
        snapshot.graph_execution.pause_reasons.extend(plan.external)
        state = plan.state.model_copy(
            update={
                "node_id": target_nids[0],
                "form_id": created_fids[0],
                "node_ids": target_nids,
                "form_ids": created_fids,
                "paused_node_index": snapshot.node_run_steps,
                "serialized_graph_runtime_state": snapshot.dumps(),
            }
        )
        return state, paused_nodes

    def _commit_pause(
        self,
        run: Run,
        plan: _PausePlan,
        pause_id: str,
        key: str,
        created_forms: list[DeliveredForm],
        paused_nodes: list[NodeRow],
        partial_answer: str,
        trigger_delivery_id: str,
    ) -> str | None:
        previous_key = None
        with self._sessions.begin() as session:
            self._publications.scheduling_graph(session, run)
            self._transition(
                session,
                run,
                WorkflowExecutionStatus.RUNNING,
                WorkflowExecutionStatus.PAUSED,
                elapsed_time=max(0.0, (naive_utc_now() - plan.created).total_seconds()) if plan.created else None,
            )
            previous = session.scalar(
                select(WorkflowPause)
                .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
                .where(*run_owner(run), WorkflowPause.workflow_id == run.revision.revision_id)
            )
            if previous:
                if not is_standalone_pause_key(previous.state_object_key) or previous.resumed_at is None:
                    raise RunConflictError("Previous pause remains active")
                previous_key = previous.state_object_key
                session.delete(previous)
                session.flush()
            pause = WorkflowPause(
                workflow_id=run.revision.revision_id, workflow_run_id=run.run_id, state_object_key=key
            )
            pause.id = pause_id
            session.add(pause)
            if plan.external:
                self._stage_external(session, run, plan)
            if plan.message_id is not None:
                self._stage_chat(session, run, plan, created_forms, paused_nodes, partial_answer)
            if plan.is_trigger_run:
                self._stage_trigger(session, run, trigger_delivery_id)
        return previous_key

    @staticmethod
    def _stage_external(session: Session, run: Run, plan: _PausePlan) -> None:
        external = plan.external
        callers = (
            {
                caller.id: caller
                for caller in session.scalars(
                    select(NodeRow).where(
                        NodeRow.tenant_id == run.revision.tenant_id,
                        NodeRow.workflow_run_id == run.run_id,
                        NodeRow.id.in_([wait.node_execution_id for wait in external]),
                    )
                )
            }
            if external
            else {}
        )
        for offset, wait in enumerate(external):
            # Re-entry after another wait must retain the original caller and its dispatch fence.
            caller = callers.get(wait.node_execution_id)
            if caller is None:
                session.add(
                    NodeRow(
                        id=wait.node_execution_id,
                        node_execution_id=wait.node_execution_id,
                        node_id=wait.node_id,
                        tenant_id=run.revision.tenant_id,
                        app_id=run.revision.app_id,
                        workflow_id=run.revision.revision_id,
                        workflow_run_id=run.run_id,
                        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                        index=max(1, plan.snapshot.node_run_steps - len(external) - len(plan.approvals) + 1) + offset,
                        node_type=BuiltinNodeTypes.AGENT,
                        title=plan.external_titles[wait.node_id],
                        created_by=run.end_user_id,
                        created_by_role=plan.role,
                        status=WorkflowNodeExecutionStatus.PAUSED,
                    )
                )
            elif (
                caller.app_id != run.revision.app_id
                or caller.created_by != run.end_user_id
                or caller.created_by_role != plan.role
                or caller.node_type != BuiltinNodeTypes.AGENT
                or caller.workflow_id != run.revision.revision_id
                or caller.node_id != wait.node_id
                or caller.node_execution_id != wait.node_execution_id
                or caller.status != WorkflowNodeExecutionStatus.PAUSED
            ):
                raise RunConflictError("Mismatched external execution")

    @staticmethod
    def _stage_chat(
        session: Session,
        run: Run,
        plan: _PausePlan,
        created_forms: list[DeliveredForm],
        paused_nodes: list[NodeRow],
        partial_answer: str,
    ) -> None:
        turn = _chat_message(session, run)
        if turn.id != plan.message_id or (not plan.external and (not created_forms or not paused_nodes)):
            raise RunConflictError("Chat approval owner changed")
        turn.answer = partial_answer
        turn.status = MessageStatus.PAUSED
        turn.updated_at = naive_utc_now()
        for fid, _, _, _ in created_forms:
            session.add(HumanInputContent.new(workflow_run_id=run.run_id, message_id=turn.id, form_id=fid))
        # History resolves v2 grants through the node row's primary key.
        session.add_all(paused_nodes)

    @staticmethod
    def _stage_trigger(session: Session, run: Run, trigger_delivery_id: str) -> None:
        log_filter = (
            (WorkflowTriggerLog.id == trigger_delivery_id) & (WorkflowTriggerLog.workflow_run_id == run.run_id)
            if trigger_delivery_id
            else WorkflowTriggerLog.workflow_run_id == run.run_id
        )
        session.execute(
            update(WorkflowTriggerLog)
            .where(
                log_filter,
                WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                WorkflowTriggerLog.app_id == run.revision.app_id,
                WorkflowTriggerLog.status == WorkflowTriggerStatus.RUNNING,
            )
            .values(status=WorkflowTriggerStatus.PAUSED, workflow_run_id=run.run_id)
        )

    def _transition(
        self,
        session: Session,
        run: Run,
        expected: WorkflowExecutionStatus,
        target: WorkflowExecutionStatus,
        *,
        successor: Run | None = None,
        elapsed_time: float | None = None,
    ) -> None:
        """Compare status, task and stop intent in the write itself. A losing transaction cannot update the pause."""
        changed = session.execute(
            update(WorkflowRun)
            .where(*run_owner(run), WorkflowRun.status == expected, WorkflowRun.stop_requested_at.is_(None))
            .values(
                status=target,
                elapsed_time=elapsed_time if elapsed_time is not None else WorkflowRun.elapsed_time,
                task_id=(successor or run).task_id,
                finished_at=naive_utc_now() if target == WorkflowExecutionStatus.STOPPED else None,
            )
        )
        if not isinstance(changed, CursorResult) or changed.rowcount != 1:
            raise RunConflictError("Scheduling attempt no longer active")
        if target != WorkflowExecutionStatus.RUNNING:
            stmt = update(WorkflowRunRoute).where(*attempt_route(run)).values(execution_deadline=None)
            if target == WorkflowExecutionStatus.STOPPED:
                stmt = stmt.values(trace_context=None)
            session.execute(stmt)

    def _pending(self, session: Session, run: Run, pause_id: str) -> WorkflowPause:
        """Return only the exact unclaimed standalone pause for this attempt; never resolve a Celery object."""
        pause = session.scalar(
            select(WorkflowPause)
            .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
            .where(
                *run_owner(run),
                WorkflowRun.status == WorkflowExecutionStatus.PAUSED,
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowPause.id == pause_id,
                WorkflowPause.workflow_id == run.revision.revision_id,
                WorkflowPause.resumed_at.is_(None),
            )
        )
        if not pause:
            consumed = session.scalar(
                select(WorkflowPause.id)
                .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
                .where(
                    WorkflowRun.id == run.run_id,
                    WorkflowRun.tenant_id == run.revision.tenant_id,
                    WorkflowRun.app_id == run.revision.app_id,
                    WorkflowRun.workflow_id == run.revision.revision_id,
                    WorkflowRun.created_by == run.end_user_id,
                    WorkflowPause.id == pause_id,
                    WorkflowPause.resumed_at.is_not(None),
                )
            )
            if consumed:
                raise RunConflictError("Scheduling pause already consumed")
        if not pause or not is_standalone_pause_key(pause.state_object_key):
            raise MissingPublicationError("Scheduling pause unavailable")
        return pause

    def claim_pause(
        self,
        run: Run,
        pause_id: str,
        pause_type: str,
        owner: RunnerOwner | None = None,
        *,
        secret_handle_fn: SecretHandleFn | None = None,
    ) -> StandaloneResume:
        """Verify stored bytes before claiming. Only one caller can rotate the attempt and resume the old revision."""
        key, state, nids, fids = self._load_checkpoint(run, pause_id, pause_type)
        successor = replace(run, attempt_id=str(uuid4()))
        with self._sessions.begin() as session:
            publication = self._publications.scheduling_graph(session, run)
            pause = self._pending(session, run, pause_id)
            if pause.state_object_key != key:
                raise RunConflictError("Scheduling checkpoint replaced")
            approvals_list, environment = self._resume_inputs(session, run, state, nids, fids, secret_handle_fn)
            self._resume_attempt(session, run, pause, successor, owner)
            entity = state.get_generate_entity()
            turn = None
            if isinstance(entity, AdvancedChatAppGenerateEntity):
                turn = _chat_message(session, run)
                if turn.conversation_id != entity.conversation_id:
                    raise RunConflictError("Chat approval conversation changed")
                turn.status = MessageStatus.NORMAL
            approval = approvals_list[0] if approvals_list else None
            return StandaloneResume(
                successor,
                state.serialized_graph_runtime_state.encode(),
                state.last_seq,
                publication,
                approval,
                approvals=tuple(approvals_list),
                conversation_id=turn.conversation_id if turn else "",
                message_id=turn.id if turn else "",
                previous_answer=turn.answer if turn else "",
                response_stream_filter_state=state.serialized_response_stream_filter_state or "",
                environment=environment,
            )

    def _load_checkpoint(
        self, run: Run, pause_id: str, pause_type: str
    ) -> tuple[str, StandaloneCheckpoint, list[str], list[str]]:
        with self._sessions() as session:
            key = self._pending(session, run, pause_id).state_object_key
            self._publications.scheduling_graph(session, run)
        data = storage.load(key)
        if key != _checkpoint_key(pause_id, data):
            raise RunConflictError("Corrupt scheduling checkpoint")
        state = StandaloneCheckpoint.model_validate_json(data)
        nids = list(state.node_ids) if state.node_ids else ([state.node_id] if state.node_id else [])
        fids = list(state.form_ids) if state.form_ids else ([state.form_id] if state.form_id else [])
        if len(nids) != len(fids):
            raise RunConflictError("Corrupt approval checkpoint")
        if pause_type != (PauseType.HITL_REQUIRED if nids else PauseType.SCHEDULED_PAUSE):
            raise UnsupportedWorkflowError("Mismatched pause type")
        return key, state, nids, fids

    @staticmethod
    def _resume_inputs(
        session: Session,
        run: Run,
        state: StandaloneCheckpoint,
        nids: list[str],
        fids: list[str],
        secret_handle_fn: SecretHandleFn | None,
    ) -> tuple[list[ApprovalOutcome], bytes]:
        approvals_list: list[ApprovalOutcome] = []
        snap = RuntimeState.from_snapshot(state.serialized_graph_runtime_state)
        if not external_waits_ready(
            session,
            _external_waits(snap),
            tenant_id=run.revision.tenant_id,
            app_id=run.revision.app_id,
            run_id=run.run_id,
            user_id=run.end_user_id,
        ):
            raise RunConflictError("External invocation still pending")
        workflow = session.scalar(
            select(Workflow).where(
                Workflow.id == run.revision.revision_id,
                Workflow.tenant_id == run.revision.tenant_id,
                Workflow.app_id == run.revision.app_id,
            )
        )
        if workflow is None:
            raise MissingPublicationError("Resume workflow unavailable")
        if nids:
            for nid, fid in zip(nids, fids, strict=True):
                frame = approval_frame(snap, nid)
                approval_source_graph(session, run.revision, workflow.graph, frame)
                approvals_list.append(settled_approval(session, run, nid, frame.execution_id, fid))
        environment = execution_environment(workflow, secret_handle_fn)
        return approvals_list, environment

    def _resume_attempt(
        self, session: Session, run: Run, pause: WorkflowPause, successor: Run, owner: RunnerOwner | None
    ) -> None:
        self._transition(
            session, run, WorkflowExecutionStatus.PAUSED, WorkflowExecutionStatus.RUNNING, successor=successor
        )
        pause.resumed_at = naive_utc_now()
        session.execute(
            update(WorkflowTriggerLog)
            .where(
                WorkflowTriggerLog.workflow_run_id == run.run_id,
                WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                WorkflowTriggerLog.app_id == run.revision.app_id,
                WorkflowTriggerLog.status == WorkflowTriggerStatus.PAUSED,
            )
            .values(status=WorkflowTriggerStatus.RUNNING)
        )
        upsert_route(session, successor, owner)

    def cancel_pause(self, run: Run, pause_id: str) -> None:
        """Stop a pending standalone pause once. Retain the consumed snapshot for normal pruning."""
        with self._sessions.begin() as session:
            meta = session.execute(
                select(
                    WorkflowRun.created_by_role, WorkflowRun.version, WorkflowRun.triggered_from, WorkflowRun.status
                ).where(*run_owner(run))
            ).one_or_none()
            if meta is None:
                raise MissingPublicationError("Scheduling pause unavailable")
            # The API may have already committed the owner-scoped stop and pruned its pause.
            if meta.status == WorkflowExecutionStatus.STOPPED:
                return
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=meta.created_by_role,
                version=meta.version,
                triggered_from=meta.triggered_from,
            )
            pause = self._pending(session, run, pause_id)
            self._transition(session, run, WorkflowExecutionStatus.PAUSED, WorkflowExecutionStatus.STOPPED)
            pause.resumed_at = naive_utc_now()
