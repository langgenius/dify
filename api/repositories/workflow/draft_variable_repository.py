"""SQLAlchemy persistence of workflow draft variables.

Each operation owns one short session. Reads decode values before the session closes, and
writes lock the variable row so edits, resets and reruns of the same variable are serialized.
Stored files of offloaded values are removed only after the deleting transaction commits.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any, override

from sqlalchemy import ColumnElement, delete, func, orm, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import FileAccessControllerProtocol
from core.helper import encrypter
from core.workflow.environment_variables import load_environment_variables
from core.workflow.llm_environment_variable import LLMEnvironmentVariable, environment_variable_value_type
from core.workflow.variable_prefixes import ENVIRONMENT_VARIABLE_NODE_ID
from domain.workflow.draft_variables import DraftVariableGroup
from enums import WorkflowKind
from extensions.ext_storage import Storage
from factories.file_factory import build_from_mapping, build_from_mappings
from factories.variable_factory import TypeMismatchError, UnsupportedSegmentTypeError, build_segment_with_type
from graphon.file import File
from graphon.nodes import BuiltinNodeTypes
from graphon.variables import SecretVariable, VariableBase
from graphon.variables.segments import ArrayFileSegment, FileSegment, Segment
from graphon.variables.types import SegmentType
from libs.datetime_utils import naive_utc_now
from models.utils.file_input_compat import resolve_upload_file_ids_from_serialized_file_value
from models.workflow import (
    NodeNotFoundError,
    Workflow,
    WorkflowDraftVariable,
    WorkflowDraftVariableFile,
    is_system_variable_editable,
)
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.errors.file import UploadFileReferenceNotFoundError
from services.workflow.draft_variables.contracts import (
    DraftVariableDetail,
    DraftVariableJson,
    DraftVariablePage,
    DraftVariablePatch,
    DraftVariableScope,
    DraftVariableStore,
    DraftVariableSummary,
    EnvironmentVariableView,
    OffloadedContent,
)
from services.workflow.draft_variables.errors import (
    DraftVariableNotEditableError,
    DraftVariableNotFoundError,
    DraftVariableResetError,
    DraftVariableTypeChangedError,
    DraftWorkflowMissingError,
    InvalidDraftVariableValueError,
    SecretDraftVariableResetError,
    UnreadableDraftVariableError,
)
from services.workflow_draft_variable_service import WorkflowDraftVariableService

logger = logging.getLogger(__name__)

_ENVIRONMENT_VARIABLE_TYPE = "env"


class SQLAlchemyDraftVariableRepository(DraftVariableStore):
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        node_executions: DifyAPIWorkflowNodeExecutionRepository,
        file_access: FileAccessControllerProtocol,
        storage: Storage,
    ) -> None:
        self._session_factory = session_factory
        self._node_executions = node_executions
        self._file_access = file_access
        self._storage = storage

    @override
    def page(self, scope: DraftVariableScope, *, page: int, limit: int) -> DraftVariablePage:
        criteria = _scope_criteria(scope)
        with self._session_factory() as session:
            # Counting is only needed to size the pager, which the client reads from the first page.
            total = (
                session.scalar(select(func.count()).select_from(WorkflowDraftVariable).where(*criteria))
                if page == 1
                else None
            )
            variables = session.scalars(
                select(WorkflowDraftVariable)
                .where(*criteria)
                .options(orm.defer(WorkflowDraftVariable.value, raiseload=True))
                .order_by(WorkflowDraftVariable.created_at.desc())
                .limit(limit)
                .offset((page - 1) * limit)
            ).all()
            return DraftVariablePage(items=tuple(_summary(variable) for variable in variables), total=total)

    @override
    def list_node(self, scope: DraftVariableScope, node_id: str) -> tuple[DraftVariableDetail, ...]:
        with self._session_factory() as session:
            return _list_node(session, scope, node_id)

    @override
    def get(self, scope: DraftVariableScope, variable_id: str) -> DraftVariableDetail:
        with self._session_factory() as session:
            variable = _require(session, scope, variable_id)
            non_secret_env_names = (
                _non_secret_environment_variable_names(session, scope)
                if variable.node_id == ENVIRONMENT_VARIABLE_NODE_ID
                else None
            )
            return _detail(variable, session, non_secret_env_names=non_secret_env_names)

    @override
    def update(self, scope: DraftVariableScope, variable_id: str, patch: DraftVariablePatch) -> DraftVariableDetail:
        with self._session_factory() as session:
            variable = _require(session, scope, variable_id)
            if not variable.editable:
                raise DraftVariableNotEditableError(variable.id)
            value_type = variable.value_type
        # Built before the row is locked: resolving files reads other tables and signs URLs.
        value = None if patch.value is None else self._parse(scope.workspace_id, value_type, patch.value)
        with self._session_factory.begin() as session:
            variable = _require(session, scope, variable_id, for_update=True)
            previous = _StoredValue.of(variable)
            if value is not None and variable.value_type != value_type:
                raise DraftVariableTypeChangedError
            if not variable.editable:
                raise DraftVariableNotEditableError(variable.id)
            if patch.name is not None:
                variable.set_name(patch.name)
            if value is not None:
                variable.set_value(value)
            variable.last_edited_at = naive_utc_now()
            session.flush()
            _lock_introduced_upload_files(session, scope.workspace_id, variable, previous)
            return _detail(variable, session)

    @override
    def reset(self, scope: DraftVariableScope, variable_id: str, *, workflow_id: str) -> DraftVariableDetail | None:
        removed_files: list[str] = []
        with self._session_factory.begin() as session:
            workflow = _require_workflow(session, tenant_id=scope.workspace_id, workflow_id=workflow_id)
            variable = _require(session, scope, variable_id, for_update=True)
            group = DraftVariableGroup.of_node_id(variable.node_id)
            if group is DraftVariableGroup.SYSTEM and not is_system_variable_editable(variable.name):
                raise DraftVariableResetError(f"cannot reset system variable, variable_id={variable.id}")
            previous = _StoredValue.of(variable)
            if group is DraftVariableGroup.CONVERSATION:
                restored = _restore_conversation_default(variable, workflow)
            else:
                restored = self._restore_last_output(session, variable, workflow, group)
            if not restored:
                removed_files.extend(_delete_variable(session, variable))
                session.flush()
                detail = None
            else:
                session.flush()
                _lock_introduced_upload_files(session, scope.workspace_id, variable, previous)
                detail = _detail(variable, session)
        self._remove_stored_files(removed_files)
        return detail

    @override
    def delete(self, scope: DraftVariableScope, variable_id: str) -> None:
        with self._session_factory.begin() as session:
            removed_files = _delete_variable(session, _require(session, scope, variable_id, for_update=True))
        self._remove_stored_files(removed_files)

    @override
    def delete_node(self, scope: DraftVariableScope, node_id: str) -> None:
        with self._session_factory.begin() as session:
            session.execute(
                delete(WorkflowDraftVariable)
                .where(*_scope_criteria(scope), WorkflowDraftVariable.node_id == node_id)
                .execution_options(synchronize_session=False)
            )

    @override
    def delete_all(self, scope: DraftVariableScope) -> None:
        with self._session_factory.begin() as session:
            session.execute(
                delete(WorkflowDraftVariable)
                .where(
                    WorkflowDraftVariable.app_id == scope.owner_id,
                    WorkflowDraftVariable.user_id == scope.user_id,
                )
                .execution_options(synchronize_session=False)
            )

    @override
    def list_conversation_with_defaults(
        self, scope: DraftVariableScope, *, workflow_id: str
    ) -> tuple[DraftVariableDetail, ...]:
        with self._session_factory.begin() as session:
            workflow = _require_workflow(session, tenant_id=scope.workspace_id, workflow_id=workflow_id)
            if workflow.app_id != scope.owner_id:
                raise DraftWorkflowMissingError
            # The runtime writes the same rows before a debug run; its batch upsert is the single writer.
            WorkflowDraftVariableService(session).prefill_conversation_variable_default_values(
                workflow, user_id=scope.user_id
            )
            return _list_node(session, scope, DraftVariableGroup.CONVERSATION.value)

    @override
    def environment_variables(
        self, *, workspace_id: str, workflow_id: str, stored_number_types: bool
    ) -> tuple[EnvironmentVariableView, ...]:
        """List the draft's environment variables with secret values masked without decrypting ciphertexts.

        Preconditions: ``workspace_id`` and ``workflow_id`` address a workflow row in the workspace.
        Postconditions: closes the read session before parsing variables, validates every stored
        environment variable mapping, masks every ``SecretVariable`` value with
        ``encrypter.full_mask_token()`` without invoking tenant key decryption, and raises
        ``DraftWorkflowMissingError`` if no matching workflow row exists.
        """
        with self._session_factory() as session:
            row = session.execute(
                select(Workflow._environment_variables).where(
                    Workflow.id == workflow_id,
                    Workflow.tenant_id == workspace_id,
                )
            ).one_or_none()
            if row is None:
                raise DraftWorkflowMissingError
            serialized_variables: str | None = row[0]

        variables = load_environment_variables(
            tenant_id=workspace_id,
            serialized_variables=serialized_variables,
            decrypt_token=_mask_secret_token,
        )
        return tuple(
            EnvironmentVariableView(
                id=variable.id,
                type=_ENVIRONMENT_VARIABLE_TYPE,
                name=variable.name,
                description=variable.description,
                selector=tuple(variable.selector),
                value_type=_environment_value_type(variable, stored_number_types=stored_number_types),
                value=_environment_variable_value(variable),
                # Environment variables are definitions of the draft, not tracked debug values.
                edited=False,
                visible=True,
                editable=True,
            )
            for variable in variables
        )

    def _parse(self, tenant_id: str, value_type: SegmentType, raw: object) -> Segment:
        """Build the typed value a member submitted for a variable of ``value_type``."""
        try:
            match value_type:
                case SegmentType.FILE:
                    if not isinstance(raw, dict):
                        raise InvalidDraftVariableValueError(f"expected dict for file, got {type(raw)}")
                    value: object = build_from_mapping(
                        mapping=raw, tenant_id=tenant_id, access_controller=self._file_access
                    )
                case SegmentType.ARRAY_FILE:
                    if not isinstance(raw, list):
                        raise InvalidDraftVariableValueError(f"expected list for files, got {type(raw)}")
                    if raw and not isinstance(raw[0], dict):
                        raise InvalidDraftVariableValueError(f"expected dict for files[0], got {type(raw)}")
                    value = build_from_mappings(mappings=raw, tenant_id=tenant_id, access_controller=self._file_access)
                case _:
                    value = raw
            return build_segment_with_type(value_type, value)
        except (TypeMismatchError, UnsupportedSegmentTypeError, ValueError) as error:
            # The file builders report a rejected file description as ValueError.
            raise InvalidDraftVariableValueError(str(error)) from error

    def _restore_last_output(
        self, session: Session, variable: WorkflowDraftVariable, workflow: Workflow, group: DraftVariableGroup
    ) -> bool:
        """Restore a node or system variable from its producing execution; False means no source.

        Read-only variables and variable-assigner outputs are left as they are: the assigner only
        writes conversation variables, so its node outputs have nothing to restore.
        """
        if not variable.editable:
            return True
        if variable.node_execution_id is None:
            return False
        execution = self._node_executions.get_execution_by_id(variable.node_execution_id)
        if execution is None:
            return False
        if group is DraftVariableGroup.NODE:
            try:
                node_config = workflow.get_node_config_by_id(variable.node_id)
            except NodeNotFoundError as error:
                raise DraftVariableResetError(
                    f"cannot reset a variable of a node that left the draft, node_id={variable.node_id}"
                ) from error
            node_type = workflow.get_node_type_from_node_config(node_config)
            if node_type == BuiltinNodeTypes.VARIABLE_ASSIGNER:
                return True
            output_name = variable.name
        else:
            output_name = f"{DraftVariableGroup.SYSTEM.value}.{variable.name}"
        if variable.value_type == SegmentType.SECRET:
            raise SecretDraftVariableResetError
        outputs: Mapping[str, Any] = execution.load_full_outputs(session, self._storage) or {}
        if output_name not in outputs:
            return False
        variable.set_value(WorkflowDraftVariable.build_segment_with_type(variable.value_type, outputs[output_name]))
        variable.last_edited_at = None
        return True

    def _remove_stored_files(self, storage_keys: Sequence[str]) -> None:
        """Best effort: the variables are already deleted and committed, so an orphaned object is only logged."""
        for key in storage_keys:
            try:
                self._storage.delete(key)
            except Exception:
                # Storage backends share no error base; any failure here must not fail the request.
                logger.exception("Failed to remove the stored value of a deleted draft variable, key=%s", key)


class _StoredValue:
    """Serialized value of a variable before a change, to find the files the change introduces."""

    def __init__(self, value_type: object, value: object) -> None:
        self.upload_file_ids = frozenset(
            resolve_upload_file_ids_from_serialized_file_value(value_type=value_type, value=value)
        )

    @classmethod
    def of(cls, variable: WorkflowDraftVariable) -> "_StoredValue":
        return cls(variable.value_type, variable.value)


def _scope_criteria(scope: DraftVariableScope) -> list[ColumnElement[bool]]:
    criteria: list[ColumnElement[bool]] = [
        WorkflowDraftVariable.app_id == scope.owner_id,
        WorkflowDraftVariable.user_id == scope.user_id,
    ]
    hidden_node_ids = sorted(
        node_id for group in scope.hidden_groups if (node_id := group.reserved_node_id) is not None
    )
    if hidden_node_ids:
        criteria.append(WorkflowDraftVariable.node_id.notin_(hidden_node_ids))
    return criteria


def _mask_secret_token(*, tenant_id: str, token: str) -> str:
    """Substitute the fixed mask for stored secret ciphertext without decrypting it."""
    del tenant_id, token
    return encrypter.full_mask_token()


def _environment_variable_value(variable: VariableBase) -> object:
    """Return the exposed value of an environment variable, keeping secrets masked."""
    if isinstance(variable, SecretVariable):
        return encrypter.full_mask_token()
    return variable.value


def _environment_value_type(variable: VariableBase, *, stored_number_types: bool) -> str:
    if stored_number_types and not isinstance(variable, LLMEnvironmentVariable):
        return str(variable.value_type.value)
    return environment_variable_value_type(variable)


def _non_secret_environment_variable_names(session: Session, scope: DraftVariableScope) -> frozenset[str]:
    """Return names of non-secret environment variables on the draft without decrypting secrets.

    Fails closed (returns an empty set) when no draft workflow exists so any persisted
    ``node_id="env"`` rows remain masked.
    """
    serialized_variables = session.scalar(
        select(Workflow._environment_variables)
        .where(
            Workflow.tenant_id == scope.workspace_id,
            Workflow.app_id == scope.owner_id,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
        .limit(1)
    )
    if not serialized_variables:
        return frozenset()
    variables = load_environment_variables(
        tenant_id=scope.workspace_id,
        serialized_variables=serialized_variables,
        decrypt_token=_mask_secret_token,
    )
    return frozenset(variable.name for variable in variables if not isinstance(variable, SecretVariable))


def _should_mask_stored_variable(
    variable: WorkflowDraftVariable, *, non_secret_env_names: frozenset[str] | None
) -> bool:
    if variable.value_type == SegmentType.SECRET:
        return True
    if variable.node_id == ENVIRONMENT_VARIABLE_NODE_ID:
        return non_secret_env_names is None or variable.name not in non_secret_env_names
    return False


def _list_node(session: Session, scope: DraftVariableScope, node_id: str) -> tuple[DraftVariableDetail, ...]:
    variables = session.scalars(
        select(WorkflowDraftVariable)
        .options(orm.selectinload(WorkflowDraftVariable.variable_file))
        .where(*_scope_criteria(scope), WorkflowDraftVariable.node_id == node_id)
        .order_by(WorkflowDraftVariable.created_at.desc())
    ).all()
    non_secret_env_names = (
        _non_secret_environment_variable_names(session, scope)
        if node_id == ENVIRONMENT_VARIABLE_NODE_ID and variables
        else None
    )
    return tuple(_detail(variable, session, non_secret_env_names=non_secret_env_names) for variable in variables)


def _require(
    session: Session, scope: DraftVariableScope, variable_id: str, *, for_update: bool = False
) -> WorkflowDraftVariable:
    statement = (
        select(WorkflowDraftVariable)
        .options(orm.selectinload(WorkflowDraftVariable.variable_file))
        .where(*_scope_criteria(scope), WorkflowDraftVariable.id == variable_id)
    )
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    variable = session.scalar(statement)
    if variable is None:
        raise DraftVariableNotFoundError(variable_id)
    return variable


def _require_workflow(session: Session, *, tenant_id: str, workflow_id: str) -> Workflow:
    workflow = session.scalar(select(Workflow).where(Workflow.id == workflow_id, Workflow.tenant_id == tenant_id))
    if workflow is None:
        raise DraftWorkflowMissingError
    return workflow


def _restore_conversation_default(variable: WorkflowDraftVariable, workflow: Workflow) -> bool:
    """Restore a conversation variable to the default defined on the draft; False means undefined."""
    defaults = {default.name: default for default in workflow.conversation_variables}
    default = defaults.get(variable.name)
    if default is None:
        return False
    variable.set_value(default)
    variable.last_edited_at = None
    return True


def _lock_introduced_upload_files(
    session: Session, tenant_id: str, variable: WorkflowDraftVariable, previous: _StoredValue
) -> None:
    introduced = _StoredValue.of(variable).upload_file_ids - previous.upload_file_ids
    if not introduced:
        return
    try:
        lock_and_validate_owned_upload_files_in_session(
            session, tenant_id=tenant_id, upload_file_ids=tuple(sorted(introduced))
        )
    except UploadFileReferenceNotFoundError as error:
        raise InvalidDraftVariableValueError(str(error)) from error


def _delete_variable(session: Session, variable: WorkflowDraftVariable) -> list[str]:
    """Delete a variable with the rows of its offloaded value; return storage keys to remove after commit."""
    session.delete(variable)
    if not variable.is_truncated():
        return []
    variable_file = session.scalar(
        select(WorkflowDraftVariableFile)
        .options(orm.selectinload(WorkflowDraftVariableFile.upload_file))
        .where(WorkflowDraftVariableFile.id == variable.file_id)
    )
    if variable_file is None:
        logger.warning(
            "Associated WorkflowDraftVariableFile not found, draft_var_id=%s, file_id=%s", variable.id, variable.file_id
        )
        return []
    upload_file = variable_file.upload_file
    if upload_file is None:
        logger.warning(
            "Associated UploadFile not found, draft_var_id=%s, file_id=%s, upload_file_id=%s",
            variable.id,
            variable.file_id,
            variable_file.upload_file_id,
        )
        session.delete(variable_file)
        return []
    session.delete(upload_file)
    return [upload_file.key]


def _summary(variable: WorkflowDraftVariable) -> DraftVariableSummary:
    return DraftVariableSummary(
        id=variable.id,
        type=DraftVariableGroup.of_node_id(variable.node_id),
        name=variable.name,
        description=variable.description,
        selector=tuple(variable.get_selector()),
        value_type=str(variable.value_type.exposed_type()),
        edited=variable.edited,
        visible=variable.visible,
        is_truncated=variable.is_truncated(),
    )


def _detail(
    variable: WorkflowDraftVariable,
    session: Session,
    *,
    non_secret_env_names: frozenset[str] | None = None,
) -> DraftVariableDetail:
    summary = _summary(variable)
    if _should_mask_stored_variable(variable, non_secret_env_names=non_secret_env_names):
        return DraftVariableDetail(
            id=summary.id,
            type=summary.type,
            name=summary.name,
            description=summary.description,
            selector=summary.selector,
            value_type=summary.value_type,
            edited=summary.edited,
            visible=summary.visible,
            is_truncated=False,
            value=encrypter.full_mask_token(),
            full_content=None,
        )
    return DraftVariableDetail(
        id=summary.id,
        type=summary.type,
        name=summary.name,
        description=summary.description,
        selector=summary.selector,
        value_type=summary.value_type,
        edited=summary.edited,
        visible=summary.visible,
        is_truncated=summary.is_truncated,
        value=_decoded_value(variable, session),
        full_content=_offloaded_content(variable),
    )


def _offloaded_content(variable: WorkflowDraftVariable) -> OffloadedContent | None:
    if not variable.is_truncated():
        return None
    variable_file = variable.variable_file
    if variable_file is None:
        raise UnreadableDraftVariableError(variable.id, "the record of its full content is missing")
    return OffloadedContent(
        upload_file_id=variable_file.upload_file_id,
        size_bytes=variable_file.size,
        value_type=str(variable_file.value_type.exposed_type()),
        length=variable_file.length,
    )


def _decoded_value(variable: WorkflowDraftVariable, session: Session) -> DraftVariableJson:
    # Copy before refreshing links so the model's cached value keeps its stored form.
    value = variable.get_value(session=session).model_copy(deep=True)
    match value:
        case FileSegment():
            value.value.remote_url = value.value.generate_url()
        case ArrayFileSegment():
            for file in value.value:
                file.remote_url = file.generate_url()
    try:
        return _to_json_value(value)
    except TypeError as error:
        raise UnreadableDraftVariableError(variable.id, str(error)) from error


def _to_json_value(value: object) -> DraftVariableJson:
    """Flatten segments and nested file metadata into plain JSON values.

    Raise ``TypeError`` for anything JSON cannot carry instead of turning it into text.
    """
    match value:
        case Segment():
            return _to_json_value(value.value)
        case File():
            return value.model_dump(mode="json")
        case dict():
            return {_json_key(key): _to_json_value(item) for key, item in value.items()}
        case list() | tuple():
            return [_to_json_value(item) for item in value]
        case str() | int() | float() | bool() | None:
            return value
        case _:
            raise TypeError(f"a value of type {type(value).__name__} is not JSON")


def _json_key(key: object) -> str:
    if not isinstance(key, str):
        raise TypeError(f"an object key of type {type(key).__name__} is not JSON")
    return key


def find_draft_workflow_id(
    session: Session, *, tenant_id: str, owner_id: str, kind: WorkflowKind | None = None
) -> str | None:
    """Identifier of the owner's draft workflow, for the owner repositories."""
    statement = select(Workflow.id).where(
        Workflow.tenant_id == tenant_id,
        Workflow.app_id == owner_id,
        Workflow.version == Workflow.VERSION_DRAFT,
    )
    if kind is not None:
        statement = statement.where(Workflow.kind == kind.value)
    return session.scalar(statement.limit(1))
