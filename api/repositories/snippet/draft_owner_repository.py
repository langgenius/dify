"""Resolves a snippet and its draft workflow inside the caller's workspace."""

from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums import WorkflowKind
from machinery.context import RequestContext
from models.snippet import CustomizedSnippet
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from services.snippet_draft_variables import SnippetNotFoundError
from services.workflow.draft_variables.contracts import DraftOwner
from services.workflow.draft_variables.owner_use_cases import DraftOwnerReader


class SQLAlchemySnippetDraftOwners(DraftOwnerReader):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def find(self, context: RequestContext, owner_id: str) -> DraftOwner:
        with self._session_factory() as session:
            snippet_id = session.scalar(
                select(CustomizedSnippet.id).where(
                    CustomizedSnippet.id == owner_id,
                    CustomizedSnippet.tenant_id == context.active_workspace_id,
                )
            )
            if snippet_id is None:
                raise SnippetNotFoundError
            return DraftOwner(
                owner_id=snippet_id,
                workflow_id=find_draft_workflow_id(
                    session, tenant_id=context.active_workspace_id, owner_id=snippet_id, kind=WorkflowKind.SNIPPET
                ),
            )
