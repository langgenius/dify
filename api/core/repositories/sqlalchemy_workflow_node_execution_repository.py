"""
SQLAlchemy implementation of the WorkflowNodeExecutionRepository.
"""

import dataclasses
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, override

import psycopg2.errors
from sqlalchemy import and_, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from tenacity import before_sleep_log, retry, retry_if_exception, stop_after_attempt

from configs import dify_config
from core.workflow.node_execution import WorkflowNodeExecution as DifyWorkflowNodeExecution
from core.workflow.node_execution_process_data import keep_agent_and_tool_ids
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.entities import WorkflowNodeExecution
from graphon.enums import WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from libs.uuid_utils import uuidv7
from models import (
    Account,
    EndUser,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
)
from models.enums import ExecutionOffLoadType
from models.model import UploadFile
from models.workflow import WorkflowNodeExecutionOffload
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from repositories.workflow_run_control import apply_workflow_stop_to_node, get_stopped_workflow_run
from services.entities.upload_file import FileUploadActor
from services.file_reference_parser import trusted_upload_file_ids
from services.file_service import UploadFileCreator
from services.variable_truncator import VariableTruncator
from services.workflow.persistence import WorkflowNodeExecutionRepository

logger = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class _InputsOutputsTruncationResult:
    truncated_value: Mapping[str, Any]
    offload: WorkflowNodeExecutionOffload


