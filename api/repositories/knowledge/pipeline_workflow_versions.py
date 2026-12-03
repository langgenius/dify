"""Read and mutate pipeline workflow versions inside bounded, owner-scoped sessions."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.llm_environment_variable import validate_llm_environment_model_references
from domain.workflow.reference import WorkflowRef
from factories import variable_factory
from fields.workflow_version_fields import WorkflowResponse, WorkflowResponseSource
from libs.datetime_utils import naive_utc_now
from models.dataset import Pipeline, PipelineDelivery
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.document_repository import has_unversioned_pipeline_delivery
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow, require_pipeline
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from repositories.workflow.version_repository import delete_workflow, list_workflow_versions, update_workflow
from services.errors.app import IsDraftWorkflowError, WorkflowHashNotEqualError, WorkflowNotFoundError
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError, PreparedRagPipelineDatasetUpdate
from services.rag_pipeline.entity.workflow import (
    DraftChanges,
    DraftRevision,
    PipelineScope,
    PublicationSource,
    StepInputs,
)
from services.workflow_restore import apply_published_workflow_snapshot_to_draft


def _view(workflow: Workflow, session: Session) -> WorkflowResponse:
    """Materialize masked variables and author projections while their session is open."""
    return WorkflowResponse.model_validate(WorkflowResponseSource(workflow, session=session))


def _source(draft: Workflow, pipeline: Pipeline) -> PublicationSource:
    return PublicationSource(
        draft.id,
        draft.graph,
        draft.serialized_features,
        draft._environment_variables,
        draft._conversation_variables,
        draft._rag_pipeline_variables,
        pipeline.workflow_id,
        pipeline.is_published,
    )


class PipelineWorkflowVersionRepository:
    def __init__(self, sessions: sessionmaker[Session], datasets: SQLAlchemyDatasetRepository) -> None:
        self._sessions = sessions
        self._datasets = datasets

    def read(self, scope: PipelineScope, *, draft: bool) -> WorkflowResponse | None:
        """Read a version of the admitted pipeline, returning None when it has no such version."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            workflow = get_pipeline_workflow(pipeline, session, published=not draft)
            return _view(workflow, session) if workflow else None

    def list_versions(
        self, scope: PipelineScope, page: int, limit: int, user_id: str | None, named_only: bool
    ) -> tuple[list[WorkflowResponse], bool]:
        """Page published snapshots in stable order and resolve their response fields before closing."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            rows, has_more = list_workflow_versions(
                session, pipeline.tenant_id, pipeline.id, page, limit, user_id, named_only
            )
            return [_view(row, session) for row in rows], has_more

    def sync(self, scope: PipelineScope, changes: DraftChanges) -> DraftRevision:
        """Serialize first-draft creation and stale-hash checks on the owning pipeline."""
        with self._sessions.begin() as session:
            pipeline = require_pipeline(session, scope, lock=True)
            draft = get_pipeline_workflow(pipeline, session, published=False, for_update=True)
            if draft and draft.unique_hash != changes.expected_hash:
                raise WorkflowHashNotEqualError()
            previous = (draft.graph, draft._conversation_variables) if draft else ()
            if draft is None:
                draft = Workflow(
                    tenant_id=pipeline.tenant_id,
                    app_id=pipeline.id,
                    _features="{}",
                    type=WorkflowType.RAG_PIPELINE,
                    version=Workflow.VERSION_DRAFT,
                    created_by=scope.context.account_id,
                )
                session.add(draft)
                if not pipeline.is_published:
                    pipeline.workflow_id = draft.id
            else:
                draft.updated_by = scope.context.account_id
                draft.updated_at = naive_utc_now()
            draft.graph = json.dumps(changes.graph)
            if changes.environment is not None:
                draft.environment_variables = [
                    variable_factory.build_environment_variable_from_mapping(v)
                    for v in Workflow.normalize_environment_variable_mappings(changes.environment)
                ]
            if changes.conversation is not None:
                draft.conversation_variables = [
                    variable_factory.build_conversation_variable_from_mapping(v) for v in changes.conversation
                ]
            if changes.variables is not None:
                draft.rag_pipeline_variables = changes.variables
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=pipeline.tenant_id,
                previous_payloads=previous,
                current_payloads=(draft.graph, draft._conversation_variables),
            )
            return DraftRevision(draft.unique_hash, draft.updated_at or draft.created_at)

    def restore(self, scope: PipelineScope, workflow_id: str) -> DraftRevision:
        """Copy only an owned published snapshot, keeping its source and draft locked through commit."""
        with self._sessions.begin() as session:
            pipeline = require_pipeline(session, scope, lock=True)
            source = session.scalar(
                select(Workflow)
                .where(
                    Workflow.id == workflow_id, Workflow.tenant_id == pipeline.tenant_id, Workflow.app_id == pipeline.id
                )
                .with_for_update()
            )
            if source is None:
                raise WorkflowNotFoundError("Workflow not found.")
            if source.version == Workflow.VERSION_DRAFT:
                raise IsDraftWorkflowError("source workflow must be published")
            draft = get_pipeline_workflow(pipeline, session, published=False, for_update=True)
            previous = (draft.graph, draft._conversation_variables) if draft else ()
            draft, created = apply_published_workflow_snapshot_to_draft(
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                source_workflow=source,
                draft_workflow=draft,
                account_id=scope.context.account_id,
                updated_at_factory=naive_utc_now,
            )
            if created:
                session.add(draft)
                if not pipeline.is_published:
                    pipeline.workflow_id = draft.id
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=pipeline.tenant_id,
                previous_payloads=previous,
                current_payloads=(draft.graph, draft._conversation_variables),
            )
            return DraftRevision(draft.unique_hash, draft.updated_at or draft.created_at)

    def publication_source(self, scope: PipelineScope) -> PublicationSource:
        """Materialize a validated draft revision for provider-backed preparation."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            draft = get_pipeline_workflow(pipeline, session, published=False)
            if draft is None:
                raise ValueError("No valid workflow found.")
            validate_llm_environment_model_references(
                graph=draft.graph_dict, environment_variables=draft.environment_variables
            )
            return _source(draft, pipeline)

    def publish(
        self, scope: PipelineScope, source: PublicationSource, changes: Sequence[PreparedRagPipelineDatasetUpdate]
    ) -> datetime:
        """Atomically bind the prepared version and dataset settings, rejecting concurrent changes."""
        with self._sessions.begin() as session:
            pipeline = require_pipeline(session, scope, lock=True)
            draft = get_pipeline_workflow(pipeline, session, published=False, for_update=True)
            if draft is None or _source(draft, pipeline) != source:
                raise DatasetConcurrentUpdateError("Draft changed during publication")
            for change in changes:
                if not self._datasets.stage_rag_pipeline_dataset_settings(session, change=change):
                    raise DatasetConcurrentUpdateError("Dataset changed during publication")
            published = Workflow(
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                type=draft.type,
                kind=draft.kind,
                version=Workflow.version_from_datetime(naive_utc_now()),
                graph=source.graph,
                _features=source.features,
                created_by=scope.context.account_id,
            )
            published.copy_serialized_variable_storage_from(draft)
            lock_new_workflow_upload_file_references(
                session,
                tenant_id=pipeline.tenant_id,
                current_payloads=(published.graph, published._conversation_variables),
            )
            session.add(published)
            pipeline.workflow_id = published.id
            pipeline.is_published = True
            return published.created_at

    def update(self, scope: PipelineScope, workflow_id: str, fields: dict[str, Any]) -> WorkflowResponse:
        """Update version labels under the same ownership and locking policy as deletion."""
        with self._sessions.begin() as session:
            pipeline = require_pipeline(session, scope, lock=True)
            workflow = update_workflow(
                session=session,
                workflow_ref=WorkflowRef(pipeline.tenant_id, pipeline.id, workflow_id),
                account_id=scope.context.account_id,
                data=fields,
            )
            if workflow is None:
                raise WorkflowNotFoundError("Workflow not found")
            return _view(workflow, session)

    def delete(self, scope: PipelineScope, workflow_id: str) -> list[str]:
        """Delete an inactive version and return retirement candidates after commit."""
        with self._sessions.begin() as session:
            pipeline = require_pipeline(session, scope, lock=True)
            pending = select(PipelineDelivery.id).where(
                PipelineDelivery.payload["tenant_id"].as_string() == pipeline.tenant_id,
                PipelineDelivery.payload["pipeline_id"].as_string() == pipeline.id,
                PipelineDelivery.payload["workflow_id"].as_string() == workflow_id,
            )
            if session.scalar(pending.limit(1)) is not None or has_unversioned_pipeline_delivery(
                session, scope.dataset, pipeline.id
            ):
                raise WorkflowInUseError("Cannot delete a workflow version with pending pipeline runs")
            try:
                return delete_workflow(
                    session=session,
                    workflow_ref=WorkflowRef(pipeline.tenant_id, pipeline.id, workflow_id),
                    active_version_id=pipeline.workflow_id,
                )
            except (DraftWorkflowDeletionError, WorkflowInUseError):
                raise
            except ValueError as exc:
                raise WorkflowNotFoundError(str(exc)) from exc

    def step_inputs(self, scope: PipelineScope, *, draft: bool) -> StepInputs:
        """Read graph inputs without loading accounts or decrypting environment secrets."""
        with self._sessions() as session:
            workflow = get_pipeline_workflow(require_pipeline(session, scope), session, published=not draft)
            if workflow is None:
                raise ValueError("Workflow not initialized")
            return StepInputs(workflow.graph_dict.get("nodes", []), workflow.rag_pipeline_variables)
