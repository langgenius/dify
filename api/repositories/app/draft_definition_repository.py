"""SQLAlchemy persistence of the variable definitions stored on an app's draft workflow.

Each edit is one transaction. Edits that depend on the stored definitions lock the draft row
first, so concurrent editors do not overwrite each other's untouched variables. The key that
encrypts secret environment variables is looked up before the transaction opens, so a save
never holds two database connections.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from factories import variable_factory
from graphon.variables import SecretVariable, VariableBase
from graphon.variables.exc import VariableError
from libs.datetime_utils import naive_utc_now
from libs.key_providers import prepare_token_encryption
from models.workflow import Workflow
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.app.draft_definition_contracts import (
    AppDraftDefinitionStore,
    DraftDefinitionTarget,
    VariableDefinition,
)
from services.app.draft_definition_errors import AppDraftMissingError, InvalidVariableDefinitionError
from services.workflow.environment_variable_patch import merge_environment_variable_patch


class SQLAlchemyAppDraftDefinitionRepository(AppDraftDefinitionStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def replace_conversation_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None:
        variables = _build(definitions, variable_factory.build_conversation_variable_from_mapping)
        with self._session_factory.begin() as session:
            workflow = _require_draft(session, target, for_update=True)
            previous = workflow._conversation_variables
            workflow.conversation_variables = variables
            _mark_edited(workflow, target)
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=target.workspace_id,
                previous_payloads=(previous,),
                current_payloads=(workflow._conversation_variables,),
            )

    @override
    def replace_environment_variables(
        self, target: DraftDefinitionTarget, definitions: Sequence[VariableDefinition]
    ) -> None:
        variables = _build(definitions, variable_factory.build_environment_variable_from_mapping)
        if any(not variable.id for variable in variables):
            raise InvalidVariableDefinitionError("environment variable require a unique id")
        # Only secrets are encrypted, and a replacement stores exactly the submitted variables.
        encrypt_secret = (
            prepare_token_encryption(target.workspace_id)
            if any(isinstance(variable, SecretVariable) for variable in variables)
            else None
        )
        with self._session_factory.begin() as session:
            workflow = _require_draft(session, target, for_update=False)
            workflow.set_environment_variables(variables, encrypt_secret=encrypt_secret)
            _mark_edited(workflow, target)

    @override
    def patch_environment_variables(
        self, target: DraftDefinitionTarget, upserts: Sequence[VariableDefinition], deleted_ids: Sequence[str]
    ) -> None:
        variables = _build(upserts, variable_factory.build_environment_variable_from_mapping)
        # The merged result may keep stored secrets, which are encrypted again with the rest.
        encrypt_secret = prepare_token_encryption(target.workspace_id)
        with self._session_factory.begin() as session:
            workflow = _require_draft(session, target, for_update=True)
            try:
                merged = merge_environment_variable_patch(workflow.environment_variables, variables, deleted_ids)
            except ValueError as error:
                # The shared merge reports every rejected patch as ValueError.
                raise InvalidVariableDefinitionError(str(error)) from error
            workflow.set_environment_variables(merged, encrypt_secret=encrypt_secret)
            _mark_edited(workflow, target)


def _build(
    definitions: Sequence[VariableDefinition], build: Callable[[Mapping[str, Any]], VariableBase]
) -> list[VariableBase]:
    try:
        return [build(definition) for definition in definitions]
    except VariableError as error:
        raise InvalidVariableDefinitionError(str(error)) from error


def _require_draft(session: Session, target: DraftDefinitionTarget, *, for_update: bool) -> Workflow:
    query = (
        select(Workflow)
        .where(
            Workflow.tenant_id == target.workspace_id,
            Workflow.app_id == target.app_id,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
        .limit(1)
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True, autoflush=False)
    workflow = session.scalar(query)
    if workflow is None:
        raise AppDraftMissingError
    return workflow


def _mark_edited(workflow: Workflow, target: DraftDefinitionTarget) -> None:
    workflow.updated_by = target.editor_id
    workflow.updated_at = naive_utc_now()