class SQLAlchemyWorkflowNodeExecutionRepository(WorkflowNodeExecutionRepository):
    """
    SQLAlchemy implementation of the WorkflowNodeExecutionRepository interface.

    This implementation supports multi-tenancy by filtering operations based on tenant_id.
    Each method creates its own session, handles the transaction, and commits changes
    to the database. This prevents long-running connections in the workflow core.

    This implementation also includes an in-memory cache for node executions to improve
    performance by reducing database queries.
    """

    def __init__(
        self,
        session_factory: sessionmaker | Engine,
        tenant_id: str,
        user: Account | EndUser,
        app_id: str | None,
        triggered_from: WorkflowNodeExecutionTriggeredFrom | None,
        files: UploadFileCreator,
    ):
        """
        Initialize the repository with a SQLAlchemy sessionmaker or engine and context information.

        Args:
            session_factory: SQLAlchemy sessionmaker or engine for creating sessions
            tenant_id: Tenant that owns the workflow node execution
            user: Account or EndUser used for creator attribution
            app_id: App ID for filtering by application (can be None)
            triggered_from: Source of the execution trigger (SINGLE_STEP or WORKFLOW_RUN)
            files: Upload capability for oversized execution payloads
        """
        # If an engine is provided, create a sessionmaker from it
        match session_factory:
            case Engine():
                self._session_factory = sessionmaker(bind=session_factory, expire_on_commit=False)
            case sessionmaker():
                self._session_factory = session_factory
            case _:
                raise ValueError(
                    f"Invalid session_factory type {type(session_factory).__name__}; expected sessionmaker or Engine"
                )

        if not tenant_id:
            raise ValueError("tenant_id is required")
        self._tenant_id = tenant_id

        # Store app context
        self._app_id = app_id

        # Extract user context
        self._triggered_from = triggered_from
        self._creator_user_id = user.id
        self._user = user  # Store the user object directly

        # Determine user role based on user type
        self._creator_user_role = CreatorUserRole.ACCOUNT if isinstance(user, Account) else CreatorUserRole.END_USER
        self._file_actor = FileUploadActor(
            id=user.id,
            creator_role=CreatorUserRole.ACCOUNT if isinstance(user, Account) else CreatorUserRole.END_USER,
        )
        self._files = files

        # Initialize in-memory cache for node executions
        self._node_execution_cache: dict[str, WorkflowNodeExecutionModel] = {}

    @override
    def for_workflow_tool(self, app_id: str) -> "SQLAlchemyWorkflowNodeExecutionRepository":
        return SQLAlchemyWorkflowNodeExecutionRepository(
            session_factory=self._session_factory,
            tenant_id=self._tenant_id,
            user=self._user,
            app_id=app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
            files=self._files,
        )

    def _create_truncator(self) -> VariableTruncator:
        return VariableTruncator(
            max_size_bytes=dify_config.WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE,
            array_element_limit=dify_config.WORKFLOW_VARIABLE_TRUNCATION_ARRAY_LENGTH,
            string_length_limit=dify_config.WORKFLOW_VARIABLE_TRUNCATION_STRING_LENGTH,
        )

    def _to_domain_model(self, db_model: WorkflowNodeExecutionModel) -> WorkflowNodeExecution:
        """
        Convert a database model to a domain model.

        This requires the offload_data, and correspond inputs_file and outputs_file are preloaded.

        Args:
            db_model: The database model to convert. It must have `offload_data`
                  and the corresponding `inputs_file` and `outputs_file` preloaded.

        Returns:
            The domain model
        """
        # Parse JSON fields - these might be truncated versions
        inputs = db_model.inputs_dict
        process_data = db_model.process_data_dict
        outputs = db_model.outputs_dict
        metadata = {WorkflowNodeExecutionMetadataKey(k): v for k, v in db_model.execution_metadata_dict.items()}

        # Convert status to domain enum
        status = WorkflowNodeExecutionStatus(db_model.status)

        domain_model = DifyWorkflowNodeExecution(
            id=db_model.id,
            node_execution_id=db_model.node_execution_id,
            workflow_id=db_model.workflow_id,
            triggered_from_workflow_id=db_model.triggered_from_workflow_id,
            triggered_from_node_execution_id=db_model.triggered_from_node_execution_id,
            workflow_execution_id=db_model.workflow_run_id,
            index=db_model.index,
            predecessor_node_id=db_model.predecessor_node_id,
            node_id=db_model.node_id,
            node_type=db_model.node_type,
            title=db_model.title,
            inputs=inputs,
            process_data=process_data,
            outputs=outputs,
            status=status,
            error=db_model.error,
            elapsed_time=db_model.elapsed_time,
            metadata=metadata,
            created_at=db_model.created_at,
            finished_at=db_model.finished_at,
        )

        if not db_model.offload_data:
            return domain_model

        offload_data = db_model.offload_data
        # Store truncated versions for API responses
        # TODO: consider load content concurrently.

        input_offload = _find_first(offload_data, _filter_by_offload_type(ExecutionOffLoadType.INPUTS))
        if input_offload is not None:
            assert input_offload.file is not None
            domain_model.inputs = self._load_file(input_offload.file)
            domain_model.set_truncated_inputs(inputs)

        outputs_offload = _find_first(offload_data, _filter_by_offload_type(ExecutionOffLoadType.OUTPUTS))
        if outputs_offload is not None:
            assert outputs_offload.file is not None
            domain_model.outputs = self._load_file(outputs_offload.file)
            domain_model.set_truncated_outputs(outputs)

        process_data_offload = _find_first(offload_data, _filter_by_offload_type(ExecutionOffLoadType.PROCESS_DATA))
        if process_data_offload is not None:
            assert process_data_offload.file is not None
            domain_model.process_data = self._load_file(process_data_offload.file)
            domain_model.set_truncated_process_data(process_data)

        return domain_model

    def _load_file(self, file: UploadFile) -> Mapping[str, Any]:
        content = storage.load(file.key)
        return json.loads(content)

    @staticmethod
    def _json_encode(values: Mapping[str, Any]) -> str:
        json_converter = WorkflowRuntimeTypeConverter()
        return json.dumps(json_converter.to_json_encodable(values))

    def _to_db_model(self, domain_model: WorkflowNodeExecution) -> WorkflowNodeExecutionModel:
        """
        Convert a domain model to a database model. This copies the inputs /
        process_data / outputs from domain model directly without applying truncation.

        Args:
            domain_model: The domain model to convert

        Returns:
            The database model, without setting inputs, process_data and outputs fields.
        """
        # Use values from constructor if provided
        if not self._triggered_from:
            raise ValueError("triggered_from is required in repository constructor")
        if not self._creator_user_id:
            raise ValueError("created_by is required in repository constructor")
        if not self._creator_user_role:
            raise ValueError("created_by_role is required in repository constructor")

        converter = WorkflowRuntimeTypeConverter()

        # json_converter = WorkflowRuntimeTypeConverter()
        db_model = WorkflowNodeExecutionModel()
        db_model.id = domain_model.id
        db_model.tenant_id = self._tenant_id
        if self._app_id is not None:
            db_model.app_id = self._app_id
        db_model.workflow_id = domain_model.workflow_id
        if isinstance(domain_model, DifyWorkflowNodeExecution):
            db_model.triggered_from_workflow_id = domain_model.triggered_from_workflow_id
            db_model.triggered_from_node_execution_id = domain_model.triggered_from_node_execution_id
        db_model.triggered_from = self._triggered_from
        db_model.workflow_run_id = domain_model.workflow_execution_id
        db_model.index = domain_model.index
        db_model.predecessor_node_id = domain_model.predecessor_node_id
        db_model.node_execution_id = domain_model.node_execution_id
        db_model.node_id = domain_model.node_id
        db_model.node_type = domain_model.node_type
        db_model.title = domain_model.title
        db_model.inputs = (
            _deterministic_json_dump(converter.to_json_encodable(domain_model.inputs))
            if domain_model.inputs is not None
            else None
        )
        db_model.process_data = (
            _deterministic_json_dump(converter.to_json_encodable(domain_model.process_data))
            if domain_model.process_data is not None
            else None
        )
        db_model.outputs = (
            _deterministic_json_dump(converter.to_json_encodable(domain_model.outputs))
            if domain_model.outputs is not None
            else None
        )
        # inputs, process_data and outputs are handled below
        db_model.status = domain_model.status
        db_model.error = domain_model.error
        db_model.elapsed_time = domain_model.elapsed_time
        db_model.execution_metadata = (
            json.dumps(jsonable_encoder(domain_model.metadata)) if domain_model.metadata else None
        )
        db_model.created_at = domain_model.created_at
        db_model.created_by_role = self._creator_user_role
        db_model.created_by = self._creator_user_id
        db_model.finished_at = domain_model.finished_at

        return db_model

    def _is_duplicate_key_error(self, exception: BaseException) -> bool:
        """Check if the exception is a duplicate key constraint violation."""
        return isinstance(exception, IntegrityError) and isinstance(exception.orig, psycopg2.errors.UniqueViolation)

    def _regenerate_id_on_duplicate(self, execution: WorkflowNodeExecution, db_model: WorkflowNodeExecutionModel):
        """Regenerate UUID v7 for both domain and database models when duplicate key detected."""
        new_id = str(uuidv7())
        logger.warning(
            "Duplicate key conflict for workflow node execution ID %s, generating new UUID v7: %s", db_model.id, new_id
        )
        db_model.id = new_id
        execution.id = new_id

    def _truncate_and_upload(
        self,
        values: Mapping[str, Any] | None,
        execution_id: str,
        type_: ExecutionOffLoadType,
    ) -> _InputsOutputsTruncationResult | None:
        if values is None:
            return None

        converter = WorkflowRuntimeTypeConverter()
        json_encodable_value = converter.to_json_encodable(values)
        truncator = self._create_truncator()
        truncated_values, truncated = truncator.truncate_variable_mapping(json_encodable_value)
        if not truncated:
            return None

        value_json = _deterministic_json_dump(json_encodable_value)
        assert value_json is not None, "value_json should be not None here."

        suffix = type_.value
        upload_file = self._files.upload_file(
            actor=self._file_actor,
            tenant_id=self._tenant_id,
            filename=f"node_execution_{execution_id}_{suffix}.json",
            content=value_json.encode("utf-8"),
            mimetype="application/json",
        )
        assert self._app_id
        offload = WorkflowNodeExecutionOffload(
            tenant_id=self._tenant_id,
            app_id=self._app_id,
            node_execution_id=execution_id,
            type_=type_,
            file_id=upload_file.id,
        )
        offload.id = str(uuidv7())
        return _InputsOutputsTruncationResult(
            truncated_value=truncated_values,
            offload=offload,
        )

    @override
    def save(self, execution: WorkflowNodeExecution) -> None:
        """
        Save or update a NodeExecution domain entity to the database.

        This method serves as a domain-to-database adapter that:
        1. Converts the domain entity to its database representation
        2. Checks for existing records and updates or inserts accordingly
        3. Persists the database model, retrying with a new id on a duplicate key
        4. Maintains proper multi-tenancy by including tenant context during conversion
        5. Updates the in-memory cache for faster subsequent lookups

        Inputs, process data and outputs are stored as given. Truncation and offloading of
        large values belong to ``_save_execution_data``.

        Args:
            execution: The NodeExecution domain entity to persist
        """
        self._save(execution, with_execution_data=False)

    @override
    def save_with_execution_data(self, execution: WorkflowNodeExecution) -> None:
        """Persist a node execution together with its execution data.

        Postcondition: the stored row and its offload rows match ``save`` followed by
        ``_save_execution_data``.
        """
        writes_once = (
            execution.status not in _LIVE_STATUSES
            and not self._needs_truncation(execution.inputs)
            and not self._needs_truncation(execution.outputs)
            and self._save(execution, with_execution_data=True)
        )
        if not writes_once and self._save(execution, with_execution_data=False):
            self._save_execution_data(execution)

    def _save(self, execution: WorkflowNodeExecution, *, with_execution_data: bool) -> bool:
        """Insert or update the row for ``execution``; return whether the row was persisted."""
        # NOTE: The workflow engine triggers `save` multiple times for a single node execution:
        # when the node starts, any time it retries, and once more when it reaches a terminal state.
        # Only the final call contains the complete inputs and outputs payloads, so earlier invocations
        # must tolerate missing data without attempting to offload variables.

        # Convert domain model to database model using tenant context and other attributes
        db_model = self._to_db_model(execution)
        execution_data = execution if with_execution_data else None

        # Use tenacity for retry logic with duplicate key handling
        @retry(
            stop=stop_after_attempt(3),
            retry=retry_if_exception(self._is_duplicate_key_error),
            before_sleep=before_sleep_log(logger, logging.WARNING),
            reraise=True,
        )
        def _save_with_retry() -> bool:
            try:
                return self._persist_to_database(db_model, execution_data=execution_data)
            except IntegrityError as e:
                if self._is_duplicate_key_error(e):
                    # Generate new UUID and retry
                    self._regenerate_id_on_duplicate(execution, db_model)
                    raise  # Let tenacity handle the retry
                else:
                    # Different integrity error, don't retry
                    logger.exception("Non-duplicate key integrity error while saving workflow node execution")
                    raise

        try:
            persisted = _save_with_retry()

            # Update the in-memory cache after successful save
            if persisted and db_model.node_execution_id:
                self._node_execution_cache[db_model.node_execution_id] = db_model

        except _ExecutionDataNeedsOffloadError:
            return False
        except Exception:
            logger.exception("Failed to save workflow node execution after all retries")
            raise
        return persisted

    def _needs_truncation(self, values: Mapping[str, Any] | None) -> bool:
        """Return whether ``_save_execution_data`` would truncate and offload ``values``."""
        if values is None:
            return False
        json_encodable_value = WorkflowRuntimeTypeConverter().to_json_encodable(values)
        _, truncated = self._create_truncator().truncate_variable_mapping(json_encodable_value)
        return truncated

    def _apply_execution_data(self, db_model: WorkflowNodeExecutionModel, execution: WorkflowNodeExecution) -> bool:
        """Give ``db_model`` the payload columns ``_save_execution_data`` would store for ``execution``.

        Precondition: ``db_model`` holds what ``save`` is about to write, including process data
        already merged with the stored agent and tool ids; inputs and outputs need no truncation.
        Postcondition: returns ``True`` with the three payload columns set, or ``False`` with
        ``db_model`` untouched when the merged process data would be truncated.
        """
        process_data = keep_agent_and_tool_ids(db_model.process_data_dict, execution.process_data)
        if self._needs_truncation(process_data):
            return False
        if execution.inputs is not None:
            db_model.inputs = self._json_encode(execution.inputs)
        if execution.outputs is not None:
            db_model.outputs = self._json_encode(execution.outputs)
        if process_data is not None:
            db_model.process_data = self._json_encode(process_data)
        return True

    @override
    def save_many(self, executions: Sequence[WorkflowNodeExecution]) -> None:
        """Upsert a cleanup batch in one transaction, preserving workspace bindings and existing offloads."""
        if not executions:
            return
        db_models = [self._to_db_model(execution) for execution in executions]
        with self._session_factory() as session, session.begin():
            entries = [(db_model, db_model.status in _LIVE_STATUSES) for db_model in db_models]
            for db_model, is_live_write in entries:
                if is_live_write:
                    apply_workflow_stop_to_node(
                        db_model,
                        get_stopped_workflow_run(
                            session, tenant_id=self._tenant_id, workflow_run_id=db_model.workflow_run_id, lock=True
                        ),
                    )
            query = WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel)).where(
                WorkflowNodeExecutionModel.tenant_id == self._tenant_id,
                WorkflowNodeExecutionModel.app_id == self._app_id,
                WorkflowNodeExecutionModel.triggered_from == self._triggered_from,
                or_(
                    *(
                        and_(
                            WorkflowNodeExecutionModel.id == model.id,
                            WorkflowNodeExecutionModel.workflow_id == model.workflow_id,
                            WorkflowNodeExecutionModel.workflow_run_id == model.workflow_run_id,
                        )
                        for model in db_models
                    )
                ),
            )
            existing_models = {
                model.id: model
                for model in session.scalars(query.order_by(WorkflowNodeExecutionModel.id).with_for_update())
            }
            for db_model, is_live_write in entries:
                existing = existing_models.get(db_model.id)
                if existing is not None and is_live_write and existing.status not in _LIVE_STATUSES:
                    continue
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=self._tenant_id,
                    previous_payloads=(existing.inputs if existing is not None else None,),
                    current_payloads=(db_model.inputs,),
                    previous_result_payloads=(
                        existing.process_data if existing is not None else None,
                        existing.outputs if existing is not None else None,
                        existing.execution_metadata if existing is not None else None,
                    ),
                    current_result_payloads=(
                        db_model.process_data,
                        db_model.outputs,
                        db_model.execution_metadata,
                    ),
                )
                if existing is None:
                    session.add(db_model)
                    continue
                # The workspace service owns this binding, independently of engine snapshots.
                db_model.agent_workspace_binding_id = existing.agent_workspace_binding_id
                process_data = keep_agent_and_tool_ids(existing.process_data_dict, db_model.process_data_dict)
                db_model.process_data = _deterministic_json_dump(process_data) if process_data is not None else None
                if db_model.triggered_from_workflow_id is None:
                    db_model.triggered_from_workflow_id = existing.triggered_from_workflow_id
                if db_model.triggered_from_node_execution_id is None:
                    db_model.triggered_from_node_execution_id = existing.triggered_from_node_execution_id
                # Cleanup changes terminal state; replacing an offloaded preview would
                # leave it inconsistent with the separately owned upload/file reference.
                if existing.inputs_truncated:
                    db_model.inputs = existing.inputs
                if existing.process_data_truncated:
                    db_model.process_data = existing.process_data
                if existing.outputs_truncated:
                    db_model.outputs = existing.outputs
                session.merge(db_model)

    @override
    def save_synchronously(self, execution: WorkflowNodeExecution) -> None:
        """Persist a caller row before an Agent v2 participant is materialized."""

        self.save(execution)

    def _persist_to_database(
        self, db_model: WorkflowNodeExecutionModel, *, execution_data: WorkflowNodeExecution | None = None
    ) -> bool:
        """
        Persist the database model to the database.

        Create a new record or update only fields owned by execution persistence.
        The workspace store owns the workspace binding independently of execution snapshots.
        The converted model must belong to this repository's tenant, app and run
        scope. New upload references are validated under their locks before the
        write commits; unrelated Agent and Workflow Tool identifiers are retained.
        Exceptions propagate and uncommitted work rolls back when the session closes.

        Args:
            db_model: The database model to persist
            execution_data: When given, also store this execution's inputs, process data and
                outputs the way ``_save_execution_data`` does (see ``_apply_execution_data``).

        Raises:
            _ExecutionDataNeedsOffloadError: ``execution_data`` was given but its process data
                would need truncation. Nothing is written.
        """
        with self._session_factory() as session:
            is_live_write = db_model.status in _LIVE_STATUSES
            stopped_run = (
                get_stopped_workflow_run(
                    session, tenant_id=self._tenant_id, workflow_run_id=db_model.workflow_run_id, lock=True
                )
                if is_live_write
                else None
            )
            # Scope the lookup to this repository owner and lock the row before
            # reconciling payload-owned upload-file references.
            execution_scope = (
                WorkflowNodeExecutionModel.id == db_model.id,
                WorkflowNodeExecutionModel.tenant_id == self._tenant_id,
                WorkflowNodeExecutionModel.app_id == self._app_id,
                WorkflowNodeExecutionModel.workflow_id == db_model.workflow_id,
                WorkflowNodeExecutionModel.workflow_run_id == db_model.workflow_run_id,
                WorkflowNodeExecutionModel.triggered_from == self._triggered_from,
            )
            current_result_payloads = (
                db_model.process_data,
                db_model.outputs,
                db_model.execution_metadata,
            )
            if any(trusted_upload_file_ids(payload) for payload in (db_model.inputs, *current_result_payloads)):
                existing_with_refs = session.execute(
                    select(
                        WorkflowNodeExecutionModel.inputs,
                        WorkflowNodeExecutionModel.process_data,
                        WorkflowNodeExecutionModel.outputs,
                        WorkflowNodeExecutionModel.execution_metadata,
                        WorkflowNodeExecutionModel.status,
                    )
                    .where(*execution_scope)
                    .with_for_update()
                ).first()
                if is_live_write and existing_with_refs is not None and existing_with_refs.status not in _LIVE_STATUSES:
                    return False
                if is_live_write:
                    apply_workflow_stop_to_node(db_model, stopped_run)
                existing = existing_with_refs
                lock_new_workflow_upload_file_references(
                    session,
                    tenant_id=self._tenant_id,
                    previous_payloads=(existing_with_refs.inputs if existing_with_refs is not None else None,),
                    current_payloads=(db_model.inputs,),
                    previous_result_payloads=(
                        existing_with_refs.process_data if existing_with_refs is not None else None,
                        existing_with_refs.outputs if existing_with_refs is not None else None,
                        existing_with_refs.execution_metadata if existing_with_refs is not None else None,
                    ),
                    current_result_payloads=current_result_payloads,
                )
            elif is_live_write:
                existing_live = session.execute(
                    select(
                        WorkflowNodeExecutionModel.process_data,
                        WorkflowNodeExecutionModel.status,
                    )
                    .where(*execution_scope)
                    .with_for_update()
                ).first()
                if existing_live is not None and existing_live.status not in _LIVE_STATUSES:
                    return False
                apply_workflow_stop_to_node(db_model, stopped_run)
                existing = existing_live
            else:
                # Without upload references, only process data is needed to retain
                # the Agent and Workflow Tool IDs owned by other stores.
                existing = session.execute(
                    select(WorkflowNodeExecutionModel.process_data).where(*execution_scope)
                ).first()

            if existing is not None:
                merged_process_data = keep_agent_and_tool_ids(
                    json.loads(existing.process_data) if existing.process_data else None,
                    db_model.process_data_dict,
                )
                db_model.process_data = (
                    _deterministic_json_dump(merged_process_data) if merged_process_data is not None else None
                )
            if execution_data is not None and not self._apply_execution_data(db_model, execution_data):
                raise _ExecutionDataNeedsOffloadError

            if existing:
                # Dataclass defaults can include fields owned by other stores.
                # Copy only the fields populated by execution conversion.
                session.execute(
                    update(WorkflowNodeExecutionModel)
                    .where(*execution_scope)
                    .values(
                        index=db_model.index,
                        predecessor_node_id=db_model.predecessor_node_id,
                        node_execution_id=db_model.node_execution_id,
                        node_id=db_model.node_id,
                        node_type=db_model.node_type,
                        title=db_model.title,
                        inputs=db_model.inputs,
                        process_data=db_model.process_data,
                        outputs=db_model.outputs,
                        status=db_model.status,
                        error=db_model.error,
                        elapsed_time=db_model.elapsed_time,
                        execution_metadata=db_model.execution_metadata,
                        created_at=db_model.created_at,
                        created_by_role=db_model.created_by_role,
                        created_by=db_model.created_by,
                        finished_at=db_model.finished_at,
                        triggered_from_workflow_id=db_model.triggered_from_workflow_id,
                        triggered_from_node_execution_id=db_model.triggered_from_node_execution_id,
                    )
                    # Nothing mapped is loaded in this session and it is committed right below, so the
                    # ORM has no objects to bring in line with the UPDATE.
                    .execution_options(synchronize_session=False)
                )
            else:
                # Add new record
                session.add(db_model)

            session.commit()

            # Update the in-memory cache for faster subsequent lookups
            # Only cache if we have a node_execution_id to use as the cache key
            if db_model.node_execution_id:
                self._node_execution_cache[db_model.node_execution_id] = db_model
            return True

    def _save_execution_data(self, execution: WorkflowNodeExecution):
        domain_model = execution
        converter = WorkflowRuntimeTypeConverter()
        untruncated_inputs, untruncated_process_data, untruncated_outputs = (
            _deterministic_json_dump(converter.to_json_encodable(payload)) if payload is not None else None
            for payload in (domain_model.inputs, domain_model.process_data, domain_model.outputs)
        )
        new_offload_file_ids: set[str] = set()
        with self._session_factory(expire_on_commit=False) as session:
            query = WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel)).where(
                WorkflowNodeExecutionModel.id == domain_model.id
            )
            db_model: WorkflowNodeExecutionModel | None = session.execute(query).scalars().first()

        if db_model is not None:
            offload_data = db_model.offload_data
        else:
            db_model = self._to_db_model(domain_model)
            offload_data = db_model.offload_data

        if domain_model.inputs is not None:
            result = self._truncate_and_upload(
                domain_model.inputs,
                domain_model.id,
                ExecutionOffLoadType.INPUTS,
            )
            if result is not None:
                db_model.inputs = self._json_encode(result.truncated_value)
                domain_model.set_truncated_inputs(result.truncated_value)
                offload_data = _replace_or_append_offload(offload_data, result.offload)
                new_offload_file_ids.add(result.offload.file_id)
            else:
                db_model.inputs = self._json_encode(domain_model.inputs)

        if domain_model.outputs is not None:
            result = self._truncate_and_upload(
                domain_model.outputs,
                domain_model.id,
                ExecutionOffLoadType.OUTPUTS,
            )
            if result is not None:
                db_model.outputs = self._json_encode(result.truncated_value)
                domain_model.set_truncated_outputs(result.truncated_value)
                offload_data = _replace_or_append_offload(offload_data, result.offload)
                new_offload_file_ids.add(result.offload.file_id)
            else:
                db_model.outputs = self._json_encode(domain_model.outputs)

        process_data = keep_agent_and_tool_ids(db_model.process_data_dict, domain_model.process_data)
        if process_data is not None:
            result = self._truncate_and_upload(
                process_data,
                domain_model.id,
                ExecutionOffLoadType.PROCESS_DATA,
            )
            if result is not None:
                truncated_process_data = keep_agent_and_tool_ids(
                    process_data,
                    result.truncated_value,
                )
                if truncated_process_data is None:
                    raise ValueError("truncated process data is unavailable")
                db_model.process_data = self._json_encode(truncated_process_data)
                domain_model.set_truncated_process_data(truncated_process_data)
                offload_data = _replace_or_append_offload(offload_data, result.offload)
                new_offload_file_ids.add(result.offload.file_id)
            else:
                db_model.process_data = self._json_encode(process_data)

        db_model.offload_data = offload_data
        with self._session_factory() as session, session.begin():
            is_live_write = db_model.status in _LIVE_STATUSES or domain_model.status in _LIVE_STATUSES
            stopped_run = (
                get_stopped_workflow_run(
                    session, tenant_id=self._tenant_id, workflow_run_id=db_model.workflow_run_id, lock=True
                )
                if is_live_write
                else None
            )
            existing = session.get(WorkflowNodeExecutionModel, db_model.id, with_for_update=True)
            if is_live_write:
                if existing is not None and existing.status not in _LIVE_STATUSES:
                    db_model.status = existing.status
                    db_model.error = existing.error
                    db_model.finished_at = existing.finished_at
                    db_model.elapsed_time = existing.elapsed_time
                    db_model.outputs = existing.outputs
                else:
                    apply_workflow_stop_to_node(db_model, stopped_run)
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=self._tenant_id,
                previous_payloads=(existing.inputs if existing is not None else None,),
                current_payloads=(db_model.inputs, untruncated_inputs),
                previous_result_payloads=(
                    existing.process_data if existing is not None else None,
                    existing.outputs if existing is not None else None,
                    existing.execution_metadata if existing is not None else None,
                ),
                current_result_payloads=(
                    db_model.process_data,
                    db_model.outputs,
                    db_model.execution_metadata,
                    untruncated_process_data,
                    untruncated_outputs,
                ),
                direct_upload_file_ids=new_offload_file_ids,
            )
            session.merge(db_model)
            session.flush()

    def get_db_models_by_workflow_run(
        self,
        workflow_run_id: str,
        *,
        include_paused: bool = False,
    ) -> Sequence[WorkflowNodeExecutionModel]:
        """
        Retrieve all WorkflowNodeExecution database models for a specific workflow run.

        The returned models have `offload_data` preloaded, along with the associated
        `inputs_file` and `outputs_file` data.

        Reads preserve this repository's app/origin scope, including trace export.
        Paused nodes stay hidden unless resume hydration requests include_paused.

        This method directly returns database models without converting to domain models,
        which is useful when you need to access database-specific fields like triggered_from.
        It also updates the in-memory cache with the retrieved models.

        Args:
            workflow_run_id: The workflow run ID
        Returns:
            A list of WorkflowNodeExecution database models
        """
        with self._session_factory() as session:
            stmt = WorkflowNodeExecutionModel.preload_offload_data_and_files(select(WorkflowNodeExecutionModel))
            stmt = stmt.where(
                WorkflowNodeExecutionModel.workflow_run_id == workflow_run_id,
                WorkflowNodeExecutionModel.tenant_id == self._tenant_id,
                WorkflowNodeExecutionModel.triggered_from
                == (self._triggered_from or WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN),
            )

            if not include_paused:
                stmt = stmt.where(WorkflowNodeExecutionModel.status != WorkflowNodeExecutionStatus.PAUSED)

            if self._app_id:
                stmt = stmt.where(WorkflowNodeExecutionModel.app_id == self._app_id)

            db_models = session.scalars(stmt).all()

            # Update the cache with the retrieved DB models
            for model in db_models:
                if model.node_execution_id:
                    self._node_execution_cache[model.node_execution_id] = model

            return db_models

    @override
    def get_by_workflow_execution(
        self,
        workflow_execution_id: str,
        *,
        include_paused: bool = False,
    ) -> Sequence[WorkflowNodeExecution]:
        """
        Retrieve all node executions for a workflow execution.

        This method always queries the database to ensure complete and ordered results,
        but updates the cache with any retrieved executions.

        Args:
            workflow_execution_id: The workflow execution identifier
        Returns:
            A list of node execution instances
        """
        db_models = self.get_db_models_by_workflow_run(workflow_execution_id, include_paused=include_paused)

        with ThreadPoolExecutor(max_workers=10) as executor:
            domain_models = executor.map(self._to_domain_model, db_models, timeout=30)

        return list(domain_models)


