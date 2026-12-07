"""Resolving a knowledge pipeline and its draft workflow on SQLite."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Pipeline
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyPipelineDraftOwnerRepository
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from tests.helpers.unit.model_factories import make_workflow


def _add_pipeline(session_factory: sessionmaker[Session], *, tenant_id: str = "tenant-1") -> str:
    with session_factory.begin() as session:
        pipeline = Pipeline(tenant_id=tenant_id, name="Draft pipeline")
        session.add(pipeline)
        session.flush()
        return pipeline.id


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyPipelineDraftOwnerRepository:
    return SQLAlchemyPipelineDraftOwnerRepository(session_factory=sqlite_session_factory)


def test_a_pipeline_is_resolved_with_its_draft_workflow(
    repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        published = make_workflow(tenant_id="tenant-1", app_id=pipeline_id, version="2026-01-01")
        draft = make_workflow(tenant_id="tenant-1", app_id=pipeline_id)
        session.add_all([published, draft])
        session.flush()
        draft_id = draft.id

    repository.require_draft_owner(workspace_id="tenant-1", owner_id=pipeline_id)

    assert repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id) == draft_id


def test_a_pipeline_without_a_draft_has_no_workflow(
    repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory)

    assert repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id) is None


def test_a_pipeline_outside_the_workspace_is_not_found(
    repository: SQLAlchemyPipelineDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    pipeline_id = _add_pipeline(sqlite_session_factory, tenant_id="tenant-2")

    with pytest.raises(RagPipelineResourceNotFoundError, match="Pipeline not found"):
        repository.require_draft_owner(workspace_id="tenant-1", owner_id=pipeline_id)
    with pytest.raises(RagPipelineResourceNotFoundError):
        repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=pipeline_id)
    with pytest.raises(RagPipelineResourceNotFoundError):
        repository.require_draft_owner(workspace_id="tenant-1", owner_id="00000000-0000-0000-0000-000000000000")
