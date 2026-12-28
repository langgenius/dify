import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.agent import build_agent_knowledge_authorization
from machinery.context import RequestContext
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_knowledge_repository import AgentKnowledgeRepository
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from services.agent.app_composer import AgentAppComposer
from services.agent.composer_tools import list_workspace_dify_tools
from services.agent.errors import InvalidComposerConfigError
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant
from services.evaluation_service import EvaluationService


def test_save_agent_app_composer_rejects_version_save_strategy(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    agent_app_repo = AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    knowledge = build_agent_knowledge_authorization(
        database_client=sqlite_session_factory, store=AgentKnowledgeRepository(session_factory=sqlite_session_factory)
    )
    composer = AgentAppComposer(
        store=agent_app_repo,
        authorize_knowledge=knowledge.authorize,
        authorize_publication_bindings=knowledge.authorize_publication,
        workspace_tools=list_workspace_dify_tools,
        tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(sqlite_session_factory)),
    )
    payload = ComposerSavePayload.model_validate(
        {
            "variant": ComposerVariant.AGENT_APP.value,
            "save_strategy": ComposerSaveStrategy.SAVE_AS_NEW_VERSION.value,
            "agent_soul": {"prompt": {"system_prompt": "x"}},
        }
    )

    with pytest.raises(InvalidComposerConfigError, match="Use the publish endpoint"):
        composer.save(
            RequestContext(request_id="request", trace_id=None, account_id="account-1", active_workspace_id="tenant-1"),
            "agent-1",
            payload,
        )