_LIVE_STATUSES = (
    WorkflowNodeExecutionStatus.RUNNING,
    WorkflowNodeExecutionStatus.PAUSED,
    WorkflowNodeExecutionStatus.RETRY,
)


class _ExecutionDataNeedsOffloadError(Exception):
    """The single-write path met process data that ``_save_execution_data`` must truncate and offload."""


def _deterministic_json_dump(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True)


def _find_first[T](seq: Sequence[T], pred: Callable[[T], bool]) -> T | None:
    filtered = [i for i in seq if pred(i)]
    if filtered:
        return filtered[0]
    return None


def _filter_by_offload_type(offload_type: ExecutionOffLoadType) -> Callable[[WorkflowNodeExecutionOffload], bool]:
    def f(offload: WorkflowNodeExecutionOffload) -> bool:
        return offload.type_ == offload_type

    return f


def _replace_or_append_offload(
    seq: list[WorkflowNodeExecutionOffload], elem: WorkflowNodeExecutionOffload
) -> list[WorkflowNodeExecutionOffload]:
    """Replace all elements in `seq` that satisfy the equality condition defined by `eq_func` with `elem`.

    Args:
        seq: The sequence of elements to process.
        elem: The new element to insert.
        eq_func: A function that determines equality between elements.

    Returns:
        A new sequence with the specified elements replaced or appended.
    """
    ls = [i for i in seq if i.type_ != elem.type_]
    ls.append(elem)
    return ls
