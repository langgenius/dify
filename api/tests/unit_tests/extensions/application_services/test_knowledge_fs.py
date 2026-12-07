"""The KnowledgeFS composition root: what it wires, and that wiring needs no KnowledgeFS deployment."""

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.knowledge_fs import KnowledgeFSServices, build_knowledge_fs_services
from machinery.context import RequestContext
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.tidy.application import TidyService


def test_services_are_built_without_a_configured_deployment_and_fail_only_when_used(
    config_overrides: Callable[..., None], sqlite_session_factory: sessionmaker[Session]
) -> None:
    config_overrides(KNOWLEDGE_FS_BASE_URL=None)

    services = build_knowledge_fs_services(database_client=sqlite_session_factory)

    assert isinstance(services, KnowledgeFSServices)
    assert isinstance(services.tidy, TidyService)
    assert isinstance(services.space_settings, SpaceSettingsService)
    assert isinstance(services.quality, QualityService)
    assert isinstance(services.document_detail, DocumentDetailService)
    context = RequestContext(request_id="r", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.tidy.get_settings(context=context, control_space_id="space-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.space_settings.get_settings(context=context, control_space_id="space-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.quality.list_golden_questions(context=context, control_space_id="space-1", limit=20, cursor=None)
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.document_detail.get_outline(context=context, control_space_id="space-1", document_id="doc-1")
