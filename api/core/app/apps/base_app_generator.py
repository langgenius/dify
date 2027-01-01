import logging
import threading
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING, Any, final

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from core.app.apps.draft_variable_saver import (
    DraftVariableSaver,
    DraftVariableSaverFactory,
    NoopDraftVariableSaver,
)
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import (
    DatabaseFileAccessController,
    FileAccessScope,
    bind_file_access_scope,
)
from core.db.session_factory import session_factory
from factories import file_factory
from graphon.enums import NodeType
from graphon.file import File, FileUploadConfig
from graphon.variables.input_entities import VariableEntityType
from libs.sse import encode_sse_data
from models import Account, EndUser, Workflow, WorkflowRun
from services.app.file_input_defaults import apply_file_input_defaults
from services.file_adapters import build_file_service
from services.workflow_draft_variable_service import DraftVariableSaver as DraftVariableSaverImpl

if TYPE_CHECKING:
    from graphon.variables.input_entities import VariableEntity

from extensions.application_services.web_execution import web_workflow_launch, web_workflow_worker

logger = logging.getLogger(__name__)

_WORKER_THREAD_JOIN_TIMEOUT_SECONDS = 300


def noop_restore_file_access() -> None:
    """Leave the current file-access scope unchanged when no restoration is needed."""


@final
class _DebuggerDraftVariableSaver:
    """Adapter that binds SQLAlchemy session setup outside the saver port."""

    def __init__(
        self,
        *,
        account: Account,
        tenant_id: str,
        app_id: str,
        node_id: str,
        node_type: NodeType,
        node_execution_id: str,
        enclosing_node_id: str | None = None,
    ) -> None:
        self._account = account
        self._tenant_id = tenant_id
        self._app_id = app_id
        self._node_id = node_id
        self._node_type = node_type
        self._node_execution_id = node_execution_id
        self._enclosing_node_id = enclosing_node_id
        self._session_factory = session_factory.get_session_maker()
        self._files = build_file_service(session_factory=self._session_factory)

    def save(self, process_data: Mapping[str, Any] | None, outputs: Mapping[str, Any] | None) -> None:
        with self._session_factory.begin() as session:
            DraftVariableSaverImpl(
                files=self._files,
                session=session,
                tenant_id=self._tenant_id,
                app_id=self._app_id,
                node_id=self._node_id,
                node_type=self._node_type,
                node_execution_id=self._node_execution_id,
                enclosing_node_id=self._enclosing_node_id,
                user=self._account,
            ).save(process_data, outputs)


