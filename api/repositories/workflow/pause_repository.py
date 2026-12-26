"""SQL transactions for workflow pause, resume, and persisted control state.

These records are required regardless of the configured execution log backend.
"""

import json
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, cast, override

from pydantic import ValidationError
from sqlalchemy import and_, delete, null, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, load_only, selectinload, sessionmaker

from core.workflow.human_input_forms import load_form_tokens_by_form_id
from core.workflow.human_input_policy import HumanInputSurface
from core.workflow.nodes.human_input.entities import FormDefinition
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input.pause_reason import (
    HumanInputRequired,
)
from core.workflow.nodes.human_input.pause_reason import (
    PauseReason as DifyPauseReason,
)
from core.workflow.nodes.human_input.session_binding import default_session_binding
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.entities.pause_reason import (
    HitlRequired,  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
    PauseReasonType,
)
from graphon.entities.pause_reason import (
    PauseReason as GraphonPauseReason,
)
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus, WorkflowType
from libs.datetime_utils import naive_utc_now
from models import Message
from models.enums import MessageStatus
from models.human_input import HumanInputForm, HumanInputFormRecipient
from models.human_input_v2 import HumanInputForm as HumanInputV2Form
from models.workflow import WorkflowNodeExecutionModel, WorkflowPause, WorkflowPauseReason, WorkflowRun
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.workflow.run_entities import (
    WorkflowPauseEntity,
    WorkflowRunPauseRecord,
)
from services.workflow.run_repository import (
    WorkflowPauseStoppedError,
    WorkflowRunNotPausedError,
    WorkflowTaskOwnerMismatchError,
)

logger = logging.getLogger(__name__)
_HITL_REASON_TYPES = frozenset({PauseReasonType.LEGACY_HUMAN_INPUT_REQUIRED, PauseReasonType.HITL_REQUIRED})


class _WorkflowRunError(Exception):
    pass


def _build_human_input_required_reason(
    reason_model: WorkflowPauseReason,
    form_model: HumanInputForm | None,
    recipients: Sequence[HumanInputFormRecipient] = (),
) -> HumanInputRequired:
    form_content = ""
    inputs = []
    actions = []
    resolved_default_values: dict[str, Any] = {}
    node_title = "Human Input"
    form_id = reason_model.form_id
    node_id = reason_model.node_id
    if form_model is not None:
        form_id = form_model.id
        node_id = node_id or form_model.node_id
        try:
            definition_payload = json.loads(form_model.form_definition)
            if "expiration_time" not in definition_payload:
                definition_payload["expiration_time"] = form_model.expiration_time
            definition = FormDefinition.model_validate(definition_payload)
        except ValidationError:
            definition = None

        if definition is not None:
            form_content = form_model.rendered_content or definition.rendered_content or definition.form_content
            inputs = list(definition.inputs)
            actions = list(definition.user_actions)
            resolved_default_values = dict(definition.default_values)
            node_title = definition.node_title or node_title

    reason = HumanInputRequired(
        form_id=form_id,
        form_content=form_content,
        inputs=inputs,
        actions=actions,
        node_id=node_id,
        node_title=node_title,
        resolved_default_values=resolved_default_values,
    )
    return reason


def _to_dify_pause_reason(reason_model: WorkflowPauseReason) -> DifyPauseReason:
    """Map persisted pause reasons onto the Dify-facing repository contract."""
    if reason_model.type_ in _HITL_REASON_TYPES:
        return _build_human_input_required_reason(reason_model, None)
    return cast("DifyPauseReason", reason_model.to_entity())


