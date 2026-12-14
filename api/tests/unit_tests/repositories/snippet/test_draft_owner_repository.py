"""Resolving a snippet and its draft workflow on SQLite."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from enums import WorkflowKind
from models.snippet import CustomizedSnippet
from repositories.snippet.draft_owner_repository import SQLAlchemySnippetDraftOwnerRepository
from services.errors.snippet import SnippetNotFoundError
from tests.helpers.unit.model_factories import make_workflow


def _add_snippet(session_factory: sessionmaker[Session], *, tenant_id: str = "tenant-1") -> str:
    with session_factory.begin() as session:
        snippet = CustomizedSnippet(tenant_id=tenant_id, name="Draft snippet", type="node")
        session.add(snippet)
        session.flush()
        return snippet.id


def _add_draft(session_factory: sessionmaker[Session], owner_id: str, *, kind: WorkflowKind) -> str:
    with session_factory.begin() as session:
        workflow = make_workflow(tenant_id="tenant-1", app_id=owner_id, kind=kind)
        session.add(workflow)
        session.flush()
        return workflow.id


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemySnippetDraftOwnerRepository:
    return SQLAlchemySnippetDraftOwnerRepository(session_factory=sqlite_session_factory)


def test_a_snippet_is_resolved_with_its_snippet_draft_workflow(
    repository: SQLAlchemySnippetDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    snippet_id = _add_snippet(sqlite_session_factory)
    workflow_id = _add_draft(sqlite_session_factory, snippet_id, kind=WorkflowKind.SNIPPET)

    repository.require_draft_owner(workspace_id="tenant-1", owner_id=snippet_id)

    assert repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=snippet_id) == workflow_id


def test_a_snippet_without_a_snippet_draft_has_no_workflow(
    repository: SQLAlchemySnippetDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    snippet_id = _add_snippet(sqlite_session_factory)
    _add_draft(sqlite_session_factory, snippet_id, kind=WorkflowKind.STANDARD)

    assert repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=snippet_id) is None


def test_a_snippet_outside_the_workspace_is_not_found(
    repository: SQLAlchemySnippetDraftOwnerRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    snippet_id = _add_snippet(sqlite_session_factory, tenant_id="tenant-2")

    with pytest.raises(SnippetNotFoundError, match="Snippet not found"):
        repository.require_draft_owner(workspace_id="tenant-1", owner_id=snippet_id)
    with pytest.raises(SnippetNotFoundError):
        repository.find_draft_workflow_id(workspace_id="tenant-1", owner_id=snippet_id)
    with pytest.raises(SnippetNotFoundError):
        repository.require_draft_owner(workspace_id="tenant-1", owner_id="00000000-0000-0000-0000-000000000000")