class BaseAppGenerator:
    _web_workflow_launch = staticmethod(web_workflow_launch)
    _web_workflow_worker = staticmethod(web_workflow_worker)

    _file_access_controller: DatabaseFileAccessController = DatabaseFileAccessController()

    @staticmethod
    def _restore_workflow_run_graph(*, session: Session, workflow: Workflow, workflow_run_id: str | None) -> None:
        if workflow_run_id is None:
            raise ValueError("Workflow run id is required when resuming")
        workflow_run = session.get(WorkflowRun, workflow_run_id)
        if workflow_run is None or workflow_run.graph is None:
            raise ValueError(f"Workflow run graph not found: {workflow_run_id}")
        set_committed_value(workflow, "graph", workflow_run.graph)

    @staticmethod
    def _join_worker_thread(worker_thread: threading.Thread) -> None:
        # Bound the wait so a leaked app worker cannot occupy an execution slot indefinitely.
        worker_thread.join(timeout=_WORKER_THREAD_JOIN_TIMEOUT_SECONDS)
        if worker_thread.is_alive():
            logger.warning(
                "Possible app worker thread leak: thread_name=%s timeout_seconds=%s; "
                "continuing without waiting further to avoid occupying an execution slot indefinitely",
                worker_thread.name,
                _WORKER_THREAD_JOIN_TIMEOUT_SECONDS,
            )

    @staticmethod
    def _wrap_stream_with_worker_thread_join[ResponseT](
        response_stream: Generator[ResponseT],
        worker_thread: threading.Thread,
    ) -> Generator[ResponseT]:
        """Keep the producer owned by the response stream until both finish."""
        try:
            yield from response_stream
        finally:
            BaseAppGenerator._join_worker_thread(worker_thread)

    @staticmethod
    def _bind_file_access_scope(
        *,
        tenant_id: str,
        user: Account | EndUser,
        invoke_from: InvokeFrom,
    ) -> AbstractContextManager[None]:
        """Bind request-scoped file ownership markers for downstream file lookups."""

        user_id = getattr(user, "id", None)
        if not isinstance(user_id, str) or not user_id:
            return nullcontext()

        user_from = UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER
        return bind_file_access_scope(
            FileAccessScope(
                tenant_id=tenant_id,
                user_id=user_id,
                user_from=user_from,
                invoke_from=invoke_from,
            )
        )

    def _prepare_user_inputs(
        self,
        *,
        user_inputs: Mapping[str, Any] | None,
        variables: Sequence["VariableEntity"],
        tenant_id: str,
        strict_type_validation: bool = False,
        on_admitted_files: Callable[[Sequence[File]], None] | None = None,
    ) -> Mapping[str, Any]:
        """Prepare Start inputs and report only files resolved by the admission factory."""
        user_inputs = apply_file_input_defaults(user_inputs, variables)
        # Filter input variables from form configuration, handle required fields, default values, and option values
        user_inputs = {
            var.variable: self._validate_inputs(value=user_inputs.get(var.variable), variable_entity=var)
            for var in variables
        }
        user_inputs = {k: self._sanitize_value(v) for k, v in user_inputs.items()}
        # Convert files in inputs to File
        entity_dictionary = {item.variable: item for item in variables}
        # Convert single file to File
        files_inputs = {
            k: file_factory.build_from_mapping(
                mapping=v,
                tenant_id=tenant_id,
                config=FileUploadConfig(
                    allowed_file_types=entity_dictionary[k].allowed_file_types or [],
                    allowed_file_extensions=entity_dictionary[k].allowed_file_extensions or [],
                    allowed_file_upload_methods=entity_dictionary[k].allowed_file_upload_methods or [],
                ),
                strict_type_validation=strict_type_validation,
                access_controller=self._file_access_controller,
            )
            for k, v in user_inputs.items()
            if isinstance(v, dict) and entity_dictionary[k].type == VariableEntityType.FILE
        }
        # Convert list of files to File
        file_list_inputs = {
            k: file_factory.build_from_mappings(
                mappings=v,
                tenant_id=tenant_id,
                config=FileUploadConfig(
                    allowed_file_types=entity_dictionary[k].allowed_file_types or [],
                    allowed_file_extensions=entity_dictionary[k].allowed_file_extensions or [],
                    allowed_file_upload_methods=entity_dictionary[k].allowed_file_upload_methods or [],
                ),
                access_controller=self._file_access_controller,
            )
            for k, v in user_inputs.items()
            if isinstance(v, list)
            # Ensure skip List<File>
            and all(isinstance(item, dict) for item in v)
            and entity_dictionary[k].type == VariableEntityType.FILE_LIST
        }
        # Merge all inputs
        user_inputs = {**user_inputs, **files_inputs, **file_list_inputs}

        # Check if all files are converted to File
        invalid_dict_keys = [
            k
            for k, v in user_inputs.items()
            if isinstance(v, dict)
            and entity_dictionary[k].type not in {VariableEntityType.FILE, VariableEntityType.JSON_OBJECT}
        ]
        if invalid_dict_keys:
            raise ValueError(f"Invalid input type for {invalid_dict_keys}")

        invalid_list_dict_keys = [
            k
            for k, v in user_inputs.items()
            if isinstance(v, list)
            and any(isinstance(item, dict) for item in v)
            and entity_dictionary[k].type != VariableEntityType.FILE_LIST
        ]
        if invalid_list_dict_keys:
            raise ValueError(f"Invalid input type for {invalid_list_dict_keys}")

        if on_admitted_files is not None:
            on_admitted_files(
                [*files_inputs.values(), *(file for files in file_list_inputs.values() for file in files)]
            )
        return user_inputs

    def _validate_inputs(
        self,
        *,
        variable_entity: "VariableEntity",
        value: Any,
    ):
        if value is None:
            if variable_entity.required:
                raise ValueError(f"{variable_entity.variable} is required in input form")
            # Use default value and continue validation to ensure type conversion
            value = variable_entity.default
            # If default is also None, return None directly
            if value is None:
                return None

        # Treat empty placeholders for optional file inputs as unset
        if (
            variable_entity.type in {VariableEntityType.FILE, VariableEntityType.FILE_LIST}
            and not variable_entity.required
        ):
            # Treat empty string (frontend default) as unset
            # For FILE_LIST, allow empty list [] to pass through
            if isinstance(value, str) and not value:
                return None

        if variable_entity.type in {
            VariableEntityType.TEXT_INPUT,
            VariableEntityType.SELECT,
            VariableEntityType.PARAGRAPH,
        } and not isinstance(value, str):
            raise ValueError(
                f"(type '{variable_entity.type}') {variable_entity.variable} in input form must be a string"
            )

        if variable_entity.type == VariableEntityType.NUMBER:
            match value:
                case int() | float() if not isinstance(value, bool):
                    return value
                case str():
                    # handle empty string case
                    if not value.strip():
                        return None
                    # may raise ValueError if user_input_value is not a valid number
                    try:
                        if "." in value:
                            return float(value)
                        else:
                            return int(value)
                    except ValueError as caught_error:
                        raise ValueError(
                            f"{variable_entity.variable} in input form must be a valid number"
                        ) from caught_error
                case _:
                    raise ValueError(f"{variable_entity.variable} in input form must be a valid number")

        match variable_entity.type:
            case VariableEntityType.SELECT:
                if value not in variable_entity.options:
                    raise ValueError(
                        f"{variable_entity.variable} in input form must be one of the following: "
                        f"{variable_entity.options}"
                    )
            case VariableEntityType.TEXT_INPUT | VariableEntityType.PARAGRAPH:
                if variable_entity.max_length and len(value) > variable_entity.max_length:
                    raise ValueError(
                        f"{variable_entity.variable} in input form must be less than {variable_entity.max_length} "
                        "characters"
                    )
            case VariableEntityType.FILE:
                if not isinstance(value, dict) and not isinstance(value, File):
                    raise ValueError(f"{variable_entity.variable} in input form must be a file")
            case VariableEntityType.FILE_LIST:
                # if number of files exceeds the limit, raise ValueError
                if not (
                    isinstance(value, list)
                    and (all(isinstance(item, dict) for item in value) or all(isinstance(item, File) for item in value))
                ):
                    raise ValueError(f"{variable_entity.variable} in input form must be a list of files")

                if variable_entity.max_length and len(value) > variable_entity.max_length:
                    raise ValueError(
                        f"{variable_entity.variable} in input form must be less than {variable_entity.max_length} files"
                    )
            case VariableEntityType.CHECKBOX:
                match value:
                    case str():
                        normalized_value = value.strip().lower()
                        if normalized_value in {"true", "1", "yes", "on"}:
                            value = True
                        elif normalized_value in {"false", "0", "no", "off"}:
                            value = False
                    case int() | float():
                        if value == 1:
                            value = True
                        elif value == 0:
                            value = False
            case VariableEntityType.JSON_OBJECT:
                if value and not isinstance(value, dict):
                    raise ValueError(f"{variable_entity.variable} in input form must be a dict")
            case _:
                raise AssertionError("this statement should be unreachable.")

        return value

    def _sanitize_value(self, value: Any):
        if isinstance(value, str):
            return value.replace("\x00", "")
        return value

    @classmethod
    def convert_to_event_stream(cls, generator: Mapping | Generator[Mapping | str]):
        """
        Convert messages into event stream
        """
        if isinstance(generator, dict):
            return generator
        else:

            def gen():
                for message in generator:
                    if isinstance(message, Mapping | dict):
                        yield encode_sse_data(message)
                    else:
                        yield f"event: {message}\n\n"

            return gen()

    @final
    @staticmethod
    def _get_draft_var_saver_factory(
        invoke_from: InvokeFrom,
        account: Account | EndUser,
        *,
        tenant_id: str,
        write_draft_variables: bool = True,
    ) -> DraftVariableSaverFactory:
        if write_draft_variables and invoke_from == InvokeFrom.DEBUGGER:
            assert isinstance(account, Account)

            def draft_var_saver_factory(
                app_id: str,
                node_id: str,
                node_type: NodeType,
                node_execution_id: str,
                enclosing_node_id: str | None = None,
            ) -> DraftVariableSaver:
                return _DebuggerDraftVariableSaver(
                    account=account,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    node_id=node_id,
                    node_type=node_type,
                    node_execution_id=node_execution_id,
                    enclosing_node_id=enclosing_node_id,
                )
        else:

            def draft_var_saver_factory(
                app_id: str,
                node_id: str,
                node_type: NodeType,
                node_execution_id: str,
                enclosing_node_id: str | None = None,
            ) -> DraftVariableSaver:
                _ = app_id, node_id, node_type, node_execution_id, enclosing_node_id
                return NoopDraftVariableSaver()

        return draft_var_saver_factory