class WorkflowPauseRepository:
    def __init__(self, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker

    def create_workflow_pause(
        self,
        workflow_run_id: str,
        state_owner_user_id: str,
        state: str,
        pause_reasons: Sequence[GraphonPauseReason | DifyPauseReason],
    ) -> WorkflowPauseEntity:
        """
        Create a new workflow pause state.

        Creates a pause state for a workflow run, storing the current execution
        state and marking the workflow as paused. This is used when a workflow
        needs to be suspended and later resumed.

        Args:
            workflow_run_id: Identifier of the workflow run to pause
            state_owner_user_id: User ID who owns the pause state for file storage
            state: Serialized workflow execution state (JSON string)

        Returns:
            RepositoryWorkflowPauseEntity representing the created pause state

        Raises:
            ValueError: If workflow_run_id is invalid or workflow run doesn't exist
            RuntimeError: If workflow is already paused or in invalid state
        """
        # Do not hold a database transaction during object storage upload.
        # The subsequent run lock checks durable stop intent before publishing pause.
        state_obj_key = f"workflow-state-{uuid.uuid4()}.json"
        storage.save(state_obj_key, state.encode())
        previous_state_object_key: str | None = None
        try:
            previous_pause_model_query = select(WorkflowPause).where(WorkflowPause.workflow_run_id == workflow_run_id)
            with self._session_maker() as session, session.begin():
                # Get the workflow run
                workflow_run = session.scalar(
                    select(WorkflowRun).where(WorkflowRun.id == workflow_run_id).with_for_update()
                )
                if workflow_run is None:
                    raise ValueError(f"WorkflowRun not found: {workflow_run_id}")

                if workflow_run.stop_requested_at is not None or workflow_run.status == WorkflowExecutionStatus.STOPPED:
                    raise WorkflowPauseStoppedError(f"Workflow stopped while persisting pause: {workflow_run_id}")

                # Check if workflow is in RUNNING status
                # TODO(QuantumGhost): It seems that the persistence of `WorkflowRun.status`
                # happens before the execution of GraphLayer
                if workflow_run.status not in {WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.PAUSED}:
                    raise _WorkflowRunError(
                        f"Only WorkflowRun with RUNNING or PAUSED status can be paused, "
                        f"workflow_run_id={workflow_run_id}, current_status={workflow_run.status}"
                    )
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=workflow_run.tenant_id,
                    current_payloads=(state,),
                )
                #
                previous_pause = session.scalars(previous_pause_model_query).first()
                if previous_pause:
                    previous_state_object_key = previous_pause.state_object_key
                    self._stage_pause_model_deletion(session, previous_pause)
                    # we need to flush here to ensure that the old one is actually deleted.
                    session.flush()

                # Create the pause record
                pause_model = WorkflowPause(
                    workflow_id=workflow_run.workflow_id,
                    workflow_run_id=workflow_run.id,
                    state_object_key=state_obj_key,
                )
                pause_reason_models = [
                    WorkflowPauseReason.from_entity(pause_id=pause_model.id, pause_reason=reason)
                    for reason in pause_reasons
                    if (
                        isinstance(reason, HumanInputRequired)
                        and reason.form_version == "1"
                        # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
                        or isinstance(reason, HitlRequired)
                        and default_session_binding.resolve_form_id_from_session_id(session_id=reason.session_id)[0]
                        == "1"
                    )
                ]

                # Update workflow run status
                workflow_run.status = WorkflowExecutionStatus.PAUSED

                # Save everything in a transaction
                session.add(pause_model)
                session.add(workflow_run)
                session.add_all(pause_reason_models)

                logger.info("Created workflow pause %s for workflow run %s", pause_model.id, workflow_run_id)
                pause_entity = _PrivateWorkflowPauseEntity(pause_model=pause_model)
        except Exception:
            published = self._is_pause_state_published(workflow_run_id, state_obj_key)
            if published is False:
                self._delete_pause_state_object(
                    state_obj_key,
                    message="Failed to clean up unpublished workflow pause state",
                    workflow_run_id=workflow_run_id,
                )
            elif published is True and previous_state_object_key is not None:
                self._delete_pause_state_object(
                    previous_state_object_key,
                    message="Failed to clean up replaced workflow pause state",
                    workflow_run_id=workflow_run_id,
                )
            elif published is None:
                logger.warning(
                    "Preserving workflow pause state after an uncertain database commit, "
                    "workflow_run_id=%s, object_key=%s",
                    workflow_run_id,
                    state_obj_key,
                )
            raise

        if previous_state_object_key is not None:
            self._delete_pause_state_object(
                previous_state_object_key,
                message="Failed to clean up replaced workflow pause state",
                workflow_run_id=workflow_run_id,
            )
        return pause_entity

    def _is_pause_state_published(self, workflow_run_id: str, state_object_key: str) -> bool | None:
        """Check a failed commit without treating an unavailable database as a rollback."""
        try:
            with self._session_maker() as session:
                current_key = session.scalar(
                    select(WorkflowPause.state_object_key).where(WorkflowPause.workflow_run_id == workflow_run_id)
                )
        except Exception:
            logger.exception(
                "Could not determine whether workflow pause state was published, workflow_run_id=%s",
                workflow_run_id,
            )
            return None
        return current_key == state_object_key

    def _is_pause_state_still_referenced(self, pause_id: str, state_object_key: str) -> bool | None:
        """Check a failed deletion without guessing whether its commit succeeded."""
        try:
            with self._session_maker() as session:
                current_key = session.scalar(select(WorkflowPause.state_object_key).where(WorkflowPause.id == pause_id))
        except Exception:
            logger.exception("Could not determine whether workflow pause deletion committed, pause_id=%s", pause_id)
            return None
        return current_key == state_object_key

    @staticmethod
    def _delete_pause_state_object(state_object_key: str, *, message: str, workflow_run_id: str) -> None:
        try:
            storage.delete(state_object_key)
        except Exception:
            logger.exception(
                "%s, workflow_run_id=%s, object_key=%s",
                message,
                workflow_run_id,
                state_object_key,
            )

    def _get_reasons_by_pause_id(self, session: Session, pause_id: str):
        reason_stmt = select(WorkflowPauseReason).where(WorkflowPauseReason.pause_id == pause_id)
        pause_reason_models = session.scalars(reason_stmt).all()
        return pause_reason_models

    def get_legacy_pause_reasons(self, session: Session, pause_id: str) -> list[DifyPauseReason]:
        """Load V1 presentation for an already-authorized pause."""
        return self._hydrate_pause_reasons(session, self._get_reasons_by_pause_id(session, pause_id))

    def get_legacy_form_tokens(self, session: Session, *, form_ids: Sequence[str]) -> dict[str, str]:
        return load_form_tokens_by_form_id(form_ids, session=session, surface=HumanInputSurface.CONSOLE)

    def bind_workflow_task(self, *, tenant_id: str, app_id: str, workflow_run_id: str, task_id: str) -> None:
        """Bind a task only when the identified run belongs to the supplied tenant and app.

        The conditional write commits in one transaction and preserves the first binding.
        Missing, out-of-scope, or already-bound runs are unchanged; database failures roll back.
        """
        with self._session_maker() as session, session.begin():
            session.execute(
                update(WorkflowRun)
                .where(
                    WorkflowRun.id == workflow_run_id,
                    # Keep owner checks together so PostgreSQL can use the run's primary key instead of
                    # underestimating the tenant/app composite index when their values are correlated.
                    and_(WorkflowRun.tenant_id == tenant_id, WorkflowRun.app_id == app_id).is_(True),
                    WorkflowRun.task_id.is_(None),
                )
                .values(task_id=task_id)
            )

    def list_legacy_workflow_pauses(
        self,
        *,
        tenant_id: str,
        app_id: str,
        owner: tuple[CreatorUserRole, str] | None,
        after_id: str | None,
        limit: int,
    ) -> Sequence[tuple[WorkflowRun, WorkflowPauseEntity]]:
        stmt = (
            select(WorkflowRun, WorkflowPause)
            .select_from(WorkflowPause)
            .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
            .options(
                load_only(
                    WorkflowRun.id,
                    WorkflowRun.tenant_id,
                    WorkflowRun.app_id,
                    WorkflowRun.task_id,
                    WorkflowRun.status,
                    WorkflowRun.created_by,
                    WorkflowRun.created_by_role,
                )
            )
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.app_id == app_id,
                WorkflowRun.task_id.is_(None),
                WorkflowRun.type.in_([WorkflowType.WORKFLOW, WorkflowType.CHAT]),
                WorkflowRun.status == WorkflowExecutionStatus.PAUSED,
                WorkflowPause.resumed_at.is_(None),
            )
            .order_by(WorkflowPause.id)
            .limit(limit)
        )
        if owner is not None:
            stmt = stmt.where(WorkflowRun.created_by_role == owner[0], WorkflowRun.created_by == owner[1])
        if after_id is not None:
            stmt = stmt.where(WorkflowPause.id > after_id)
        with self._session_maker() as session:
            return [
                (run, _PrivateWorkflowPauseEntity(pause_model=pause)) for run, pause in session.execute(stmt).tuples()
            ]

    def backfill_workflow_pause_task_id(
        self,
        *,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str,
        pause_id: str,
        task_id: str,
    ) -> bool:
        current_pause = select(WorkflowPause.workflow_run_id).where(
            WorkflowPause.id == pause_id,
            WorkflowPause.workflow_run_id == workflow_run_id,
            WorkflowPause.resumed_at.is_(None),
        )
        with self._session_maker() as session, session.begin():
            result = session.execute(
                update(WorkflowRun)
                .where(
                    WorkflowRun.id.in_(current_pause),
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.status == WorkflowExecutionStatus.PAUSED,
                    WorkflowRun.task_id.is_(None),
                )
                .values(task_id=task_id)
            )
            return cast(CursorResult, result).rowcount == 1

    def has_active_workflow_pause(
        self,
        session: Session,
        *,
        tenant_id: str,
        app_id: str,
        run_id: str,
    ) -> bool:
        active_pause = (
            select(WorkflowPause.id)
            .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.app_id == app_id,
                WorkflowRun.id == run_id,
                WorkflowPause.resumed_at.is_(None),
            )
            .exists()
        )
        return session.scalar(select(active_pause)) is True

    def _hydrate_pause_reasons(
        self,
        session: Session,
        pause_reason_models: Sequence[WorkflowPauseReason],
    ) -> list[DifyPauseReason]:
        form_ids = [
            reason.form_id for reason in pause_reason_models if reason.type_ in _HITL_REASON_TYPES and reason.form_id
        ]
        form_models: dict[str, HumanInputForm] = {}
        if form_ids:
            form_stmt = select(HumanInputForm).where(HumanInputForm.id.in_(form_ids))
            for form in session.scalars(form_stmt).all():
                form_models[form.id] = form
        recipients_by_form_id: dict[str, list[HumanInputFormRecipient]] = {}
        if form_ids:
            recipient_stmt = select(HumanInputFormRecipient).where(HumanInputFormRecipient.form_id.in_(form_ids))
            for recipient in session.scalars(recipient_stmt).all():
                recipients_by_form_id.setdefault(recipient.form_id, []).append(recipient)

        pause_reasons: list[DifyPauseReason] = []
        for reason in pause_reason_models:
            if reason.type_ in _HITL_REASON_TYPES:
                form_model = form_models.get(reason.form_id)
                pause_reasons.append(
                    _build_human_input_required_reason(
                        reason,
                        form_model,
                        recipients_by_form_id.get(reason.form_id, ()),
                    )
                )
            else:
                pause_reasons.append(_to_dify_pause_reason(reason))
        return pause_reasons

    def get_workflow_pause(
        self,
        workflow_run_id: str,
    ) -> WorkflowPauseEntity | None:
        """
        Get an existing workflow pause state.

        Retrieves the pause state for a specific workflow run if it exists.
        Used to check if a workflow is paused and to retrieve its saved state.

        Args:
            workflow_run_id: Identifier of the workflow run to get pause state for

        Returns:
            RepositoryWorkflowPauseEntity if pause state exists, None otherwise

        Raises:
            ValueError: If workflow_run_id is invalid
        """
        with self._session_maker() as session:
            # Only the run's existence and pause relationship are needed here.
            # Snapshot reconnects already loaded its graph, inputs, and outputs.
            stmt = (
                select(WorkflowRun)
                .options(load_only(WorkflowRun.id, raiseload=True), selectinload(WorkflowRun.pause))
                .where(WorkflowRun.id == workflow_run_id)
            )
            workflow_run = session.scalar(stmt)

            if workflow_run is None:
                raise ValueError(f"WorkflowRun not found: {workflow_run_id}")

            pause_model = workflow_run.pause
            if pause_model is None:
                return None
            pause_reason_models = self._get_reasons_by_pause_id(session, pause_model.id)
            pause_reasons = self._hydrate_pause_reasons(session, pause_reason_models)

        return _PrivateWorkflowPauseEntity(
            pause_model=pause_model,
            reason_models=pause_reason_models,
            pause_reasons=pause_reasons,
        )

    def get_pause_record(
        self,
        session: Session,
        *,
        workspace_id: str,
        workflow_run_id: str,
    ) -> WorkflowRunPauseRecord | None:
        stmt = (
            select(WorkflowRun)
            .options(selectinload(WorkflowRun.pause))
            .where(
                WorkflowRun.tenant_id == workspace_id,
                WorkflowRun.id == workflow_run_id,
            )
        )
        workflow_run = session.scalar(stmt)
        if workflow_run is None:
            return None
        pause_model = workflow_run.pause if workflow_run.status == WorkflowExecutionStatus.PAUSED else None
        return WorkflowRunPauseRecord(
            status=workflow_run.status,
            pause=_PrivateWorkflowPauseEntity(pause_model=pause_model) if pause_model is not None else None,
        )

    def stop_paused_workflow_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        owner: tuple[CreatorUserRole, str] | None,
    ) -> WorkflowRun | None:
        """Terminate an admitted app's paused task and invalidate pending v1/v2 forms.

        ``owner=None`` preserves app-scoped Workflow API cancellation. Chat
        callers supply the initiating account or end user. The run lock is also
        taken by resume, so a stopped run cannot be changed back to running.
        """
        stmt = (
            select(WorkflowRun)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.app_id == app_id,
                WorkflowRun.task_id == task_id,
            )
            .with_for_update(of=WorkflowRun)
        )
        with self._session_maker(expire_on_commit=False) as session, session.begin():
            workflow_run = session.scalar(stmt)
            if workflow_run is None:
                return None
            if owner is not None and (workflow_run.created_by_role, workflow_run.created_by) != owner:
                raise WorkflowTaskOwnerMismatchError()
            already_stopped = (
                workflow_run.status == WorkflowExecutionStatus.STOPPED and workflow_run.stop_requested_at is not None
            )
            if not already_stopped and workflow_run.status not in (
                WorkflowExecutionStatus.RUNNING,
                WorkflowExecutionStatus.PAUSED,
            ):
                return None
            if workflow_run.stop_requested_at is None:
                workflow_run.stop_requested_at = naive_utc_now()
            if workflow_run.status == WorkflowExecutionStatus.RUNNING:
                # A resumed attempt may not have recreated its Redis ownership
                # cache yet. Preserve this durable admission so stop can still
                # arm its command channel during that handoff.
                return workflow_run
            pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == workflow_run.id))
            if not already_stopped:
                workflow_run.status = WorkflowExecutionStatus.STOPPED
                workflow_run.error = "User requested stop"
                workflow_run.finished_at = naive_utc_now()
            finished_at = workflow_run.finished_at or naive_utc_now()
            session.execute(
                update(Message)
                .where(
                    Message.app_id == app_id,
                    Message.workflow_run_id == workflow_run.id,
                    Message.status == MessageStatus.PAUSED,
                )
                .values(status=MessageStatus.NORMAL)
            )
            # Nested Workflow Tool forms share their root run ID. The admitted
            # run establishes ownership before these dependent rows are changed.
            session.execute(
                update(HumanInputForm)
                .where(
                    HumanInputForm.tenant_id == tenant_id,
                    HumanInputForm.workflow_run_id == workflow_run.id,
                    HumanInputForm.status == HumanInputFormStatus.WAITING,
                )
                .values(status=HumanInputFormStatus.EXPIRED)
            )
            session.execute(
                update(HumanInputV2Form)
                .where(
                    HumanInputV2Form.tenant_id == tenant_id,
                    HumanInputV2Form.app_id == app_id,
                    HumanInputV2Form.workflow_run_id == workflow_run.id,
                    HumanInputV2Form.status == HumanInputFormStatus.WAITING,
                )
                .values(status=HumanInputFormStatus.EXPIRED, updated_at=finished_at)
            )
            unfinished_nodes = session.scalars(
                select(WorkflowNodeExecutionModel).where(
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    WorkflowNodeExecutionModel.workflow_run_id == workflow_run.id,
                    WorkflowNodeExecutionModel.status.in_(
                        [
                            WorkflowNodeExecutionStatus.RUNNING,
                            WorkflowNodeExecutionStatus.PAUSED,
                            WorkflowNodeExecutionStatus.RETRY,
                        ]
                    ),
                )
            )
            for node in unfinished_nodes:
                node.status = WorkflowNodeExecutionStatus.FAILED
                node.error = workflow_run.error
                node.finished_at = finished_at
                node.elapsed_time = max((finished_at - node.created_at).total_seconds(), 0.0)
            state_object_key = pause.state_object_key if pause is not None else None
            if pause is not None:
                session.execute(delete(WorkflowPauseReason).where(WorkflowPauseReason.pause_id == pause.id))
                session.delete(pause)

        # Storage is external I/O; a cleanup failure must not undo cancellation.
        if state_object_key is not None:
            try:
                storage.delete(state_object_key)
            except Exception:
                logger.exception("Failed to delete stopped workflow state, workflow_run_id=%s", workflow_run.id)
        return workflow_run

    def fail_workflow_pause(
        self,
        *,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str,
        pause_id: str,
        error: str,
    ) -> WorkflowRun | None:
        with self._session_maker(expire_on_commit=False) as session, session.begin():
            workflow_run = session.scalar(
                select(WorkflowRun)
                .options(selectinload(WorkflowRun.pause))
                .where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.id == workflow_run_id,
                )
                .with_for_update()
            )
            if workflow_run is None or workflow_run.status != WorkflowExecutionStatus.PAUSED:
                return None
            pause = workflow_run.pause
            if pause is None or pause.id != pause_id or pause.resumed_at is not None:
                return None
            workflow_run.status = WorkflowExecutionStatus.FAILED
            workflow_run.error = error
            workflow_run.finished_at = naive_utc_now()
            return workflow_run

    def resume_workflow_pause(
        self,
        workflow_run_id: str,
        pause_entity: WorkflowPauseEntity,
        *,
        before_resume: Callable[[], None] | None = None,
    ) -> WorkflowPauseEntity:
        """
        Resume a paused workflow.

        Marks a paused workflow as resumed, clearing the pause state and
        returning the workflow to running status. Returns the pause entity
        that was resumed.

        Args:
            workflow_run_id: Identifier of the workflow run to resume
            pause_entity: The pause entity to resume

        Returns:
            RepositoryWorkflowPauseEntity representing the resumed pause state

        Raises:
            ValueError: If workflow_run_id is invalid
            RuntimeError: If workflow is not paused or already resumed
        """
        with self._session_maker() as session, session.begin():
            # Get the workflow run with pause
            stmt = (
                select(WorkflowRun)
                .options(selectinload(WorkflowRun.pause))
                .where(WorkflowRun.id == workflow_run_id)
                .with_for_update()
            )
            workflow_run = session.scalar(stmt)

            if workflow_run is None:
                raise ValueError(f"WorkflowRun not found: {workflow_run_id}")

            if workflow_run.status != WorkflowExecutionStatus.PAUSED or workflow_run.stop_requested_at is not None:
                raise WorkflowRunNotPausedError(
                    f"WorkflowRun is not in PAUSED status, workflow_run_id={workflow_run_id}, "
                    f"current_status={workflow_run.status}"
                )
            pause_model = workflow_run.pause
            if pause_model is None:
                raise _WorkflowRunError(f"No pause state found for workflow run: {workflow_run_id}")

            if pause_model.id != pause_entity.id:
                raise _WorkflowRunError(
                    "different id in WorkflowPause and WorkflowPauseEntity, "
                    f"WorkflowPause.id={pause_model.id}, "
                    f"WorkflowPauseEntity.id={pause_entity.id}"
                )

            if pause_model.resumed_at is not None:
                raise _WorkflowRunError(f"Cannot resume an already resumed pause, pause_id={pause_model.id}")

            if before_resume is not None:
                before_resume()

            # Mark as resumed
            pause_model.resumed_at = naive_utc_now()
            workflow_run.status = WorkflowExecutionStatus.RUNNING

            session.add(pause_model)
            session.add(workflow_run)

            logger.info("Resumed workflow pause %s for workflow run %s", pause_model.id, workflow_run_id)

            return _PrivateWorkflowPauseEntity(
                pause_model=pause_model,
            )

    def delete_workflow_pause(
        self,
        pause_entity: WorkflowPauseEntity,
    ) -> None:
        """
        Delete a workflow pause state.

        Removes the pause record for a workflow run and attempts to delete its
        stored state file. Used for cleanup operations when a paused workflow
        is no longer needed.

        Args:
            pause_entity: The pause entity to delete

        Raises:
            ValueError: If pause_entity is invalid
            _WorkflowRunError: If workflow is not paused

        Note:
            Storage deletion is best-effort. If it fails, the pause record is
            still deleted and the orphaned object key is logged for cleanup.
        """
        state_object_key: str | None = None
        workflow_run_id: str | None = None
        try:
            with self._session_maker() as session, session.begin():
                # Get the pause model by ID
                pause_model = session.get(WorkflowPause, pause_entity.id)
                if pause_model is None:
                    raise _WorkflowRunError(f"WorkflowPause not found: {pause_entity.id}")
                state_object_key = pause_model.state_object_key
                workflow_run_id = pause_model.workflow_run_id
                self._stage_pause_model_deletion(session, pause_model)
        except Exception:
            if state_object_key is not None and workflow_run_id is not None:
                still_referenced = self._is_pause_state_still_referenced(pause_entity.id, state_object_key)
                if still_referenced is False:
                    self._delete_pause_state_object(
                        state_object_key,
                        message="Failed to clean up deleted workflow pause state",
                        workflow_run_id=workflow_run_id,
                    )
            raise

        assert state_object_key is not None
        assert workflow_run_id is not None
        self._delete_pause_state_object(
            state_object_key,
            message="Failed to clean up deleted workflow pause state",
            workflow_run_id=workflow_run_id,
        )

    @staticmethod
    def _stage_pause_model_deletion(session: Session, pause_model: WorkflowPause) -> None:
        session.delete(pause_model)
        logger.info("Deleted workflow pause %s for workflow run %s", pause_model.id, pause_model.workflow_run_id)

    def prune_pauses(
        self,
        expiration: datetime,
        resumption_expiration: datetime,
        limit: int | None = None,
    ) -> Sequence[str]:
        """
        Clean up expired and old pause states.

        Removes pause states that have expired (created before expiration time)
        and pause states that were resumed more than resumption_duration ago.
        This is used for maintenance and cleanup operations.

        Args:
            expiration: Remove pause states created before this time
            resumption_expiration: Remove pause states resumed before this time
            limit: maximum number of records deleted in one call

        Returns:
            a list of ids for pause records that were pruned

        Raises:
            ValueError: If parameters are invalid
        """
        _limit: int = limit or 1000
        pruned_record_ids: list[str] = []
        cond = or_(
            WorkflowPause.created_at < expiration,
            and_(
                WorkflowPause.resumed_at.is_not(null()),
                WorkflowPause.resumed_at < resumption_expiration,
            ),
        )
        # First, collect pause records to delete with their state files
        # Expired pauses (created before expiration time)
        stmt = select(WorkflowPause).where(cond).limit(_limit)

        with self._session_maker(expire_on_commit=False) as session:
            # Old resumed pauses (resumed more than resumption_duration ago)

            # Get all records to delete
            pauses_to_delete = session.scalars(stmt).all()

        # Delete state files from storage
        for pause in pauses_to_delete:
            with self._session_maker(expire_on_commit=False) as session, session.begin():
                # todo: this issues a separate query for each WorkflowPause record.
                # consider batching this lookup.
                try:
                    storage.delete(pause.state_object_key)
                    logger.info(
                        "Deleted state object for pause, pause_id=%s, object_key=%s",
                        pause.id,
                        pause.state_object_key,
                    )
                except Exception:
                    logger.exception(
                        "Failed to delete state file for pause, pause_id=%s, object_key=%s",
                        pause.id,
                        pause.state_object_key,
                    )
                    continue
                session.delete(pause)
                pruned_record_ids.append(pause.id)
                logger.info(
                    "workflow pause records deleted, id=%s, resumed_at=%s",
                    pause.id,
                    pause.resumed_at,
                )

        return pruned_record_ids


class _PrivateWorkflowPauseEntity(WorkflowPauseEntity):
    """
    Private implementation of WorkflowPauseEntity for SQLAlchemy repository.

    This implementation is internal to the repository layer and provides
    the concrete implementation of the WorkflowPauseEntity interface.
    """

    def __init__(
        self,
        *,
        pause_model: WorkflowPause,
        reason_models: Sequence[WorkflowPauseReason] = (),
        pause_reasons: Sequence[DifyPauseReason] | None = None,
        human_input_form: Sequence = (),
    ) -> None:
        self._pause_model = pause_model
        self._reason_models = reason_models
        self._pause_reasons = pause_reasons
        self._cached_state: bytes | None = None
        self._human_input_form = human_input_form

    @property
    @override
    def id(self) -> str:
        return self._pause_model.id

    @property
    @override
    def workflow_execution_id(self) -> str:
        return self._pause_model.workflow_run_id

    @override
    def get_state(self) -> bytes:
        """
        Retrieve the serialized workflow state from storage.

        Returns:
            Mapping[str, Any]: The workflow state as a dictionary

        Raises:
            FileNotFoundError: If the state file cannot be found
            IOError: If there are issues reading the state file
            _Workflow: If the state cannot be deserialized properly
        """
        if self._cached_state is not None:
            return self._cached_state

        # Load the state from storage
        state_data = storage.load(self._pause_model.state_object_key)
        self._cached_state = state_data
        return state_data

    @property
    @override
    def resumed_at(self) -> datetime | None:
        return self._pause_model.resumed_at

    @override
    def get_pause_reasons(self) -> Sequence[DifyPauseReason]:
        if self._pause_reasons is not None:
            return list(self._pause_reasons)
        return [_to_dify_pause_reason(reason) for reason in self._reason_models]

    @property
    @override
    def paused_at(self) -> datetime:
        return self._pause_model.created_at
