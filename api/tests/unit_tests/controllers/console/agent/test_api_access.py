"""Exercise Agent Console routes with real admission and persistence."""

import json
from collections.abc import Callable, Generator, Iterator, Mapping
from csv import DictReader
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Self, override
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from celery import Celery
from celery import current_app as current_celery_app
from celery.signals import before_task_publish
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.history import State as HistoryState
from dify_agent.protocol import (
    RunEvent,
    RunFailedEvent,
    RunFailedEventData,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from flask import Blueprint, Flask, request
from flask.testing import FlaskClient
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool
from werkzeug.serving import make_server
from werkzeug.test import TestResponse
from yarl import URL

from clients.agent_backend import AgentBackendHTTPError, FakeAgentBackendRunClient
from constants import COOKIE_NAME_ACCESS_TOKEN, HEADER_NAME_CSRF_TOKEN
from controllers.console import console_ns
from controllers.console.agent import log_export as log_export_controller
from controllers.console.agent.api_access import AgentApiAccessApi, AgentApiStatusApi
from controllers.console.agent.audio import (
    AgentChatMessageAudioApi,
    AgentChatMessageTextApi,
    AgentTextToSpeechVoicesApi,
)
from controllers.console.agent.build_session import (
    AgentBuildDraftApi,
    AgentBuildDraftApplyApi,
    AgentBuildDraftCheckoutApi,
    AgentDebugConversationRefreshApi,
)
from controllers.console.agent.call_agent_checklist import WorkflowCallAgentChecklistApi
from controllers.console.agent.call_targets import (
    AgentCallTargetCardApi,
    AgentCallTargetListApi,
    AgentCallTargetReferencesApi,
    WorkflowCallTargetCardApi,
    WorkflowCallTargetListApi,
    WorkflowCallTargetReferencesApi,
)
from controllers.console.agent.composer import (
    AgentComposerApi,
    AgentComposerCandidatesApi,
    AgentComposerValidateApi,
    SnippetAgentComposerApi,
    SnippetAgentComposerCandidatesApi,
    SnippetAgentComposerCopyFromRosterApi,
    SnippetAgentComposerImpactApi,
    SnippetAgentComposerSaveToRosterApi,
    SnippetAgentComposerValidateApi,
    WorkflowAgentComposerApi,
    WorkflowAgentComposerCandidatesApi,
    WorkflowAgentComposerCopyFromRosterApi,
    WorkflowAgentComposerImpactApi,
    WorkflowAgentComposerSaveToRosterApi,
    WorkflowAgentComposerValidateApi,
)
from controllers.console.agent.log_export import (
    AgentLogExportApi,
    AgentLogExportCancelApi,
    AgentLogExportDownloadUrlApi,
    AgentLogExportLatestApi,
    AgentLogExportPreviewApi,
    AgentLogExportTaskApi,
)
from controllers.console.agent.roster import (
    AgentAppApi,
    AgentAppCopyApi,
    AgentAppListApi,
    AgentInviteOptionsApi,
    AgentLogIdentityOptionsApi,
    AgentLogMessagesApi,
    AgentLogsApi,
    AgentLogSourcesApi,
    AgentPublishApi,
    AgentRosterVersionDetailApi,
    AgentRosterVersionRestoreApi,
    AgentRosterVersionsApi,
    AgentStatisticsSummaryApi,
)
from controllers.console.agent_call_files import (
    AgentLogCallFileApi,
    NativeTargetCallFileApi,
    WorkflowLastRunCallFileApi,
    WorkflowLogCallFileApi,
)
from controllers.console.agent_call_logs import (
    AgentAppCallLogsApi,
    NativeTargetCallLogsApi,
    PreviewCallStatusesApi,
    WorkflowLastRunCallLogsApi,
    WorkflowNodeCallLogsApi,
)
from controllers.console.app.agent_config_inspector import (
    AgentConfigFilesUploadApi,
    AgentConfigFilesUploadByAgentApi,
    AgentConfigManifestApi,
    AgentConfigManifestByAgentApi,
    AgentConfigSkillFileDownloadByAgentApi,
)
from controllers.console.app.app import AppApiStatus, AppNameApi, AppSiteStatus
from controllers.console.app.completion import (
    AgentBuildChatFinalizeApi,
    AgentChatMessageApi,
    AgentChatMessageStopApi,
    ChatMessageApi,
)
from controllers.console.app.message import AgentChatMessageListApi
from controllers.console.app.webapp_access import AppWebAppAccessApi, AppWebAppAccessSubjectsApi
from controllers.console.app.workflow import PublishedWorkflowApi
from controllers.console.app.workflow_app_log import WorkflowAppLogAgentCallNodesApi
from controllers.console.app.workflow_run import WorkflowRunNodeExecutionListApi
from controllers.console.wraps import _is_setup_completed
from controllers.files.log_export_files import LogExportFileDownloadApi
from core.app.apps.agent_app import app_generator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.plugin.impl import base as plugin_http
from enums import DeploymentEdition
from events.app_event import app_was_created, app_was_updated
from extensions.application_services.agent import build_agent_knowledge_authorization
from extensions.ext_application_services import application_services, build_application_services
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.storage.storage_type import StorageType
from graphon.variables.segments import StringSegment
from libs.datetime_utils import naive_utc_now, utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, DifySetup, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole, TenantStatus
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentHomeSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentSoulConfig,
    AgentSoulModelConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
)
from models.engine import db
from models.enums import ApiTokenType, ConversationFromSource, CreatorUserRole
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
)
from models.knowledge_fs_cutover import (
    KnowledgeFSCutoverRevisionWatermark,
    KnowledgeFSWorkspaceCutoverLedger,
    KnowledgeFSWorkspaceCutoverPhase,
)
from models.model import (
    ApiToken,
    App,
    AppMode,
    AppModelConfig,
    Conversation,
    InstalledApp,
    Message,
    MessageAgentThought,
    Site,
    UploadFile,
)
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill
from models.snippet import CustomizedSnippet, SnippetType
from models.workflow import Workflow, WorkflowDraftVariable, WorkflowType
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_knowledge_repository import AgentKnowledgeRepository
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from services.agent.agent_config_contracts import AgentConfigVersionKind as ConfigServiceVersionKind
from services.agent.app_composer import AgentAppComposer
from services.agent.composer_tools import list_workspace_dify_tools
from services.agent.console_runtime import AgentConsoleRuntime
from services.agent.observability_contracts import AgentLogExportFilters
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.app_task_service import AppTaskControlService
from services.enterprise.base import EnterpriseRequest
from services.enterprise.enterprise_service import EnterpriseService
from services.entities.app_entities import AppEvent
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from services.retention import log_export_storage as log_export_storage_module
from services.retention.log_export_task import AgentLogExportTask, LogExportStatus
from tasks.log_export_tasks import prepare_log_export_task
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.log_export_fixtures import LogExportArchiveStorageIo, LogExportRedisIo, LogExportStorageIo
from tests.helpers.unit.model_factories import (
    make_app,
    make_conversation,
    make_dataset,
    make_end_user,
    make_message,
    make_upload_file,
    make_workflow,
)
from tests.helpers.unit.rbac_fakes import RBACDomain
from tests.unit_tests.services.test_app_task_service import _AppTaskServiceStopredis as _StopRedis


@dataclass(frozen=True)
class Harness:
    client: FlaskClient
    sessions: sessionmaker[Session]
    account_id: str
    tenant_id: str
    headers: dict[str, str]
    redis: LogExportRedisIo

    def create_agent(
        self, *, published: bool = False, tenant_id: str | None = None, name: str = "Agent"
    ) -> tuple[str, str]:
        tenant_id = tenant_id or self.tenant_id
        with self.sessions.begin() as session:
            app = App(
                tenant_id=tenant_id,
                name="Agent App",
                mode=AppMode.AGENT,
                created_by=self.account_id,
                maintainer=self.account_id,
                enable_api=False,
                enable_site=False,
                api_rpm=60,
                api_rph=600,
            )
            session.add(app)
            session.flush()
            agent = Agent(
                tenant_id=tenant_id,
                name=name,
                app_id=app.id,
                created_by=self.account_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                active_config_snapshot_id=str(uuid4()) if published else None,
            )
            session.add(agent)
            session.flush()
            if published:
                session.add(
                    AgentConfigRevision(
                        tenant_id=tenant_id,
                        agent_id=agent.id,
                        current_snapshot_id=agent.active_config_snapshot_id,
                        revision=1,
                        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                    )
                )
            return agent.id, app.id

    def get(self, agent_id: str) -> TestResponse:
        return self.client.get(f"/console/api/agent/{agent_id}/api-access", headers=self.headers)

    def set(self, agent_id: str, enabled: bool) -> TestResponse:
        return self.client.post(
            f"/console/api/agent/{agent_id}/api-enable", headers=self.headers, json={"enable_api": enabled}
        )


@cache
def _agent_console_app() -> Flask:
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    manager = DifyLoginManager()
    manager.request_loader(load_user_from_request)
    manager.unauthorized_handler(unauthorized_handler)
    manager.init_app(app)
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    workflow_composer = "/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/agent-composer"
    snippet_composer = "/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/agent-composer"
    api.add_resource(WorkflowAgentComposerApi, workflow_composer)
    api.add_resource(WorkflowAgentComposerImpactApi, f"{workflow_composer}/impact")
    api.add_resource(WorkflowAgentComposerCopyFromRosterApi, f"{workflow_composer}/copy-from-roster")
    api.add_resource(WorkflowAgentComposerValidateApi, f"{workflow_composer}/validate")
    api.add_resource(WorkflowAgentComposerCandidatesApi, f"{workflow_composer}/candidates")
    api.add_resource(WorkflowAgentComposerSaveToRosterApi, f"{workflow_composer}/save-to-roster")
    api.add_resource(WorkflowCallAgentChecklistApi, "/apps/<uuid:app_id>/workflows/draft/call-agent-checklist")
    api.add_resource(PublishedWorkflowApi, "/apps/<uuid:app_id>/workflows/publish")
    api.add_resource(WorkflowCallTargetListApi, f"{workflow_composer}/call-agents")
    api.add_resource(WorkflowCallTargetReferencesApi, f"{workflow_composer}/call-agents/references")
    api.add_resource(WorkflowCallTargetCardApi, f"{workflow_composer}/call-agents/<string:kind>/<uuid:target_id>/card")
    api.add_resource(WorkflowAgentComposerImpactApi, f"{workflow_composer}/impact")
    api.add_resource(WorkflowAgentComposerCopyFromRosterApi, f"{workflow_composer}/copy-from-roster")
    api.add_resource(WorkflowAgentComposerValidateApi, f"{workflow_composer}/validate")
    api.add_resource(WorkflowAgentComposerCandidatesApi, f"{workflow_composer}/candidates")
    api.add_resource(WorkflowAgentComposerSaveToRosterApi, f"{workflow_composer}/save-to-roster")
    api.add_resource(SnippetAgentComposerApi, snippet_composer)
    api.add_resource(SnippetAgentComposerImpactApi, f"{snippet_composer}/impact")
    api.add_resource(SnippetAgentComposerCopyFromRosterApi, f"{snippet_composer}/copy-from-roster")
    api.add_resource(SnippetAgentComposerValidateApi, f"{snippet_composer}/validate")
    api.add_resource(SnippetAgentComposerCandidatesApi, f"{snippet_composer}/candidates")
    api.add_resource(SnippetAgentComposerSaveToRosterApi, f"{snippet_composer}/save-to-roster")
    api.add_resource(AgentConfigManifestApi, "/apps/<uuid:app_id>/agent/config/manifest")
    api.add_resource(AgentConfigFilesUploadApi, "/apps/<uuid:app_id>/agent/config/files/batch")
    api.add_resource(AgentConfigManifestByAgentApi, "/agent/<uuid:agent_id>/config/manifest")
    api.add_resource(AgentConfigFilesUploadByAgentApi, "/agent/<uuid:agent_id>/config/files/batch")
    api.add_resource(
        AgentConfigSkillFileDownloadByAgentApi, "/agent/<uuid:agent_id>/config/skills/<string:name>/files/download"
    )
    api.add_resource(AgentChatMessageApi, "/agent/<uuid:agent_id>/chat-messages")
    api.add_resource(ChatMessageApi, "/apps/<uuid:app_id>/chat-messages")
    api.add_resource(AgentBuildChatFinalizeApi, "/agent/<uuid:agent_id>/build-chat/finalize")
    api.add_resource(AgentChatMessageStopApi, "/agent/<uuid:agent_id>/chat-messages/<string:task_id>/stop")
    api.add_resource(AgentChatMessageAudioApi, "/agent/<uuid:agent_id>/audio-to-text")
    api.add_resource(AgentChatMessageTextApi, "/agent/<uuid:agent_id>/text-to-audio")
    api.add_resource(AgentTextToSpeechVoicesApi, "/agent/<uuid:agent_id>/text-to-audio/voices")
    api.add_resource(AgentComposerApi, "/agent/<uuid:agent_id>/composer")
    api.add_resource(AgentComposerCandidatesApi, "/agent/<uuid:agent_id>/composer/candidates")
    api.add_resource(AgentComposerValidateApi, "/agent/<uuid:agent_id>/composer/validate")
    agent_targets = "/agent/<uuid:agent_id>/composer/call-agents"
    api.add_resource(AgentCallTargetListApi, agent_targets)
    api.add_resource(AgentCallTargetReferencesApi, f"{agent_targets}/references")
    api.add_resource(AgentCallTargetCardApi, f"{agent_targets}/<string:kind>/<uuid:target_id>/card")
    api.add_resource(AgentComposerCandidatesApi, "/agent/<uuid:agent_id>/composer/candidates")
    api.add_resource(AgentComposerValidateApi, "/agent/<uuid:agent_id>/composer/validate")
    api.add_resource(AppApiStatus, "/apps/<uuid:app_id>/api-enable")
    api.add_resource(AppSiteStatus, "/apps/<uuid:app_id>/site-enable")
    api.add_resource(AppNameApi, "/apps/<uuid:app_id>/name")
    api.add_resource(AppWebAppAccessApi, "/apps/<uuid:app_id>/webapp-access")
    api.add_resource(AppWebAppAccessSubjectsApi, "/apps/<uuid:app_id>/webapp-access/subjects")
    api.add_resource(AgentApiAccessApi, "/agent/<uuid:agent_id>/api-access")
    api.add_resource(AgentApiStatusApi, "/agent/<uuid:agent_id>/api-enable")
    api.add_resource(AgentAppListApi, "/agent")
    api.add_resource(AgentInviteOptionsApi, "/agent/invite-options")
    api.add_resource(AgentLogsApi, "/agent/<uuid:agent_id>/logs")
    api.add_resource(AgentLogIdentityOptionsApi, "/agent/<uuid:agent_id>/logs/identity-options")
    api.add_resource(AgentLogExportPreviewApi, "/agent/<uuid:agent_id>/log-exports/preview")
    api.add_resource(AgentLogExportApi, "/agent/<uuid:agent_id>/log-exports")
    api.add_resource(AgentLogExportLatestApi, "/agent/<uuid:agent_id>/log-exports/latest")
    api.add_resource(AgentLogExportTaskApi, "/agent/<uuid:agent_id>/log-exports/<uuid:task_id>")
    api.add_resource(AgentLogExportCancelApi, "/agent/<uuid:agent_id>/log-exports/<uuid:task_id>/cancel")
    api.add_resource(AgentLogExportDownloadUrlApi, "/agent/<uuid:agent_id>/log-exports/<uuid:task_id>/download-url")
    api.add_resource(AgentLogMessagesApi, "/agent/<uuid:agent_id>/logs/<uuid:conversation_id>/messages")
    call_log_routes = {
        AgentLogCallFileApi,
        AgentAppCallLogsApi,
        NativeTargetCallLogsApi,
        NativeTargetCallFileApi,
        WorkflowAppLogAgentCallNodesApi,
        WorkflowLastRunCallFileApi,
        PreviewCallStatusesApi,
        WorkflowLastRunCallLogsApi,
        WorkflowLogCallFileApi,
        WorkflowNodeCallLogsApi,
        WorkflowRunNodeExecutionListApi,
    }
    for resource in console_ns.resources:
        if resource.resource in call_log_routes:
            api.add_resource(resource.resource, *resource.urls, **resource.kwargs)
    api.add_resource(AgentChatMessageListApi, "/agent/<uuid:agent_id>/chat-messages")
    api.add_resource(AgentLogSourcesApi, "/agent/<uuid:agent_id>/log-sources")
    api.add_resource(AgentStatisticsSummaryApi, "/agent/<uuid:agent_id>/statistics/summary")
    api.add_resource(AgentAppCopyApi, "/agent/<uuid:agent_id>/copy")
    api.add_resource(AgentPublishApi, "/agent/<uuid:agent_id>/publish")
    api.add_resource(AgentAppApi, "/agent/<uuid:agent_id>")
    api.add_resource(AgentBuildDraftApi, "/agent/<uuid:agent_id>/build-draft")
    api.add_resource(AgentBuildDraftCheckoutApi, "/agent/<uuid:agent_id>/build-draft/checkout")
    api.add_resource(AgentBuildDraftApplyApi, "/agent/<uuid:agent_id>/build-draft/apply")
    api.add_resource(AgentDebugConversationRefreshApi, "/agent/<uuid:agent_id>/debug-conversation/refresh")
    api.add_resource(AgentRosterVersionsApi, "/agent/<uuid:agent_id>/versions")
    api.add_resource(AgentRosterVersionDetailApi, "/agent/<uuid:agent_id>/versions/<uuid:version_id>")
    api.add_resource(AgentRosterVersionRestoreApi, "/agent/<uuid:agent_id>/versions/<uuid:version_id>/restore")
    app.register_blueprint(blueprint)
    files_api = ExternalApi(app)
    files_api.add_resource(LogExportFileDownloadApi, "/files/log-exports/<string:export_kind>/<uuid:task_id>")
    return app


@pytest.fixture
def harness(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    log_export_redis: LogExportRedisIo,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Harness]:
    with config_overrides_context(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        RBAC_ENABLED=False,
        LOGIN_DISABLED=False,
        INIT_PASSWORD="",
        SECRET_KEY="agent-access-test-secret-at-least-32-bytes",
        CONSOLE_API_URL="https://console.example.test",
        CONSOLE_WEB_URL="",
        SERVICE_API_URL="https://api.example.test/v1",
    ):
        app = _agent_console_app()
        monkeypatch.setitem(app.config, "SQLALCHEMY_DATABASE_URI", str(sqlite_engine.url))
        monkeypatch.setitem(db._app_engines, app, {None: sqlite_engine})
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=log_export_redis.client,
        )
        monkeypatch.setitem(app.extensions, "application_services", services)
        bind_account_loader(app, services.accounts.identity.load_user)
        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            account = Account(
                email="agent-access@example.com", name="Owner", status=AccountStatus.ACTIVE, initialized_at=now
            )
            account.last_active_at = now
            tenant = Tenant(name="Workspace")
            session.add_all([account, tenant, DifySetup(version="test")])
            session.flush()
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER, current=True
                )
            )
            account_id, tenant_id = account.id, tenant.id
        with app.app_context():
            _is_setup_completed.reset_success()
            assert _is_setup_completed()
            db.session.remove()
        client = app.test_client()
        csrf = generate_csrf_token(account_id)
        client.set_cookie(_real_cookie_name("csrf_token"), csrf)
        headers = {
            "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
            HEADER_NAME_CSRF_TOKEN: csrf,
        }
        try:
            yield Harness(client, sqlite_session_factory, account_id, tenant_id, headers, log_export_redis)
        finally:
            _is_setup_completed.reset_success()
            with app.app_context():
                db.session.remove()


def test_get_access_preserves_response_and_counts_only_owned_or_legacy_app_keys(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    with harness.sessions.begin() as session:
        session.add_all(
            [
                ApiToken(type=ApiTokenType.APP, token="own", app_id=app_id, tenant_id=harness.tenant_id),
                ApiToken(type=ApiTokenType.APP, token="legacy", app_id=app_id, tenant_id=None),
                ApiToken(type=ApiTokenType.APP, token="foreign", app_id=app_id, tenant_id=str(uuid4())),
                ApiToken(type=ApiTokenType.APP, token="other", app_id=str(uuid4()), tenant_id=harness.tenant_id),
            ]
        )
    response = harness.get(agent_id)
    assert response.status_code == HTTPStatus.OK
    assert response.get_json() == {
        "access_ready": True,
        "enabled": False,
        "service_api_base_url": "https://api.example.test/v1",
        "streaming_only": True,
        "chat_endpoint": "https://api.example.test/v1/chat-messages",
        "stop_endpoint": "https://api.example.test/v1/chat-messages/{task_id}/stop",
        "conversations_endpoint": "https://api.example.test/v1/conversations",
        "messages_endpoint": "https://api.example.test/v1/messages",
        "files_upload_endpoint": "https://api.example.test/v1/files/upload",
        "parameters_endpoint": "https://api.example.test/v1/parameters",
        "info_endpoint": "https://api.example.test/v1/info",
        "meta_endpoint": "https://api.example.test/v1/meta",
        "api_rpm": 60,
        "api_rph": 600,
        "api_key_count": 2,
    }


def test_setting_access_is_committed_before_event_and_notifies_only_on_change(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    events: list[tuple[str, bool]] = []

    def on_update(sender: object) -> None:
        assert isinstance(sender, AppEvent)
        with harness.sessions() as session:
            app = session.get(App, sender.id)
            assert app is not None
            events.append((sender.tenant_id, app.enable_api))

    app_was_updated.connect(on_update, weak=False)
    try:
        assert harness.set(agent_id, True).get_json()["enabled"] is True
        assert harness.set(agent_id, True).get_json()["enabled"] is True
        assert harness.set(agent_id, False).get_json()["enabled"] is False
    finally:
        app_was_updated.disconnect(on_update)
    assert events == [(harness.tenant_id, True), (harness.tenant_id, False)]
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert app.updated_by == harness.account_id
        assert not app.enable_api


def test_unpublished_cannot_enable_and_foreign_agents_are_not_found(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    assert harness.get(agent_id).get_json()["access_ready"] is False
    response = harness.set(agent_id, True)
    assert response.status_code == HTTPStatus.CONFLICT
    assert response.get_json()["code"] == "agent_not_published"
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert not app.enable_api
    foreign_id, _ = harness.create_agent(published=True, tenant_id=str(uuid4()))
    assert harness.get(foreign_id).status_code == HTTPStatus.NOT_FOUND
    assert harness.set(foreign_id, True).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("surface", ["api", "site"])
def test_generic_app_routes_reject_unpublished_agent_access(harness: Harness, surface: str) -> None:
    _, app_id = harness.create_agent()
    response = harness.client.post(
        f"/console/api/apps/{app_id}/{surface}-enable", headers=harness.headers, json={f"enable_{surface}": True}
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.get_json()["code"] == "agent_not_published"
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert not app.enable_api
        assert not app.enable_site


def test_log_identity_search_requires_a_keyword_and_an_owned_agent(harness: Harness) -> None:
    agent_id, _ = harness.create_agent()
    foreign_id, _ = harness.create_agent(tenant_id=str(uuid4()))
    path = f"/console/api/agent/{agent_id}/logs/identity-options"
    response = harness.client.get(path, headers=harness.headers, query_string={"keyword": "001"})
    assert response.status_code == HTTPStatus.OK
    assert response.json == {"data": []}
    response = harness.client.get(path, headers=harness.headers, query_string={"keyword": " "})
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    response = harness.client.get(
        f"/console/api/agent/{foreign_id}/logs/identity-options",
        headers=harness.headers,
        query_string={"keyword": "001"},
    )
    assert response.status_code == HTTPStatus.NOT_FOUND


def test_log_export_preview_is_scoped_and_requires_export_entitlement(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_id, _ = harness.create_agent()
    foreign_id, _ = harness.create_agent(tenant_id=str(uuid4()))
    path = f"/console/api/agent/{agent_id}/log-exports/preview"
    response = harness.client.get(path, headers=harness.headers, query_string={"end_user_ids[0]": str(uuid4())})
    assert response.status_code == HTTPStatus.OK
    assert response.json == {"counts": {"log_count": 0, "row_count": 0}}
    response = harness.client.get(path, headers=harness.headers, query_string={"sources": "workflow:invalid"})
    assert response.status_code == HTTPStatus.BAD_REQUEST
    response = harness.client.get(f"/console/api/agent/{foreign_id}/log-exports/preview", headers=harness.headers)
    assert response.status_code == HTTPStatus.NOT_FOUND

    monkeypatch.setattr(log_export_controller, "is_cloud_edition_billing_paid_plan", lambda _tenant_id: False)
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        response = harness.client.get(path, headers=harness.headers)
        create = harness.client.post(path.removesuffix("/preview"), headers=harness.headers, json={})
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.get_json()["code"] == "paid_plan_required"
    assert create.status_code == HTTPStatus.FORBIDDEN
    assert create.get_json()["code"] == "paid_plan_required"

    with harness.sessions.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.EDITOR
    response = harness.client.get(path, headers=harness.headers)
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.get_json()["code"] == "forbidden"
    create = harness.client.post(path.removesuffix("/preview"), headers=harness.headers, json={})
    assert create.status_code == HTTPStatus.FORBIDDEN
    assert create.get_json()["code"] == "forbidden"


def test_create_agent_log_export_dispatches_utc_filters_and_prepares_the_csv(
    harness: Harness,
    log_export_publish: MagicMock,
    log_export_storage: LogExportStorageIo,
) -> None:
    publish = log_export_publish
    uploaded: dict[str, list[dict[str, str]]] = {}

    def upload(key: str, path: Path) -> None:
        with path.open(encoding="utf-8-sig", newline="") as csv_file:
            uploaded[key] = list(DictReader(csv_file))

    save_from_path = log_export_storage.save_from_path
    save_from_path.side_effect = upload
    agent_id, app_id = harness.create_agent()
    foreign_id, _ = harness.create_agent(tenant_id=str(uuid4()))
    end_user_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
    account_conversation_id, account_message_id = (str(uuid4()) for _ in range(2))
    with harness.sessions.begin() as session:
        account = session.get(Account, harness.account_id)
        assert account is not None
        account.timezone = "Asia/Shanghai"
        session.add_all(
            [
                make_end_user(end_user_id=end_user_id, tenant_id=harness.tenant_id, session_id="customer-001"),
                make_conversation(
                    conversation_id=conversation_id,
                    app_id=app_id,
                    mode=AppMode.AGENT,
                    from_source=ConversationFromSource.API,
                    from_end_user_id=end_user_id,
                ),
                make_message(
                    message_id=message_id,
                    app_id=app_id,
                    conversation_id=conversation_id,
                    query="What are the next steps?",
                    answer="Review the report.",
                    message={},
                    from_source=ConversationFromSource.API,
                    from_end_user_id=end_user_id,
                    invoke_from="web-app",
                    created_at=datetime(2026, 7, 23, 7, 30, tzinfo=UTC),
                ),
                make_conversation(
                    conversation_id=account_conversation_id,
                    app_id=app_id,
                    mode=AppMode.AGENT,
                    from_source=ConversationFromSource.CONSOLE,
                    from_account_id=harness.account_id,
                ),
                make_message(
                    message_id=account_message_id,
                    app_id=app_id,
                    conversation_id=account_conversation_id,
                    query="Check status",
                    answer="Ready",
                    message={},
                    from_source=ConversationFromSource.CONSOLE,
                    from_account_id=harness.account_id,
                    invoke_from="explore",
                    created_at=datetime(2026, 7, 23, 7, 40, tzinfo=UTC),
                ),
            ]
        )

    agent_url = f"/console/api/agent/{agent_id}"
    base = f"{agent_url}/log-exports"
    account_logs = harness.client.get(
        f"{agent_url}/logs", headers=harness.headers, query_string={"account_ids[0]": harness.account_id}
    )
    assert account_logs.status_code == HTTPStatus.OK
    assert [row["account_id"] for row in account_logs.get_json()["data"]] == [harness.account_id]
    preview = harness.client.get(
        f"{base}/preview",
        headers=harness.headers,
        query_string={"end_user_ids": end_user_id, "account_ids[0]": harness.account_id},
    )
    assert (preview.status_code, preview.json) == (HTTPStatus.OK, {"counts": {"log_count": 2, "row_count": 2}})
    labels = [{"id": end_user_id, "source": "end-user", "label": "customer-001"}]
    response = harness.client.post(
        base,
        headers=harness.headers,
        json={
            "sources": [f"webapp:{app_id}"],
            "end_user_ids": [end_user_id],
            "account_ids": [harness.account_id],
            "start": "2026-07-23 15:00",
            "end": "2026-07-23 16:00",
            "identity_labels": labels,
            "estimated_rows": 5,
        },
    )
    assert response.status_code == HTTPStatus.ACCEPTED
    task_id = response.get_json()["task_id"]
    assert response.json == {"task_id": task_id, "status": "pending", "estimated_rows": 5}
    task_key = f"agent_log_export:{{{harness.tenant_id}}}:{agent_id}:{task_id}"
    task = AgentLogExportTask.model_validate_json(harness.redis.get(task_key))
    assert task.app_id == agent_id
    assert task.tenant_id == harness.tenant_id
    assert task.requested_by == harness.account_id
    assert task.estimated_rows == 5
    assert task.filters.sources == (f"webapp:{app_id}",)
    assert task.filters.end_user_ids == (end_user_id,)
    assert task.filters.account_ids == (harness.account_id,)
    assert task.filters.start == datetime(2026, 7, 23, 7, tzinfo=UTC)
    assert task.filters.end == datetime(2026, 7, 23, 8, tzinfo=UTC)
    assert task.expires_at is None
    assert (
        harness.redis.get(f"agent_log_export_latest:{{{harness.tenant_id}}}:{agent_id}:{harness.account_id}") == task_id
    )
    arguments = {"tenant_id": harness.tenant_id, "app_id": agent_id, "task_id": task_id, "export_kind": "agent"}
    publish.assert_called_once_with(kwargs=arguments, task_id=task_id)
    pending = harness.client.get(f"{base}/{task_id}", headers=harness.headers)
    assert (pending.status_code, pending.json) == (
        HTTPStatus.OK,
        {"task_id": task_id, "status": "pending", "estimated_rows": 5, "progress": None},
    )

    for source in ("webapp:", "webapp:not-an-app-id", "workflow:"):
        assert (
            harness.client.get(f"{base}/preview", headers=harness.headers, query_string={"sources": source}).status_code
            == HTTPStatus.BAD_REQUEST
        )
        assert (
            harness.client.post(base, headers=harness.headers, json={"sources": [source]}).status_code
            == HTTPStatus.BAD_REQUEST
        )
    for body in ({"sources": ["unknown-source"]}, {"start": "2026-07-23 16:00", "end": "2026-07-23 15:00"}):
        response = harness.client.post(base, headers=harness.headers, json=body)
        assert response.status_code == HTTPStatus.BAD_REQUEST
    response = harness.client.post(f"/console/api/agent/{foreign_id}/log-exports", headers=harness.headers, json={})
    assert response.status_code == HTTPStatus.NOT_FOUND
    harness.redis.reject_submission = True
    blocked = harness.client.post(base, headers=harness.headers, json={})
    assert (blocked.status_code, blocked.get_json()["code"]) == (429, "log_export_limit_reached")
    publish.assert_called_once()

    published_arguments = publish.call_args.kwargs["kwargs"]
    with harness.client.application.app_context():
        prepare_log_export_task.run(**published_arguments)
        prepare_log_export_task.run(**published_arguments)

    ready = AgentLogExportTask.model_validate_json(harness.redis.get(task_key))
    assert ready.status is LogExportStatus.READY
    assert ready.storage_key == f"agent-log-exports/{harness.tenant_id}/{agent_id}/{task_id}/1.csv"
    rows = {row["message_id"]: row for row in uploaded[ready.storage_key]}
    assert rows.keys() == {message_id, account_message_id}
    row = rows[message_id]
    assert (row["agent_id"], row["message_id"], row["end_user_id"], row["app_response"]) == (
        agent_id,
        message_id,
        "customer-001",
        "Review the report.",
    )
    assert row["account_id"] == ""
    assert rows[account_message_id]["account_id"] == harness.account_id
    assert rows[account_message_id]["end_user_id"] == ""
    save_from_path.assert_called_once()
    status = harness.client.get(f"{base}/{task_id}", headers=harness.headers)
    assert (status.status_code, status.json) == (
        HTTPStatus.OK,
        {
            "task_id": task_id,
            "status": "ready",
            "estimated_rows": 5,
            "progress": {"stage": "uploading", "rows_written": 2},
        },
    )
    assert status.headers["Cache-Control"] == "no-store"
    latest = harness.client.get(f"{base}/latest", headers=harness.headers)
    assert latest.status_code == HTTPStatus.OK
    assert latest.get_json()["task"]["identity_labels"] == labels
    assert latest.get_json()["task"]["estimated_rows"] == 5
    assert latest.get_json()["task"]["progress"] == status.get_json()["progress"]


def test_agent_log_export_status_scopes_tasks_and_restores_the_callers_latest_filters(harness: Harness) -> None:
    agent_id, _ = harness.create_agent()
    other_agent_id, _ = harness.create_agent(name="Other agent")
    foreign_agent_id, _ = harness.create_agent(tenant_id=str(uuid4()))
    other_requester = str(uuid4())
    end_user_id = str(uuid4())
    task = AgentLogExportTask.pending(
        tenant_id=harness.tenant_id,
        app_id=agent_id,
        requested_by=harness.account_id,
        filters=AgentLogExportFilters(
            sources=("webapp",), end_user_ids=(end_user_id,), start=datetime(2026, 7, 23, 7, tzinfo=UTC), end=None
        ),
    ).model_copy(update={"status": LogExportStatus.PROCESSING})
    other_task = task.model_copy(update={"task_id": str(uuid4()), "requested_by": other_requester})
    task_prefix = f"agent_log_export:{{{harness.tenant_id}}}:{agent_id}:"
    latest_prefix = f"agent_log_export_latest:{{{harness.tenant_id}}}:{agent_id}:"
    cache = harness.redis.cache
    cache[task_prefix + other_task.task_id] = other_task.model_dump_json()
    cache[latest_prefix + other_requester] = other_task.task_id
    path = f"/console/api/agent/{agent_id}/log-exports"

    latest = harness.client.get(f"{path}/latest", headers=harness.headers)
    assert (latest.status_code, latest.json) == (HTTPStatus.OK, {"task": None})
    cache[task_prefix + task.task_id] = task.model_dump_json(
        exclude={"filters": {"account_ids"}, "identity_labels": True}
    )
    cache[latest_prefix + harness.account_id] = task.task_id
    latest = harness.client.get(f"{path}/latest", headers=harness.headers)
    assert latest.status_code == HTTPStatus.OK
    assert latest.headers["Cache-Control"] == "no-store"
    assert latest.json == {
        "task": {
            "task_id": task.task_id,
            "status": "processing",
            "estimated_rows": None,
            "progress": None,
            "identity_labels": [],
            "expires_at": None,
            "filters": {
                "sources": ["webapp"],
                "end_user_ids": [end_user_id],
                "account_ids": [],
                "start": "2026-07-23T07:00:00Z",
                "end": None,
            },
        }
    }

    wrong_agent = harness.client.get(
        f"/console/api/agent/{other_agent_id}/log-exports/{task.task_id}", headers=harness.headers
    )
    assert wrong_agent.status_code == HTTPStatus.NOT_FOUND
    assert wrong_agent.get_json()["code"] == "agent_log_export_task_not_found"
    foreign = harness.client.get(f"/console/api/agent/{foreign_agent_id}/log-exports/latest", headers=harness.headers)
    assert foreign.status_code == HTTPStatus.NOT_FOUND
    other_cancel = harness.client.post(f"{path}/{other_task.task_id}/cancel", headers=harness.headers)
    assert (other_cancel.status_code, other_cancel.get_json()["code"]) == (
        HTTPStatus.NOT_FOUND,
        "agent_log_export_task_not_found",
    )
    processing_cancel = harness.client.post(f"{path}/{task.task_id}/cancel", headers=harness.headers)
    assert (processing_cancel.status_code, processing_cancel.get_json()["code"]) == (
        HTTPStatus.CONFLICT,
        "log_export_task_not_cancelable",
    )

    cache[task_prefix + task.task_id] = task.model_copy(
        update={"expires_at": task.created_at - timedelta(seconds=1)}
    ).model_dump_json()
    expired = harness.client.get(f"{path}/{task.task_id}", headers=harness.headers)
    assert expired.status_code == HTTPStatus.NOT_FOUND
    assert expired.get_json()["code"] == "agent_log_export_task_not_found"
    assert harness.client.get(f"{path}/latest", headers=harness.headers).json == {"task": None}


@pytest.mark.parametrize("edition", [DeploymentEdition.CLOUD, DeploymentEdition.COMMUNITY])
def test_agent_log_export_download_url_from_a_browser_session(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    edition: DeploymentEdition,
    log_export_storage: LogExportStorageIo,
) -> None:
    agent_id, _ = harness.create_agent()
    task = AgentLogExportTask.pending(
        tenant_id=harness.tenant_id,
        app_id=agent_id,
        requested_by=harness.account_id,
        filters=AgentLogExportFilters(sources=(), end_user_ids=(), start=None, end=None),
    )
    task_key = f"agent_log_export:{{{harness.tenant_id}}}:{agent_id}:{task.task_id}"
    cache = harness.redis.cache
    cache[task_key] = task.model_dump_json()
    monkeypatch.setattr(log_export_controller, "is_cloud_edition_billing_paid_plan", lambda _tenant_id: True)
    storage = log_export_storage
    archive_storage = LogExportArchiveStorageIo()
    monkeypatch.setattr(log_export_storage_module, "get_export_storage", lambda: archive_storage)
    payload = b"\xef\xbb\xbfagent_id,message_id\r\nagent,message\r\n"
    storage.load.return_value = (chunk for chunk in (payload[:16], payload[16:]))
    path = f"/console/api/agent/{agent_id}/log-exports/{task.task_id}/download-url"
    browser = harness.client.application.test_client()

    with config_overrides_context(DEPLOYMENT_EDITION=edition, STORAGE_TYPE=StorageType.S3, FILES_URL=""):
        assert browser.post(path).status_code == HTTPStatus.UNAUTHORIZED
        browser.set_cookie(
            _real_cookie_name(COOKIE_NAME_ACCESS_TOKEN), harness.headers["Authorization"].removeprefix("Bearer ")
        )
        # Standard CSRF protection applies to the download-url POST endpoint.
        assert browser.post(path).status_code == HTTPStatus.UNAUTHORIZED
        pending = harness.client.post(path, headers=harness.headers)
        assert (pending.status_code, pending.get_json()["code"]) == (
            HTTPStatus.CONFLICT,
            "agent_log_export_task_not_ready",
        )
        assert archive_storage.signing_requests == []
        storage.generate_presigned_url.assert_not_called()
        storage.load.assert_not_called()

        storage_key = f"agent-log-exports/{harness.tenant_id}/{agent_id}/{task.task_id}.csv"
        cache[task_key] = task.model_copy(
            update={
                "status": LogExportStatus.READY,
                "storage_key": storage_key,
                "expires_at": utc_now() + timedelta(minutes=2),
            }
        ).model_dump_json()
        filename = f"agent-logs-{task.task_id}.csv"
        response = harness.client.post(path, headers=harness.headers)
        assert response.status_code == HTTPStatus.OK
        assert response.headers["Cache-Control"] == "no-store"
        body = response.get_json()
        assert body is not None
        if edition == DeploymentEdition.CLOUD:
            assert (
                body["download_url"] == f"https://storage.example.test/archive-exports/{storage_key}?signature=signed"
            )
            assert len(archive_storage.signing_requests) == 1
            signed_key, expires_in, signed_filename, content_type = archive_storage.signing_requests[0]
            assert 0 < expires_in <= 120
            assert (signed_key, signed_filename, content_type) == (
                storage_key,
                filename,
                "text/csv; charset=utf-8",
            )
            storage.generate_presigned_url.assert_not_called()
            storage.load.assert_not_called()
        else:
            download_url = body["download_url"]
            assert download_url.startswith(f"/files/log-exports/agent/{task.task_id}?")
            assert storage_key not in download_url
            storage.exists_for_read.assert_called_once_with(storage_key)
            anonymous = harness.client.application.test_client()
            with anonymous.get(download_url) as file_response:
                assert file_response.status_code == HTTPStatus.OK
                assert file_response.mimetype == "text/csv"
                assert file_response.headers["Content-Disposition"] == f"attachment; filename={filename}"
                assert file_response.headers["Cache-Control"] == "no-store"
                assert file_response.headers["X-Content-Type-Options"] == "nosniff"
                assert file_response.headers["Referrer-Policy"] == "no-referrer"
                assert file_response.data == payload
            storage.load.assert_called_once_with(storage_key, stream=True)
            assert archive_storage.signing_requests == []
            storage.generate_presigned_url.assert_not_called()

        if edition == DeploymentEdition.COMMUNITY:
            storage.exists_for_read.return_value = False
            missing = harness.client.post(path, headers=harness.headers)
            assert (missing.status_code, missing.get_json()["code"]) == (
                HTTPStatus.NOT_FOUND,
                "agent_log_export_file_not_found",
            )
        else:
            archive_storage.missing_keys.add(storage_key)
            missing = harness.client.post(path, headers=harness.headers)
            assert (missing.status_code, missing.get_json()["code"]) == (
                HTTPStatus.NOT_FOUND,
                "agent_log_export_file_not_found",
            )
            assert len(archive_storage.signing_requests) == 1


@pytest.mark.parametrize(
    ("role", "archived", "paid", "status", "error_code"),
    [
        (TenantAccountRole.ADMIN, False, True, HTTPStatus.OK, None),
        (None, False, True, HTTPStatus.FORBIDDEN, "forbidden"),
        (TenantAccountRole.EDITOR, False, True, HTTPStatus.FORBIDDEN, "forbidden"),
        (TenantAccountRole.ADMIN, True, True, HTTPStatus.FORBIDDEN, "forbidden"),
        (TenantAccountRole.ADMIN, False, False, HTTPStatus.FORBIDDEN, "paid_plan_required"),
    ],
    ids=["other-workspace-admin", "nonmember", "editor", "archived-workspace", "unpaid-workspace"],
)
def test_agent_log_export_download_url_checks_the_requested_workspace_without_switching(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    log_export_storage: LogExportStorageIo,
    role: TenantAccountRole | None,
    archived: bool,
    paid: bool,
    status: HTTPStatus,
    error_code: str | None,
) -> None:
    target = Tenant(name="Export workspace", status=TenantStatus.ARCHIVE if archived else TenantStatus.NORMAL)
    with harness.sessions.begin() as session:
        session.add(target)
        if role is not None:
            session.add(TenantAccountJoin(tenant_id=target.id, account_id=harness.account_id, role=role))
        if status is HTTPStatus.OK:
            current = session.scalar(
                select(TenantAccountJoin).where(
                    TenantAccountJoin.account_id == harness.account_id, TenantAccountJoin.tenant_id == harness.tenant_id
                )
            )
            assert current is not None
            current.role = TenantAccountRole.EDITOR

    agent_id, _ = harness.create_agent(tenant_id=target.id)
    task = AgentLogExportTask.pending(
        tenant_id=target.id,
        app_id=agent_id,
        requested_by=harness.account_id,
        filters=AgentLogExportFilters(sources=(), end_user_ids=(), start=None, end=None),
    )
    storage_key = f"agent-log-exports/{target.id}/{agent_id}/{task.task_id}.csv"
    harness.redis.cache[f"agent_log_export:{{{target.id}}}:{agent_id}:{task.task_id}"] = task.model_copy(
        update={
            "status": LogExportStatus.READY,
            "storage_key": storage_key,
            "expires_at": utc_now() + timedelta(minutes=2),
        }
    ).model_dump_json()
    monkeypatch.setattr(
        log_export_controller, "is_cloud_edition_billing_paid_plan", lambda tenant_id: tenant_id == target.id and paid
    )
    archive_storage = LogExportArchiveStorageIo()
    monkeypatch.setattr(log_export_storage_module, "get_export_storage", lambda: archive_storage)
    url = f"https://storage.example.test/archive-exports/{storage_key}?signature=signed"
    path = f"/console/api/agent/{agent_id}/log-exports/{task.task_id}/download-url"
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, STORAGE_TYPE=StorageType.S3):
        response = harness.client.post(f"{path}?workspace_id={target.id}", headers=harness.headers)
        assert response.status_code == status
        if error_code is None:
            assert response.get_json()["download_url"] == url
            assert harness.client.post(path, headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
        else:
            assert response.get_json()["code"] == error_code
            assert archive_storage.signing_requests == []
        log_export_storage.generate_presigned_url.assert_not_called()
        invalid = harness.client.post(f"{path}?workspace_id=invalid", headers=harness.headers)
        assert (invalid.status_code, invalid.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")

    with harness.sessions() as session:
        assert (
            session.scalar(
                select(TenantAccountJoin.tenant_id).where(
                    TenantAccountJoin.account_id == harness.account_id, TenantAccountJoin.current.is_(True)
                )
            )
            == harness.tenant_id
        )


def test_agent_log_export_download_url_checks_rbac_in_the_requested_workspace(
    harness: Harness, rbac_domain: RBACDomain
) -> None:
    target = Tenant(name="Export workspace")
    with harness.sessions.begin() as session:
        session.add_all(
            [
                target,
                TenantAccountJoin(tenant_id=target.id, account_id=harness.account_id, role=TenantAccountRole.ADMIN),
            ]
        )
    agent_id, _ = harness.create_agent(tenant_id=target.id)
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.created_by = str(uuid4())
    rbac_domain.transport.response = {"allowed": False}
    with config_overrides_context(RBAC_ENABLED=True):
        response = harness.client.post(
            f"/console/api/agent/{agent_id}/log-exports/{uuid4()}/download-url?workspace_id={target.id}",
            headers=harness.headers,
        )

    assert response.status_code == HTTPStatus.FORBIDDEN
    check = rbac_domain.transport.only_request
    assert check.tenant_id == target.id
    assert check.account_id == harness.account_id
    assert check.json is not None
    assert check.json["scene"] == "agent_log_manage"


def test_unpublished_stored_enabled_state_is_hidden_and_can_be_disabled(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        app = session.get(App, app_id)
        assert app is not None
        app.enable_api = True
        app.api_rpm = 0
        app.api_rph = 0
    result = harness.get(agent_id).get_json()
    assert result["access_ready"] is False
    assert result["enabled"] is False
    assert result["api_rpm"] == result["api_rph"] == 0
    assert harness.set(agent_id, False).get_json()["enabled"] is False
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert not app.enable_api


def test_failed_write_rolls_back_and_does_not_emit_update(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    updates: list[object] = []

    def on_update(sender: object) -> None:
        updates.append(sender)

    def reject_write(_mapper: object, _connection: object, _target: object) -> None:
        raise RuntimeError("write failed")

    app_was_updated.connect(on_update, weak=False)
    event.listen(App, "before_update", reject_write)
    try:
        assert harness.set(agent_id, True).status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    finally:
        event.remove(App, "before_update", reject_write)
        app_was_updated.disconnect(on_update)
    assert updates == []
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert not app.enable_api


def test_member_can_read_but_cannot_change_api_access(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    with harness.sessions.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.NORMAL
    assert harness.get(agent_id).status_code == HTTPStatus.OK
    assert harness.set(agent_id, True).status_code == HTTPStatus.FORBIDDEN
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert not app.enable_api


def test_rbac_agent_owner_can_change_access_as_a_member(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    with harness.sessions.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.NORMAL
    with config_overrides_context(RBAC_ENABLED=True):
        assert harness.get(agent_id).status_code == HTTPStatus.OK
        assert harness.set(agent_id, True).status_code == HTTPStatus.OK
    with harness.sessions() as session:
        app = session.get(App, app_id)
        assert app is not None
        assert app.enable_api


def test_agent_composer_reads_snapshot_and_commits_only_the_shared_draft(harness: Harness) -> None:
    """Read state and candidates without creating a draft, then save only the shared draft."""
    agent_id, _ = harness.create_agent()
    snapshot_id = str(uuid4())
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.active_config_snapshot_id = snapshot_id
        session.add(
            AgentConfigSnapshot(
                id=snapshot_id,
                tenant_id=harness.tenant_id,
                agent_id=agent_id,
                version=1,
                config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "published"}}),
            )
        )

    path = f"/console/api/agent/{agent_id}/composer"
    initial = harness.client.get(path, headers=harness.headers)
    assert initial.status_code == HTTPStatus.OK
    assert initial.get_json()["draft"] is None
    assert initial.get_json()["agent_soul"]["prompt"]["system_prompt"] == "published"
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id)) is None

    candidates = harness.client.get(f"{path}/candidates", headers=harness.headers)
    assert candidates.status_code == HTTPStatus.OK
    assert candidates.get_json()["variant"] == "agent_app"
    assert candidates.get_json()["allowed_soul_candidates"]["knowledge_sets"] == []
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id)) is None

    payload = {
        "variant": "agent_app",
        "save_strategy": "save_to_current_version",
        "agent_soul": {"prompt": {"system_prompt": "draft"}},
    }
    saved = harness.client.put(path, headers=harness.headers, json=payload)
    assert saved.status_code == HTTPStatus.OK
    assert saved.get_json()["agent_soul"]["prompt"]["system_prompt"] == "draft"
    assert saved.get_json()["draft"]["account_id"] is None
    assert saved.get_json()["validation"]["warnings"] == []
    with harness.sessions() as session:
        assert (
            session.get_one(AgentConfigDraft, saved.get_json()["draft"]["id"]).config_snapshot_dict["prompt"][
                "system_prompt"
            ]
            == "draft"
        )
        assert (
            session.get_one(AgentConfigSnapshot, snapshot_id).config_snapshot_dict["prompt"]["system_prompt"]
            == "published"
        )

    validated = harness.client.post(f"{path}/validate", headers=harness.headers, json=payload)
    assert validated.status_code == HTTPStatus.OK
    assert validated.get_json() == {
        "result": "success",
        "errors": [],
        "warnings": [],
        "knowledge_retrieval_placeholder": [],
    }


@pytest.mark.parametrize(
    ("provider_type", "provider_id"),
    [("api", "bd2d8b55-5f78-4c31-a8bc-84b2947a1231"), ("workflow", "absent"), ("workflow", "not-a-uuid")],
)
# spec: agent-v2-composer/repair-a-draft-with-a-missing-operation
def test_invalid_tool_can_be_saved_but_validation_and_publication_reject_it(
    harness: Harness, provider_type: str, provider_id: str
) -> None:
    agent_id, _ = harness.create_agent()
    snapshot_id = str(uuid4())
    with harness.sessions.begin() as session:
        session.add(
            AgentConfigSnapshot(
                id=snapshot_id,
                tenant_id=harness.tenant_id,
                agent_id=agent_id,
                version=1,
                config_snapshot=AgentSoulConfig(),
            )
        )
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot_id
    path = f"/console/api/agent/{agent_id}"
    payload = {
        "variant": "agent_app",
        "save_strategy": "save_to_current_version",
        "agent_soul": {
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "gpt-4o",
            },
            "tools": {
                "dify_tools": [
                    {
                        "provider_type": provider_type,
                        "provider_id": provider_id,
                        "tool_name": "op1",
                        "credential_type": "unauthorized",
                        "runtime_parameters": {} if provider_type == "workflow" else {"setting": "private-value"},
                    }
                ]
            },
        },
    }
    saved = harness.client.put(f"{path}/composer", headers=harness.headers, json=payload)
    assert saved.status_code == HTTPStatus.OK
    checked = harness.client.post(f"{path}/composer/validate", headers=harness.headers, json=payload)
    assert checked.status_code == HTTPStatus.OK
    assert checked.get_json()["result"] == "invalid"
    issue = checked.get_json()["tool_issues"][0]
    assert issue["code"] == "agent_tool_declaration_not_found"
    assert issue["tool_name"] == "op1"
    assert issue["provider_id"] == provider_id
    assert issue["retryable"] is False
    assert "private-value" not in checked.get_data(as_text=True)
    published = harness.client.post(f"{path}/publish", headers=harness.headers, json={})
    assert published.status_code == HTTPStatus.BAD_REQUEST
    assert published.get_json()["code"] == "invalid_composer_config_error"
    assert "agent_tool_declaration_not_found" in published.get_data(as_text=True)
    with harness.sessions() as session:
        assert session.get_one(Agent, agent_id).active_config_snapshot_id == snapshot_id
        draft = session.get_one(AgentConfigDraft, saved.get_json()["draft"]["id"])
        assert draft.config_snapshot_dict["tools"]["dify_tools"][0]["provider_id"] == provider_id


def test_agent_tool_draft_rejects_foreign_app_and_plaintext_secrets(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    _, foreign_app_id = harness.create_agent(tenant_id=str(uuid4()))
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.flush()
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id

    def save(settings: dict[str, object]) -> int:
        return harness.client.put(
            f"/console/api/agent/{agent_id}/composer",
            headers=harness.headers,
            json={
                "variant": "agent_app",
                "save_strategy": "save_to_current_version",
                "agent_soul": {
                    "tools": {
                        "dify_tools": [
                            {
                                "provider_type": "api",
                                "provider_id": "provider",
                                "tool_name": "call",
                                "credential_type": "unauthorized",
                                "runtime_parameters": settings,
                            }
                        ]
                    }
                },
            },
        ).status_code

    for invalid_id in (foreign_app_id, "not-a-uuid", "", "   "):
        assert save({"app": {"app_id": invalid_id}}) == HTTPStatus.BAD_REQUEST
    assert save({"api_key": "plaintext"}) == HTTPStatus.BAD_REQUEST
    assert save({"app": {"type": "app-selector", "app_id": app_id}}) == HTTPStatus.OK


def test_agent_composer_rejects_a_foreign_agent(harness: Harness) -> None:
    """Check the existing not-found response for a real foreign-workspace Agent."""
    agent_id, _ = harness.create_agent(tenant_id=str(uuid4()))
    response = harness.client.get(f"/console/api/agent/{agent_id}/composer", headers=harness.headers)
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == "agent_not_found_error"


@pytest.mark.parametrize("foreign_agent", [False, True], ids=["unknown", "foreign"])
def test_agent_composer_candidates_have_no_soul_data_for_an_unavailable_agent(
    harness: Harness, foreign_agent: bool
) -> None:
    """Keep the candidate response usable without exposing an unavailable Agent's configuration."""
    agent_id = str(uuid4())
    if foreign_agent:
        tenant_id = str(uuid4())
        agent_id, _ = harness.create_agent(tenant_id=tenant_id)
        with harness.sessions.begin() as session:
            snapshot = AgentConfigSnapshot(
                tenant_id=tenant_id,
                agent_id=agent_id,
                version=1,
                config_snapshot=AgentSoulConfig.model_validate(
                    {"tools": {"cli_tools": [{"id": "foreign-tool", "name": "private"}]}}
                ),
            )
            session.add(snapshot)
            session.flush()
            session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id

    response = harness.client.get(f"/console/api/agent/{agent_id}/composer/candidates", headers=harness.headers)

    assert response.status_code == HTTPStatus.OK
    candidates = response.get_json()["allowed_soul_candidates"]
    assert candidates["cli_tools"] == []
    assert candidates["knowledge_sets"] == []
    assert candidates["human_contacts"] == []


def test_agent_composer_can_save_incomplete_knowledge_configuration(harness: Harness) -> None:
    """Draft saves accept incomplete retrieval settings that fail Composer validation."""
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.flush()
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id

    path = f"/console/api/agent/{agent_id}/composer"
    knowledge_set = {
        "id": "support",
        "name": "Support KB",
        "datasets": [{"id": "not-a-uuid"}],
        "query": {"mode": "generated_query"},
        "retrieval": {"mode": "single"},
        "metadata_filtering": {"mode": "automatic"},
    }
    payload = {
        "variant": "agent_app",
        "save_strategy": "save_to_current_version",
        "agent_soul": {"knowledge": {"sets": [knowledge_set]}},
    }

    saved = harness.client.put(path, headers=harness.headers, json=payload)
    assert saved.status_code == HTTPStatus.OK
    with harness.sessions() as session:
        draft = session.get_one(AgentConfigDraft, saved.get_json()["draft"]["id"])
        [saved_set] = draft.config_snapshot.knowledge.sets
        assert saved_set.id == "support"
        assert saved_set.retrieval.mode == "single"
        assert saved_set.retrieval.model is None
        assert saved_set.metadata_filtering.mode == "automatic"
        assert saved_set.metadata_filtering.metadata_model_config is None

    validated = harness.client.post(f"{path}/validate", headers=harness.headers, json=payload)
    assert validated.status_code == HTTPStatus.BAD_REQUEST
    assert validated.get_json()["code"] == "invalid_composer_config_error"


@pytest.mark.parametrize("operation", ["publish", "copy"])
@pytest.mark.parametrize(
    ("source_exists", "error_code"),
    [
        pytest.param(False, "agent_not_found_error", id="missing-agent"),
        pytest.param(True, "agent_version_not_found_error", id="missing-snapshot"),
    ],
)
def test_publish_and_copy_distinguish_missing_agent_and_snapshot(
    harness: Harness, operation: str, source_exists: bool, error_code: str
) -> None:
    """Return the error code for the missing resource through the admitted Console route."""
    agent_id = harness.create_agent()[0] if source_exists else str(uuid4())

    response = harness.client.post(f"/console/api/agent/{agent_id}/{operation}", headers=harness.headers, json={})

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == error_code


def test_copy_with_duplicate_agent_name_rolls_back_target_app(harness: Harness) -> None:
    """Copying under an occupied roster name returns a conflict and rolls back the new App."""
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            version=1,
            config_snapshot=AgentSoulConfig(),
        )
        session.add(snapshot)
        agent.active_config_snapshot_id = snapshot.id
        occupied_name = agent.name

    response = harness.client.post(
        f"/console/api/agent/{agent_id}/copy", headers=harness.headers, json={"name": occupied_name}
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.get_json()["code"] == "agent_name_conflict_error"
    with harness.sessions() as session:
        assert session.scalars(select(App.id).where(App.tenant_id == harness.tenant_id)).all() == [app_id]
        assert session.scalars(select(Agent.id).where(Agent.tenant_id == harness.tenant_id)).all() == [agent_id]


def test_publish_and_copy_keep_the_source_and_target_publication_histories_separate(harness: Harness) -> None:
    """Exercise real publishing, republishing, and copying through the production resources."""
    agent_id, app_id = harness.create_agent()
    model = AgentSoulModelConfig(
        plugin_id="langgenius/openai", model_provider="langgenius/openai/openai", model="gpt-4o"
    )
    file_upload = {"image": {"enabled": True, "number_limits": 2, "transfer_methods": ["local_file"]}}
    tracing = json.dumps({"enabled": True, "tracing_provider": "langfuse"})
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        source_app = session.get_one(App, app_id)
        source_config = AppModelConfig(
            app_id=app_id,
            opening_statement="Welcome to the source Agent",
            file_upload=json.dumps(file_upload),
        )
        session.add(source_config)
        source_config_id = source_config.id
        source_app.app_model_config_id = source_config_id
        source_app.use_icon_as_answer_icon = True
        source_app.tracing = tracing
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig(model=model)
        )
        skill_id = str(uuid4())
        session.add(AgentSkillBinding(tenant_id=harness.tenant_id, agent_id=agent_id, skill_id=skill_id, priority=0))
        session.add(snapshot)
        agent.active_config_snapshot_id = snapshot.id

    path = f"/console/api/agent/{agent_id}"
    first = harness.client.post(f"{path}/publish", json={"version_note": "initial release"}, headers=harness.headers)
    assert first.status_code == HTTPStatus.OK, first.get_json()
    first_body = first.get_json()
    assert first_body["publication_kind"] == "first"
    assert first_body["draft"]["base_snapshot_id"] == first_body["active_config_snapshot_id"]
    with harness.sessions.begin() as session:
        source_app = session.get_one(App, app_id)
        assert source_app.enable_site
        assert source_app.enable_api
        source_app.enable_site = False

    second = harness.client.post(f"{path}/publish", json={"version_note": "follow-up"}, headers=harness.headers)
    assert second.status_code == HTTPStatus.OK, second.get_json()
    assert second.get_json()["publication_kind"] == "update"

    copied = harness.client.post(f"{path}/copy", json={}, headers=harness.headers)
    assert copied.status_code == HTTPStatus.CREATED, copied.get_json()
    result = copied.get_json()
    assert result["name"] == "Agent App copy"
    assert result["debug_conversation_id"]
    assert result["access_ready"] is False
    with harness.sessions() as session:
        assert session.get_one(App, app_id).enable_site is False
        target = session.get_one(Agent, result["id"])
        target_app = session.get_one(App, result["app_id"])
        assert target.app_id == target_app.id
        assert not target_app.enable_api
        assert not target_app.enable_site
        assert target_app.use_icon_as_answer_icon is True
        assert target_app.tracing == tracing
        assert target_app.app_model_config_id is not None
        assert target_app.app_model_config_id != source_config_id
        target_config = session.get_one(AppModelConfig, target_app.app_model_config_id)
        assert target_config.app_id == target_app.id
        assert target_config.opening_statement == "Welcome to the source Agent"
        assert target_config.file_upload_dict == file_upload
        assert not target.active_config_is_published
        assert target.active_config_snapshot_id is not None
        target_snapshot = session.get_one(AgentConfigSnapshot, target.active_config_snapshot_id)
        assert target_snapshot.version == 1
        assert target_snapshot.config_snapshot_dict["model"]["model"] == model.model
        assert target_snapshot.version_note == "follow-up"
        bindings = session.scalars(select(AgentSkillBinding).where(AgentSkillBinding.agent_id == target.id))
        assert [binding.skill_id for binding in bindings] == [skill_id]
        snapshot_bindings = session.scalars(
            select(AgentSkillBindingSnapshot).where(
                AgentSkillBindingSnapshot.config_snapshot_id == second.get_json()["active_config_snapshot_id"]
            )
        )
        assert [binding.skill_id for binding in snapshot_bindings] == [skill_id]


@dataclass(frozen=True)
class NodeComposerTarget:
    surface: str
    path: str
    app_id: str
    workflow_id: str


@pytest.fixture(params=["workflow", "snippet"])
def node_composer_target(harness: Harness, request: pytest.FixtureRequest) -> NodeComposerTarget:
    """Persist a tenant-owned Workflow or Snippet and its editable draft."""
    surface: str = request.param
    with harness.sessions.begin() as session:
        if surface == "workflow":
            app = App(
                tenant_id=harness.tenant_id,
                name="Workflow",
                mode=AppMode.WORKFLOW,
                created_by=harness.account_id,
                enable_site=False,
                enable_api=False,
            )
            session.add(app)
            session.flush()
            app_id, workflow_type = app.id, WorkflowType.WORKFLOW
        else:
            snippet = CustomizedSnippet(tenant_id=harness.tenant_id, name="Snippet", type=SnippetType.NODE)
            session.add(snippet)
            session.flush()
            app_id, workflow_type = snippet.id, WorkflowType.SNIPPET
        workflow = Workflow.new(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            type=workflow_type,
            version=Workflow.VERSION_DRAFT,
            graph='{"nodes": [], "edges": []}',
            features="{}",
            created_by=harness.account_id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        session.add(workflow)
        workflow_id = workflow.id
    prefix = "apps" if surface == "workflow" else "snippets"
    path = f"/console/api/{prefix}/{app_id}/workflows/draft/nodes/node-1/agent-composer"
    return NodeComposerTarget(surface, path, app_id, workflow_id)


@dataclass
class ComposerBackends:
    allowed_scenes: set[str] = field(default_factory=set)
    permission_checks: list[dict[str, str]] = field(default_factory=list)
    tool_tenants: list[str] = field(default_factory=list)
    tool_connections: list[int] = field(default_factory=list)


@pytest.fixture
def composer_backends(sqlite_engine: Engine) -> Iterator[ComposerBackends]:
    """Serve RBAC decisions and an empty plugin installation over loopback HTTP."""
    backends = ComposerBackends()
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    app = Flask(__name__)

    @app.post("/rbac/check-access")
    def check_access() -> dict[str, bool]:
        """Record the authorization request and allow only the configured scenes."""
        payload: dict[str, str] = request.get_json()
        backends.permission_checks.append(payload)
        return {"allowed": payload["scene"] in backends.allowed_scenes}

    @app.get("/plugin/<_tenant_id>/management/models")
    def list_models(_tenant_id: str) -> dict[str, object]:
        """Return an empty model catalog for built-in tool discovery."""
        return {"code": 0, "message": "success", "data": []}

    @app.get("/plugin/<tenant_id>/management/tools")
    def list_tools(tenant_id: str) -> dict[str, object]:
        """Return no installed tool providers and record the requested tenant."""
        backends.tool_tenants.append(tenant_id)
        backends.tool_connections.append(pool.checkedout())
        return {"code": 0, "message": "success", "data": []}

    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    previous_rbac_url = EnterpriseRequest.rbac_base_url
    previous_plugin_url = plugin_http.plugin_daemon_inner_api_baseurl
    EnterpriseRequest.rbac_base_url = base_url
    plugin_http.plugin_daemon_inner_api_baseurl = URL(base_url)
    try:
        yield backends
    finally:
        EnterpriseRequest.rbac_base_url = previous_rbac_url
        plugin_http.plugin_daemon_inner_api_baseurl = previous_plugin_url
        server.shutdown()
        thread.join()
        server.server_close()


def _add_composer_knowledge_space(session: Session, harness: Harness) -> str:
    """Stage an active, actor-owned space and the workspace's KnowledgeFS cutover records."""
    watermark: KnowledgeFSCutoverRevisionWatermark = {
        "membership_epoch": 1,
        "space_acl_epoch": 1,
        "external_access_epoch": 1,
        "content_policy_revision": 1,
    }
    now = naive_utc_now()
    space = KnowledgeFSControlSpace(
        tenant_id=harness.tenant_id,
        owner_account_id=harness.account_id,
        provisioning_key=str(uuid4()),
        knowledge_space_id=str(uuid4()),
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    session.add(space)
    session.flush()
    session.add_all(
        [
            KnowledgeFSWorkspaceCutoverLedger(
                tenant_id=harness.tenant_id,
                source_revision_watermark=watermark,
                applied_revision_watermark=watermark,
                phase=KnowledgeFSWorkspaceCutoverPhase.CUTOVER,
                freeze_at=now,
                cutover_at=now,
                product_routes_enabled=True,
                capability_v2_enabled=True,
                integrated_mode_enabled=True,
                legacy_acl_read_only=True,
            ),
            KnowledgeFSAuthorizationRevision(tenant_id=harness.tenant_id, control_space_id=space.id),
        ]
    )
    return space.id


def test_node_composer_resolves_only_the_current_workspace(
    harness: Harness, node_composer_target: NodeComposerTarget, composer_backends: ComposerBackends
) -> None:
    """Read, save and calculate impact through the routes using tenant-scoped draft data."""
    surface, path, app_id = node_composer_target.surface, node_composer_target.path, node_composer_target.app_id
    state = harness.client.get(path, headers=harness.headers)
    body = state.get_json()
    assert state.status_code == HTTPStatus.OK, body
    assert body["variant"] == "workflow"
    assert body["binding"] is None
    assert body["app_id"] == app_id
    assert body["soul_lock"] == {"locked": False, "can_unlock": False, "reason": "workflow_only_empty"}
    assert body["save_options"] == ["node_job_only", "save_to_roster"]
    impact = harness.client.post(
        f"{path}/impact",
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
        },
    )
    assert impact.status_code == HTTPStatus.OK
    assert impact.get_json() == {"current_snapshot_id": None, "workflow_node_count": 0, "bindings": []}
    saved = harness.client.put(
        path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "node_job": {"workflow_prompt": "Run this step"},
        },
    )
    assert saved.status_code == HTTPStatus.OK, saved.get_json()
    saved_state = saved.get_json()
    assert saved_state["node_job"]["workflow_prompt"] == "Run this step"
    with harness.sessions.begin() as session:
        binding = session.get_one(WorkflowAgentNodeBinding, saved_state["binding"]["id"])
        assert binding.tenant_id == harness.tenant_id
        assert binding.app_id == app_id
        assert binding.node_id == "node-1"
        snapshot_id = binding.current_snapshot_id
        assert snapshot_id is not None
        expected_impact = {
            "current_snapshot_id": snapshot_id,
            "workflow_node_count": 1,
            "bindings": [{"app_id": app_id, "workflow_id": binding.workflow_id, "node_id": "node-1"}],
        }
        session.add(
            WorkflowAgentNodeBinding(
                tenant_id=str(uuid4()),
                app_id=str(uuid4()),
                workflow_id=str(uuid4()),
                workflow_version=Workflow.VERSION_DRAFT,
                node_id="foreign-node",
                binding_type=binding.binding_type,
                current_snapshot_id=snapshot_id,
                node_job_config=binding.node_job_config,
            )
        )
    assert saved_state["impact_summary"] == expected_impact
    impact = harness.client.post(
        f"{path}/impact",
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "binding": {"binding_type": "inline_agent", "current_snapshot_id": snapshot_id},
        },
    )
    assert impact.status_code == HTTPStatus.OK, impact.get_json()
    assert impact.get_json() == expected_impact

    with harness.sessions.begin() as session:
        if surface == "workflow":
            session.get_one(App, app_id).tenant_id = str(uuid4())
        else:
            session.get_one(CustomizedSnippet, app_id).tenant_id = str(uuid4())
    unavailable = harness.client.get(path, headers=harness.headers)
    assert unavailable.status_code == HTTPStatus.NOT_FOUND
    expected_code = "app_not_found" if surface == "workflow" else "not_found"
    assert unavailable.get_json()["code"] == expected_code
    unavailable_impact = harness.client.post(
        f"{path}/impact",
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only"},
    )
    assert unavailable_impact.status_code == HTTPStatus.NOT_FOUND
    assert unavailable_impact.get_json()["code"] == expected_code
    unavailable_validation = harness.client.post(
        f"{path}/validate",
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only"},
    )
    assert unavailable_validation.status_code == HTTPStatus.NOT_FOUND
    assert unavailable_validation.get_json()["code"] == expected_code
    unavailable_candidates = harness.client.get(f"{path}/candidates", headers=harness.headers)
    assert unavailable_candidates.status_code == HTTPStatus.NOT_FOUND
    assert unavailable_candidates.get_json()["code"] == expected_code
    assert composer_backends.tool_tenants == []


def test_node_composer_rejects_a_changed_version_publication_app(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """A rebind after preflight rejects the stale version save without publishing any changes."""
    target = node_composer_target
    original_agent_id, _ = harness.create_agent(name="Original roster Agent")
    replacement_agent_id, _ = harness.create_agent(name="Replacement roster Agent")
    with harness.sessions.begin() as session:
        space_id = _add_composer_knowledge_space(session, harness)
        original_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=original_agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        replacement_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=replacement_agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        original_snapshot_id, replacement_snapshot_id = original_snapshot.id, replacement_snapshot.id
        session.get_one(Agent, original_agent_id).active_config_snapshot_id = original_snapshot_id
        session.get_one(Agent, replacement_agent_id).active_config_snapshot_id = replacement_snapshot_id
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=original_agent_id,
            current_snapshot_id=original_snapshot_id,
            node_job_config=WorkflowNodeJobConfig(workflow_prompt="Original job"),
        )
        session.add_all([original_snapshot, replacement_snapshot, binding])
        binding_id = binding.id
        original_graph = session.get_one(Workflow, target.workflow_id).graph

    prepared_session: Session | None = None

    def capture_preflight(session: Session, instance: object) -> None:
        """Identify the session that loads the current roster Agent for publication preflight."""
        nonlocal prepared_session
        if prepared_session is None and isinstance(instance, Agent) and instance.id == original_agent_id:
            prepared_session = session

    def rebind_after_preflight(session: Session, _transaction: object) -> None:
        """Commit a separate edit once the preflight session releases its read transaction."""
        if session is prepared_session:
            with harness.sessions.begin() as concurrent:
                latest_binding = concurrent.get_one(WorkflowAgentNodeBinding, binding_id)
                latest_binding.agent_id = replacement_agent_id
                latest_binding.current_snapshot_id = replacement_snapshot_id

    event.listen(harness.sessions, "loaded_as_persistent", capture_preflight)
    event.listen(harness.sessions, "after_transaction_end", rebind_after_preflight)
    try:
        with config_overrides_context(
            KNOWLEDGE_FS_BASE_URL="https://knowledge-fs.example.test", KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=False
        ):
            response = harness.client.put(
                target.path,
                headers=harness.headers,
                json={
                    "variant": "workflow",
                    "save_strategy": "save_as_new_version",
                    "soul_lock": {"locked": False},
                    "agent_soul": {
                        "knowledge": {"spaces": [{"id": "docs", "name": "Docs", "control_space_id": space_id}]}
                    },
                    "node_job": {"workflow_prompt": "Stale edit"},
                },
            )
    finally:
        event.remove(harness.sessions, "after_transaction_end", rebind_after_preflight)
        event.remove(harness.sessions, "loaded_as_persistent", capture_preflight)

    assert response.status_code == HTTPStatus.CONFLICT, response.get_json()
    assert response.get_json()["code"] == "agent_version_conflict_error"
    with harness.sessions() as session:
        persisted = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert persisted.agent_id == replacement_agent_id
        assert persisted.current_snapshot_id == replacement_snapshot_id
        assert persisted.node_job_config_dict["workflow_prompt"] == "Original job"
        assert session.get_one(Workflow, target.workflow_id).graph == original_graph
        assert session.get_one(Agent, original_agent_id).active_config_snapshot_id == original_snapshot_id
        assert session.get_one(Agent, replacement_agent_id).active_config_snapshot_id == replacement_snapshot_id
        assert set(session.scalars(select(AgentConfigSnapshot.id))) == {original_snapshot_id, replacement_snapshot_id}
        assert session.scalar(select(AgentConfigRevision.id)) is None
        assert session.scalar(select(AppKnowledgeFSSpaceJoin.id)) is None


@pytest.mark.parametrize(
    ("strategy", "operation"),
    [
        ("save_to_current_version", AgentConfigRevisionOperation.SAVE_CURRENT_VERSION),
        ("save_as_new_version", AgentConfigRevisionOperation.SAVE_NEW_VERSION),
    ],
)
def test_node_composer_saves_versions(
    harness: Harness,
    node_composer_target: NodeComposerTarget,
    strategy: str,
    operation: AgentConfigRevisionOperation,
) -> None:
    """Persist both version strategies in the Composer transaction while retaining the editor binding."""
    initial = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only"},
    )
    assert initial.status_code == HTTPStatus.OK, initial.get_json()
    initial_binding = initial.get_json()["binding"]
    updated = harness.client.put(
        node_composer_target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": strategy,
            "soul_lock": {"locked": False},
            "agent_soul": {"prompt": {"system_prompt": "Updated prompt"}},
        },
    )
    assert updated.status_code == HTTPStatus.OK, updated.get_json()
    updated_binding = updated.get_json()["binding"]
    assert updated_binding["id"] == initial_binding["id"]
    assert updated_binding["current_snapshot_id"] != initial_binding["current_snapshot_id"]
    with harness.sessions() as session:
        snapshot = session.get_one(AgentConfigSnapshot, updated_binding["current_snapshot_id"])
        assert snapshot.config_snapshot_dict["prompt"]["system_prompt"] == "Updated prompt"
        revision = session.scalar(
            select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == snapshot.id)
        )
        assert revision is not None
        assert revision.operation == operation
        assert revision.previous_snapshot_id == initial_binding["current_snapshot_id"]


def test_node_composer_saves_roster_version_with_knowledge_binding(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Publish the selected space to the existing Roster App alongside the new version."""
    agent_id, roster_app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        space_id = _add_composer_knowledge_space(session, harness)
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.flush()
        snapshot_id = snapshot.id
        agent = session.get_one(Agent, agent_id)
        agent.active_config_snapshot_id = snapshot_id
        agent.active_config_is_published = True
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=node_composer_target.app_id,
            workflow_id=node_composer_target.workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=agent_id,
            current_snapshot_id=snapshot_id,
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add(binding)
        binding_id = binding.id

    with config_overrides_context(
        KNOWLEDGE_FS_BASE_URL="https://knowledge-fs.example.test", KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=False
    ):
        response = harness.client.put(
            node_composer_target.path,
            headers=harness.headers,
            json={
                "variant": "workflow",
                "save_strategy": "save_as_new_version",
                "soul_lock": {"locked": False},
                "agent_soul": {"knowledge": {"spaces": [{"id": "docs", "name": "Docs", "control_space_id": space_id}]}},
                "node_job": {"workflow_prompt": "Use the published knowledge"},
            },
        )

    assert response.status_code == HTTPStatus.OK, response.get_json()
    result = response.get_json()
    version_id = result["binding"]["current_snapshot_id"]
    assert version_id != snapshot_id
    assert result["binding"]["id"] == binding_id
    assert result["binding"]["agent_id"] == agent_id
    with harness.sessions() as session:
        binding = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert binding.current_snapshot_id == version_id
        assert binding.node_job_config.workflow_prompt == "Use the published knowledge"
        assert session.get_one(Agent, agent_id).active_config_snapshot_id == version_id
        revision = session.scalars(
            select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == version_id)
        ).one()
        assert revision.previous_snapshot_id == snapshot_id
        assert revision.operation == AgentConfigRevisionOperation.SAVE_NEW_VERSION
        grant = session.scalars(select(AppKnowledgeFSSpaceJoin)).one()
        assert grant.tenant_id == harness.tenant_id
        assert grant.app_id == roster_app_id
        assert grant.control_space_id == space_id
        assert grant.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE
        assert grant.join_type == KnowledgeFSAppSpaceJoinType.AGENT


@pytest.mark.usefixtures("composer_backends")
def test_node_composer_creates_roster_binding_on_first_save(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Publish a new roster Agent and save its node job when there is no existing binding."""
    target = node_composer_target
    start_node = {"id": "start", "data": {"type": "start", "title": "Start"}}
    with harness.sessions.begin() as session:
        session.get_one(Workflow, target.workflow_id).graph = json.dumps(
            {"nodes": [start_node, {"id": "node-1", "data": {"type": "agent"}}], "edges": []}
        )

    response = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "save_as_new_agent",
            "soul_lock": {"locked": False},
            "new_agent_name": "Roster Agent from first save",
            "agent_soul": {"prompt": {"system_prompt": "Use the roster profile"}},
            "node_job": {"workflow_prompt": "Run the new Agent", "continue_agent_session": False},
        },
    )

    assert response.status_code == HTTPStatus.OK, response.get_json()
    body = response.get_json()
    with harness.sessions() as session:
        binding = session.scalars(select(WorkflowAgentNodeBinding)).one()
        assert binding.id == body["binding"]["id"]
        assert (binding.app_id, binding.workflow_id, binding.node_id) == (target.app_id, target.workflow_id, "node-1")
        assert binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        agent = session.scalars(select(Agent)).one()
        assert agent.id == binding.agent_id
        assert agent.scope == AgentScope.ROSTER
        assert agent.active_config_is_published
        assert agent.active_config_snapshot_id == binding.current_snapshot_id
        snapshot = session.get_one(AgentConfigSnapshot, binding.current_snapshot_id)
        assert snapshot.config_snapshot_dict["prompt"]["system_prompt"] == "Use the roster profile"
        job = binding.node_job_config
        assert job.workflow_prompt == "Run the new Agent"
        assert job.continue_agent_session is False
        nodes = session.get_one(Workflow, target.workflow_id).graph_dict["nodes"]
        assert nodes[0] == start_node
        assert nodes[1]["data"]["continue_agent_session"] is False
        assert nodes[1]["data"]["agent_session_generation"] == job.session_generation


@pytest.mark.parametrize(
    ("method", "path_suffix", "strategy"),
    [
        ("PUT", "", "save_as_new_version"),
        ("POST", "/save-to-roster", "save_to_roster"),
    ],
)
def test_node_composer_save_rejects_a_snapshot_owned_by_another_agent(
    harness: Harness, node_composer_target: NodeComposerTarget, method: str, path_suffix: str, strategy: str
) -> None:
    """Reject a mismatched snapshot without publishing a version or changing the current binding."""
    target = node_composer_target
    bound_agent_id, _ = harness.create_agent(name="Bound roster Agent")
    other_agent_id, _ = harness.create_agent(name="Other roster Agent")
    with harness.sessions.begin() as session:
        owned_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=bound_agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        other_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=other_agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        owned_snapshot_id, other_snapshot_id = owned_snapshot.id, other_snapshot.id
        session.get_one(Agent, bound_agent_id).active_config_snapshot_id = owned_snapshot_id
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=bound_agent_id,
            current_snapshot_id=other_snapshot_id,
            node_job_config=WorkflowNodeJobConfig(workflow_prompt="Stored job"),
        )
        session.add_all([owned_snapshot, other_snapshot, binding])
        binding_id = binding.id
        app_ids = set(session.scalars(select(App.id)))

    response = harness.client.open(
        f"{target.path}{path_suffix}",
        method=method,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": strategy,
            "soul_lock": {"locked": False},
            "agent_soul": {"prompt": {"system_prompt": "Do not apply"}},
            "node_job": {"workflow_prompt": "Do not replace the stored job"},
            "new_agent_name": "Do not create this Agent",
        },
    )

    assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
    assert response.get_json()["code"] == "agent_version_not_found_error"
    with harness.sessions() as session:
        current = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert current.agent_id == bound_agent_id
        assert current.current_snapshot_id == other_snapshot_id
        assert current.node_job_config.workflow_prompt == "Stored job"
        assert session.get_one(Agent, bound_agent_id).active_config_snapshot_id == owned_snapshot_id
        assert set(session.scalars(select(App.id))) == app_ids
        assert set(session.scalars(select(Agent.id))) == {bound_agent_id, other_agent_id}
        assert set(session.scalars(select(AgentConfigSnapshot.id))) == {owned_snapshot_id, other_snapshot_id}
        assert session.scalar(select(AgentConfigRevision.id)) is None


@pytest.mark.parametrize(
    ("strategy", "operation", "fail_notification"),
    [
        ("save_as_new_agent", AgentConfigRevisionOperation.SAVE_NEW_AGENT, False),
        ("save_to_roster", AgentConfigRevisionOperation.SAVE_TO_ROSTER, False),
        ("save_to_roster", AgentConfigRevisionOperation.SAVE_TO_ROSTER, True),
    ],
)
@pytest.mark.usefixtures("composer_backends")
def test_node_composer_creates_roster_agent_before_notifying_and_retiring(
    harness: Harness,
    node_composer_target: NodeComposerTarget,
    strategy: str,
    operation: AgentConfigRevisionOperation,
    fail_notification: bool,
) -> None:
    """A new roster App, its history and node binding are visible to the post-commit effects."""
    path = node_composer_target.path
    initial = harness.client.put(
        path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "agent_soul": {"prompt": {"system_prompt": "Original prompt"}},
        },
    )
    assert initial.status_code == HTTPStatus.OK, initial.get_json()
    initial_binding = initial.get_json()["binding"]
    with harness.sessions.begin() as session:
        space_id = _add_composer_knowledge_space(session, harness)
        knowledge = {"spaces": [{"id": "docs", "name": "Docs", "control_space_id": space_id}]}
        session.get_one(
            AgentConfigSnapshot, initial_binding["current_snapshot_id"]
        ).config_snapshot = AgentSoulConfig.model_validate(
            {"prompt": {"system_prompt": "Original prompt"}, "knowledge": knowledge}
        )
        skill = Skill(
            tenant_id=harness.tenant_id,
            name="composer-helper",
            display_name="Composer helper",
            created_by=harness.account_id,
        )
        session.add(skill)
        session.flush()
        skill_id = skill.id
        session.add(
            AgentSkillBindingSnapshot(
                tenant_id=harness.tenant_id,
                agent_id=initial_binding["agent_id"],
                config_snapshot_id=initial_binding["current_snapshot_id"],
                skill_id=skill_id,
                priority=0,
            )
        )

    created_events: list[AppEvent] = []
    published_tasks: list[str] = []

    def on_created(sender: object, *, created_records_initialized: bool) -> None:
        """Read through a separate transaction before any cleanup starts."""
        assert isinstance(sender, AppEvent)
        assert created_records_initialized
        with harness.sessions() as session:
            binding = session.get_one(WorkflowAgentNodeBinding, initial_binding["id"])
            agent = session.get_one(Agent, binding.agent_id)
            assert agent.app_id == sender.id
            assert session.scalar(select(Site.id).where(Site.app_id == sender.id)) is not None
            assert session.scalar(select(InstalledApp.id).where(InstalledApp.app_id == sender.id)) is not None
            grant = session.scalar(select(AppKnowledgeFSSpaceJoin).where(AppKnowledgeFSSpaceJoin.app_id == sender.id))
            assert grant is not None
            assert grant.control_space_id == space_id
            assert grant.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE
        created_events.append(sender)
        if fail_notification:
            raise RuntimeError("Could not notify App creation")

    def on_publish(sender: str | None = None, **_kwargs: object) -> None:
        """Observe retirement enqueue after creation notification and the retirement commit."""
        if sender is not None:
            assert len(created_events) == 1
            with harness.sessions() as session:
                assert session.get_one(Agent, initial_binding["agent_id"]).status == AgentStatus.ARCHIVED
            published_tasks.append(sender)

    restore_app = current_celery_app.set_current
    broker = Celery("agent-composer-roster-test", broker="memory://")
    broker.conf.update(task_always_eager=False, task_ignore_result=True, task_publish_retry=False)
    app_was_created.connect(on_created, weak=False)
    before_task_publish.connect(on_publish, weak=False)
    payload: dict[str, object] = {
        "variant": "workflow",
        "save_strategy": strategy,
        "soul_lock": {"locked": False},
        "new_agent_name": "Composer roster",
    }
    if strategy == "save_as_new_agent":
        payload["agent_soul"] = {"prompt": {"system_prompt": "Replacement prompt"}, "knowledge": knowledge}
    try:
        with config_overrides_context(
            KNOWLEDGE_FS_BASE_URL="https://knowledge-fs.example.test", KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=False
        ):
            response = (
                harness.client.post(f"{path}/save-to-roster", json=payload, headers=harness.headers)
                if strategy == "save_to_roster"
                else harness.client.put(path, json=payload, headers=harness.headers)
            )
    finally:
        app_was_created.disconnect(on_created)
        before_task_publish.disconnect(on_publish)  # type: ignore[attr-defined]  # Missing from celery-types.
        restore_app()
        broker.close()

    expected_status = HTTPStatus.INTERNAL_SERVER_ERROR if fail_notification else HTTPStatus.OK
    assert response.status_code == expected_status, response.get_json()
    [created] = created_events
    assert published_tasks
    with harness.sessions() as session:
        app = session.get_one(App, created.id)
        assert app.mode == AppMode.AGENT
        assert app.enable_site is False
        assert app.enable_api is False
        binding = session.get_one(WorkflowAgentNodeBinding, initial_binding["id"])
        assert binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert binding.agent_id is not None
        agent_id = binding.agent_id
        if not fail_notification:
            saved = response.get_json()
            assert saved["binding"]["binding_type"] == "roster_agent"
            assert saved["binding"]["id"] == binding.id
            assert saved["agent"]["app_id"] == created.id
        revisions = list(
            session.scalars(
                select(AgentConfigRevision)
                .where(AgentConfigRevision.agent_id == agent_id)
                .order_by(AgentConfigRevision.revision)
            )
        )
        assert [revision.operation for revision in revisions] == [
            AgentConfigRevisionOperation.CREATE_VERSION,
            operation,
        ]
        snapshot = session.get_one(AgentConfigSnapshot, binding.current_snapshot_id)
        expected_prompt = "Replacement prompt" if strategy == "save_as_new_agent" else "Original prompt"
        assert snapshot.config_snapshot_dict["prompt"]["system_prompt"] == expected_prompt
        assert (
            session.scalar(
                select(AgentSkillBindingSnapshot.skill_id).where(
                    AgentSkillBindingSnapshot.agent_id == agent_id,
                    AgentSkillBindingSnapshot.config_snapshot_id == snapshot.id,
                )
            )
            == skill_id
        )


@pytest.mark.usefixtures("composer_backends")
def test_node_composer_rejects_duplicate_roster_name_without_changing_node(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Keep the inline node and its source when the new roster name is already taken."""
    target = node_composer_target
    occupied_name = "Existing roster Agent"
    harness.create_agent(name=occupied_name)
    initial = harness.client.put(
        target.path,
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only"},
    )
    assert initial.status_code == HTTPStatus.OK, initial.get_json()
    initial_binding = initial.get_json()["binding"]
    with harness.sessions() as session:
        app_ids = set(session.scalars(select(App.id)))
        agent_ids = set(session.scalars(select(Agent.id)))
        graph = session.get_one(Workflow, target.workflow_id).graph

    response = harness.client.post(
        f"{target.path}/save-to-roster",
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "save_to_roster", "new_agent_name": occupied_name},
    )

    assert response.status_code == HTTPStatus.CONFLICT, response.get_json()
    assert response.get_json()["code"] == "agent_name_conflict_error"
    with harness.sessions() as session:
        assert set(session.scalars(select(App.id))) == app_ids
        assert set(session.scalars(select(Agent.id))) == agent_ids
        assert list(session.scalars(select(WorkflowAgentNodeBinding.id))) == [initial_binding["id"]]
        binding = session.get_one(WorkflowAgentNodeBinding, initial_binding["id"])
        assert binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert binding.agent_id == initial_binding["agent_id"]
        assert binding.current_snapshot_id == initial_binding["current_snapshot_id"]
        assert session.get_one(Agent, binding.agent_id).status == AgentStatus.ACTIVE
        assert session.get_one(Workflow, target.workflow_id).graph == graph


@pytest.mark.usefixtures("composer_backends")
def test_node_composer_rolls_back_roster_creation_on_binding_failure(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """A late Binding write failure leaves no roster App or post-commit effects."""
    path = node_composer_target.path
    initial = harness.client.put(
        path,
        headers=harness.headers,
        json={"variant": "workflow", "save_strategy": "node_job_only"},
    )
    assert initial.status_code == HTTPStatus.OK, initial.get_json()
    initial_binding = initial.get_json()["binding"]
    seen_apps: list[object] = []
    staged_apps: list[str] = []
    with harness.sessions.begin() as session:
        before_apps = set(session.scalars(select(App.id)))
        session.connection().exec_driver_sql(
            "CREATE TRIGGER reject_roster_binding BEFORE UPDATE OF agent_id ON workflow_agent_node_bindings "
            "BEGIN SELECT RAISE(ABORT, 'cannot assign roster Agent'); END"
        )

    def on_created(sender: object, **_kwargs: object) -> None:
        seen_apps.append(sender)

    def on_insert(_mapper: object, _connection: object, app: App) -> None:
        """Observe the flush before the later Binding write is rejected."""
        staged_apps.append(app.name)

    event.listen(App, "after_insert", on_insert)
    app_was_created.connect(on_created, weak=False)
    try:
        response = harness.client.post(
            f"{path}/save-to-roster",
            headers=harness.headers,
            json={"variant": "workflow", "save_strategy": "save_to_roster", "new_agent_name": "Not committed"},
        )
    finally:
        app_was_created.disconnect(on_created)
        event.remove(App, "after_insert", on_insert)

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert staged_apps == ["Not committed"]
    assert seen_apps == []
    with harness.sessions() as session:
        assert set(session.scalars(select(App.id))) == before_apps
        assert session.get_one(WorkflowAgentNodeBinding, initial_binding["id"]).agent_id == initial_binding["agent_id"]
        assert session.get_one(Agent, initial_binding["agent_id"]).status == AgentStatus.ACTIVE
        assert session.scalar(select(Agent.id).where(Agent.scope == AgentScope.ROSTER)) is None


def test_node_composer_rolls_back_when_build_conversation_cannot_be_saved(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """An error inserting the editor conversation rolls back the job, Soul, and graph writes."""
    target = node_composer_target
    graph = json.dumps({"nodes": [{"id": "node-1", "data": {}}], "edges": []})
    with harness.sessions.begin() as session:
        session.get_one(Workflow, target.workflow_id).graph = graph
        session.connection().exec_driver_sql(
            "CREATE TRIGGER reject_build_conversation BEFORE INSERT ON agent_debug_conversations "
            "BEGIN SELECT RAISE(ABORT, 'cannot save Build conversation'); END"
        )

    response = harness.client.put(
        target.path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "node_job": {"continue_agent_session": True},
        },
    )
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    with harness.sessions() as session:
        assert session.get_one(Workflow, target.workflow_id).graph == graph
        assert session.scalar(select(WorkflowAgentNodeBinding.id)) is None
        assert session.scalar(select(Agent.id)) is None
        assert session.scalar(select(AgentConfigSnapshot.id)) is None
        assert session.scalar(select(AgentConfigRevision.id)) is None
        assert session.scalar(select(AgentDebugConversation.id)) is None


def test_node_composer_checks_edit_and_roster_create_permissions(
    harness: Harness, node_composer_target: NodeComposerTarget, composer_backends: ComposerBackends
) -> None:
    """Reject denied writes on both surfaces before creating any Agent or node binding."""
    target = node_composer_target
    workspace_check = {"tenant_id": harness.tenant_id, "account_id": harness.account_id}
    if target.surface == "workflow":
        edit_scene = "app_edit"
        edit_check = {**workspace_check, "scene": edit_scene, "resource_type": "app", "resource_id": target.app_id}
    else:
        edit_scene = "snippets_create_and_modify"
        edit_check = {**workspace_check, "scene": edit_scene}
    create_check = {**workspace_check, "scene": "agent_create"}
    save_payload = {"variant": "workflow", "save_strategy": "node_job_only", "node_job": {"workflow_prompt": "Run"}}
    roster_payload = {"variant": "workflow", "save_strategy": "save_to_roster", "new_agent_name": "New roster Agent"}
    roster_path = f"{target.path}/save-to-roster"

    with config_overrides_context(RBAC_ENABLED=True):
        composer_backends.allowed_scenes = {"agent_create"}
        no_edit = harness.client.put(target.path, json=save_payload, headers=harness.headers)
        copy_no_edit = harness.client.post(
            f"{target.path}/copy-from-roster", json={"source_agent_id": str(uuid4())}, headers=harness.headers
        )
        roster_no_edit = harness.client.post(roster_path, json=roster_payload, headers=harness.headers)
        composer_backends.allowed_scenes = {edit_scene}
        roster_no_create = harness.client.post(roster_path, json=roster_payload, headers=harness.headers)

    for denied in (no_edit, copy_no_edit, roster_no_edit, roster_no_create):
        assert denied.status_code == HTTPStatus.FORBIDDEN, denied.get_json()
        assert denied.get_json()["code"] == "forbidden"
    assert composer_backends.permission_checks == [edit_check, edit_check, edit_check, edit_check, create_check]
    with harness.sessions() as session:
        assert session.scalar(select(WorkflowAgentNodeBinding.id)) is None
        assert session.scalar(select(AgentConfigSnapshot.id)) is None
        assert session.scalar(select(Agent.id)) is None


def test_node_composer_get_commits_and_reuses_inline_debug_conversation(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Persist the editor's Build conversation, then reuse it and report its committed message count."""
    target = node_composer_target
    with harness.sessions.begin() as session:
        backing_app = App(
            tenant_id=harness.tenant_id,
            name="Inline Agent runtime",
            mode=AppMode.AGENT,
            enable_api=False,
            enable_site=False,
        )
        agent = Agent(
            tenant_id=harness.tenant_id,
            name="Inline Agent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id=target.app_id,
            backing_app_id=backing_app.id,
            workflow_id=target.workflow_id,
            workflow_node_id="node-1",
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent.id, version=1, config_snapshot=AgentSoulConfig()
        )
        agent.active_config_snapshot_id = snapshot.id
        session.add_all(
            [
                backing_app,
                agent,
                snapshot,
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=target.app_id,
                    workflow_id=target.workflow_id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="node-1",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id=agent.id,
                    current_snapshot_id=snapshot.id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )
        agent_id, backing_app_id = agent.id, backing_app.id

    mapping_query = select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
    with harness.sessions() as session:
        assert session.scalar(mapping_query) is None
    first = harness.client.get(target.path, headers=harness.headers)
    assert first.status_code == HTTPStatus.OK, first.get_json()
    conversation_id = first.get_json()["debug_conversation_id"]
    assert conversation_id
    assert first.get_json()["debug_conversation_has_messages"] is False
    assert first.get_json()["debug_conversation_message_count"] == 0
    with harness.sessions.begin() as session:
        mapping = session.scalars(mapping_query).one()
        assert mapping.conversation_id == conversation_id
        assert mapping.tenant_id == harness.tenant_id
        assert mapping.account_id == harness.account_id
        assert mapping.draft_type == AgentConfigDraftType.DEBUG_BUILD
        conversation = session.get_one(Conversation, conversation_id)
        assert conversation.app_id == backing_app_id
        assert conversation.from_account_id == harness.account_id
        session.add_all(
            make_message(
                message_id=str(uuid4()),
                app_id=backing_app_id,
                conversation_id=conversation_id,
                inputs={},
                query="Check my draft",
                message={},
                answer="The draft is ready.",
                from_source=conversation.from_source,
                from_account_id=harness.account_id,
            )
            for _ in range(2)
        )

    second = harness.client.get(target.path, headers=harness.headers)
    assert second.status_code == HTTPStatus.OK, second.get_json()
    assert second.get_json()["debug_conversation_id"] == conversation_id
    assert second.get_json()["debug_conversation_has_messages"] is True
    assert second.get_json()["debug_conversation_message_count"] == 2
    with harness.sessions() as session:
        assert list(session.scalars(select(Conversation.id).where(Conversation.app_id == backing_app_id))) == [
            conversation_id
        ]


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(None, id="owned-historical-snapshot"),
        pytest.param("other-agent", id="other-agents-snapshot"),
        pytest.param("published-binding", id="no-draft-binding"),
        pytest.param("archived-inline", id="archived-inline-agent"),
        pytest.param("wrong-inline-node", id="wrong-inline-node"),
        pytest.param("wrong-roster-scope", id="wrong-roster-scope"),
    ],
)
def test_node_composer_get_requires_owned_snapshot_and_draft_binding(
    harness: Harness, node_composer_target: NodeComposerTarget, failure: str | None
) -> None:
    """Preview an owned historical snapshot through the draft binding, without initializing a rejected request."""
    target = node_composer_target
    with harness.sessions.begin() as session:
        inline_agent = Agent(
            tenant_id=harness.tenant_id,
            name="Inline Agent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_node_id="other-node" if failure == "wrong-inline-node" else "node-1",
            status=AgentStatus.ARCHIVED if failure == "archived-inline" else AgentStatus.ACTIVE,
        )
        snapshot_owner = inline_agent
        if failure == "other-agent":
            snapshot_owner = Agent(
                tenant_id=harness.tenant_id, name="Other Agent", scope=AgentScope.ROSTER, source=AgentSource.ROSTER
            )
            session.add(snapshot_owner)
        historical_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=snapshot_owner.id,
            version=1,
            config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "Historical prompt"}}),
        )
        current_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=inline_agent.id, version=2, config_snapshot=AgentSoulConfig()
        )
        inline_agent.active_config_snapshot_id = current_snapshot.id
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_version="2026-01-01 00:00:00" if failure == "published-binding" else Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=(
                WorkflowAgentBindingType.ROSTER_AGENT
                if failure == "wrong-roster-scope"
                else WorkflowAgentBindingType.INLINE_AGENT
            ),
            agent_id=inline_agent.id,
            current_snapshot_id=current_snapshot.id,
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add_all([inline_agent, historical_snapshot, current_snapshot, binding])
        agent_id, historical_id, current_id, binding_id = (
            inline_agent.id,
            historical_snapshot.id,
            current_snapshot.id,
            binding.id,
        )

    response = harness.client.get(target.path, headers=harness.headers, query_string={"snapshot_id": historical_id})
    body = response.get_json()
    with harness.sessions() as session:
        stored_agent = session.get_one(Agent, agent_id)
        assert stored_agent.active_config_snapshot_id == current_id
        assert session.get_one(WorkflowAgentNodeBinding, binding_id).current_snapshot_id == current_id
        if failure is None:
            assert response.status_code == HTTPStatus.OK, body
            assert body["active_config_snapshot"]["id"] == historical_id
            assert body["binding"]["current_snapshot_id"] == historical_id
            assert body["agent_soul"]["prompt"]["system_prompt"] == "Historical prompt"
            assert stored_agent.backing_app_id
            assert body["backing_app_id"] == body["agent"]["backing_app_id"] == stored_agent.backing_app_id
            assert body["hidden_app_backed"] is True
            assert body["agent"]["hidden_app_backed"] is True
        else:
            assert response.status_code == HTTPStatus.NOT_FOUND, body
            expected_code = "agent_not_found_error" if failure == "archived-inline" else "agent_version_not_found_error"
            assert body["code"] == expected_code
            assert stored_agent.backing_app_id is None
            assert session.scalar(select(App.id).where(App.mode == AppMode.AGENT)) is None
            assert session.scalar(select(AgentDebugConversation.id)) is None
            assert session.scalar(select(Conversation.id)) is None


def test_node_composer_copy_validate_and_candidates(
    harness: Harness, node_composer_target: NodeComposerTarget, composer_backends: ComposerBackends
) -> None:
    """Reject unavailable sources without creating inline state, then copy a published active roster Agent once."""
    target = node_composer_target
    copy_path = f"{target.path}/copy-from-roster"
    source_agent_id, source_app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        source = session.get_one(Agent, source_agent_id)
        stale_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=source_agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=source_agent_id,
            version=2,
            config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "Copy this prompt"}}),
        )
        stale_snapshot_id, snapshot_id = stale_snapshot.id, snapshot.id
        source.active_config_snapshot_id = snapshot_id
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=source_agent_id,
            current_snapshot_id=stale_snapshot_id,
            node_job_config=WorkflowNodeJobConfig(workflow_prompt="Run"),
        )
        published_skill = Skill(tenant_id=harness.tenant_id, name="published-skill", display_name="Published Skill")
        draft_skill = Skill(tenant_id=harness.tenant_id, name="draft-skill", display_name="Draft Skill")
        session.add_all([stale_snapshot, snapshot, binding, published_skill, draft_skill])
        session.flush()
        skill_id = published_skill.id
        session.add_all(
            [
                AgentSkillBindingSnapshot(
                    tenant_id=harness.tenant_id,
                    agent_id=source_agent_id,
                    config_snapshot_id=snapshot_id,
                    skill_id=skill_id,
                    priority=0,
                ),
                AgentSkillBinding(
                    tenant_id=harness.tenant_id, agent_id=source_agent_id, skill_id=draft_skill.id, priority=0
                ),
            ]
        )
        binding_id = binding.id

    payload = {"source_agent_id": source_agent_id, "source_snapshot_id": snapshot_id, "idempotency_key": "copy-node"}
    wrong_source = harness.client.post(
        copy_path, json={**payload, "source_agent_id": str(uuid4())}, headers=harness.headers
    )
    assert wrong_source.status_code == HTTPStatus.BAD_REQUEST, wrong_source.get_json()
    assert wrong_source.get_json()["code"] == "invalid_composer_config_error"

    unpublished = harness.client.post(copy_path, json=payload, headers=harness.headers)
    assert unpublished.status_code == HTTPStatus.BAD_REQUEST, unpublished.get_json()
    assert unpublished.get_json()["code"] == "invalid_composer_config_error"
    with harness.sessions.begin() as session:
        session.get_one(Agent, source_agent_id).agent_kind = AgentKind.EXTERNAL_A2A
        session.add(
            AgentConfigRevision(
                tenant_id=harness.tenant_id,
                agent_id=source_agent_id,
                current_snapshot_id=snapshot_id,
                revision=1,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            )
        )
    external_source = harness.client.post(copy_path, json=payload, headers=harness.headers)
    assert external_source.status_code == HTTPStatus.NOT_FOUND, external_source.get_json()
    assert external_source.get_json()["code"] == "agent_not_found_error"
    with harness.sessions.begin() as session:
        session.get_one(Agent, source_agent_id).agent_kind = AgentKind.DIFY_AGENT

    for scope, status in (
        (AgentScope.ROSTER, AgentStatus.ARCHIVED),
        (AgentScope.WORKFLOW_ONLY, AgentStatus.ACTIVE),
    ):
        with harness.sessions.begin() as session:
            source = session.get_one(Agent, source_agent_id)
            source.scope = scope
            source.status = status
        rejected = harness.client.post(copy_path, json=payload, headers=harness.headers)
        assert rejected.status_code == HTTPStatus.BAD_REQUEST, rejected.get_json()
        assert rejected.get_json()["code"] == "invalid_composer_config_error"
        assert rejected.get_json()["message"] == "Source agent must be an active roster agent."
    with harness.sessions.begin() as session:
        session.get_one(Agent, source_agent_id).scope = AgentScope.ROSTER

    stale = harness.client.post(
        copy_path, json={**payload, "source_snapshot_id": stale_snapshot_id}, headers=harness.headers
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
    assert stale.get_json()["code"] == "agent_version_conflict_error"
    with harness.sessions() as session:
        persisted_binding = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert persisted_binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert persisted_binding.agent_id == source_agent_id
        assert persisted_binding.current_snapshot_id == stale_snapshot_id
        assert list(session.scalars(select(Agent.id))) == [source_agent_id]
        assert list(session.scalars(select(App.id).where(App.mode == AppMode.AGENT))) == [source_app_id]
        assert set(session.scalars(select(AgentConfigSnapshot.id))) == {stale_snapshot_id, snapshot_id}
        assert session.scalar(select(AgentConfigDraft.id)) is None
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None

    copied = harness.client.post(copy_path, json=payload, headers=harness.headers)
    assert copied.status_code == HTTPStatus.OK, copied.get_json()
    copied_state = copied.get_json()
    copied_agent_id = copied_state["agent"]["id"]
    copied_snapshot_id = copied_state["active_config_snapshot"]["id"]
    conversation_id = copied_state["debug_conversation_id"]
    assert copied_agent_id != source_agent_id
    assert copied_state["binding"]["binding_type"] == "inline_agent"
    assert copied_state["node_job"]["workflow_prompt"] == "Run"
    assert copied_state["agent_soul"]["prompt"]["system_prompt"] == "Copy this prompt"
    assert conversation_id

    retried = harness.client.post(copy_path, json=payload, headers=harness.headers)
    assert retried.status_code == HTTPStatus.OK, retried.get_json()
    retried_state = retried.get_json()
    assert retried_state["agent"]["id"] == copied_agent_id
    assert retried_state["active_config_snapshot"]["id"] == copied_snapshot_id
    assert retried_state["debug_conversation_id"] == conversation_id

    without_retry_key = harness.client.post(
        copy_path, json={**payload, "idempotency_key": None}, headers=harness.headers
    )
    assert without_retry_key.status_code == HTTPStatus.BAD_REQUEST, without_retry_key.get_json()
    assert without_retry_key.get_json()["code"] == "invalid_composer_config_error"
    with harness.sessions() as session:
        persisted_binding = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert persisted_binding.agent_id == copied_agent_id
        assert persisted_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert persisted_binding.current_snapshot_id == copied_snapshot_id
        assert persisted_binding.node_job_config.workflow_prompt == "Run"
        assert session.get_one(Agent, source_agent_id).active_config_snapshot_id == snapshot_id
        assert list(session.scalars(select(Agent.id).where(Agent.scope == AgentScope.WORKFLOW_ONLY))) == [
            copied_agent_id
        ]
        assert list(session.scalars(select(AgentDebugConversation.conversation_id))) == [conversation_id]
        assert list(session.scalars(select(Conversation.id))) == [conversation_id]
        assert list(
            session.scalars(select(AgentSkillBinding.skill_id).where(AgentSkillBinding.agent_id == copied_agent_id))
        ) == [skill_id]
        copied_skill_snapshots = session.scalars(
            select(AgentSkillBindingSnapshot).where(AgentSkillBindingSnapshot.agent_id == copied_agent_id)
        ).all()
        assert [(row.config_snapshot_id, row.skill_id) for row in copied_skill_snapshots] == [
            (copied_snapshot_id, skill_id)
        ]

    validated = harness.client.post(
        f"{target.path}/validate",
        json={"variant": "workflow", "save_strategy": "node_job_only", "node_job": copied_state["node_job"]},
        headers=harness.headers,
    )
    assert validated.status_code == HTTPStatus.OK, validated.get_json()
    assert validated.get_json()["result"] == "success"
    assert validated.get_json()["errors"] == []

    # SQLite can run the default-provider lookup's window query.
    with config_overrides_context(DB_TYPE="mysql", POSITION_TOOL_INCLUDES="time", POSITION_TOOL_EXCLUDES=""):
        candidates = harness.client.get(f"{target.path}/candidates", headers=harness.headers)
    assert candidates.status_code == HTTPStatus.OK, candidates.get_json()
    candidate_state = candidates.get_json()
    assert candidate_state["variant"] == "workflow"
    assert candidate_state["allowed_node_job_candidates"]["previous_node_outputs"] == []
    assert "time/*" in {tool["id"] for tool in candidate_state["allowed_soul_candidates"]["dify_tools"]}
    assert composer_backends.tool_tenants == [harness.tenant_id]


def test_node_composer_candidates_and_validation_use_owned_metadata(
    harness: Harness, node_composer_target: NodeComposerTarget, composer_backends: ComposerBackends
) -> None:
    """Read the admitted draft's labels and reject out-of-scope datasets without writing."""
    target = node_composer_target
    owned_dataset_id, foreign_dataset_id = str(uuid4()), str(uuid4())
    dataset_refs = [{"id": owned_dataset_id}, {"id": foreign_dataset_id}]
    knowledge_set = {
        "id": "support",
        "name": "Support KB",
        "datasets": dataset_refs,
        "query": {"mode": "generated_query"},
        "retrieval": {"mode": "multiple", "top_k": 3},
    }
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        workflow = session.get_one(Workflow, target.workflow_id)
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {"id": "upstream", "data": {"type": "llm"}},
                    {
                        "id": "upstream-agent",
                        "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
                    },
                    {"id": "node-1", "data": {"type": "llm"}},
                    {"id": "side-node", "data": {"type": "llm"}},
                ],
                "edges": [
                    {"source": "upstream", "target": "upstream-agent"},
                    {"source": "upstream-agent", "target": "node-1"},
                ],
            }
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            version=1,
            config_snapshot=AgentSoulConfig.model_validate({"knowledge": {"sets": [knowledge_set]}}),
        )
        session.add_all(
            [
                snapshot,
                make_dataset(dataset_id=owned_dataset_id, tenant_id=harness.tenant_id, name="Stored dataset"),
                make_dataset(dataset_id=foreign_dataset_id, tenant_id=str(uuid4()), name="Foreign dataset"),
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=target.app_id,
                    workflow_id=target.workflow_id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="node-1",
                    binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                    agent_id=agent_id,
                    current_snapshot_id=snapshot.id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=target.app_id,
                    workflow_id=target.workflow_id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="upstream-agent",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    node_job_config=WorkflowNodeJobConfig(
                        declared_outputs=[DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING)]
                    ),
                ),
                *[
                    WorkflowDraftVariable.new_node_variable(
                        app_id=app_id,
                        user_id=account_id,
                        node_id=node_id,
                        name=name,
                        value=StringSegment(value="Only the label belongs in the candidate response"),
                        node_execution_id=str(uuid4()),
                    )
                    for app_id, account_id, node_id, name in (
                        (target.app_id, harness.account_id, "upstream", "answer"),
                        (target.app_id, str(uuid4()), "upstream", "other_account"),
                        (str(uuid4()), harness.account_id, "upstream", "other_app"),
                        (target.app_id, harness.account_id, "side-node", "not_upstream"),
                        (target.app_id, harness.account_id, "upstream-agent", "superseded_by_declared_outputs"),
                    )
                ],
            ]
        )

    with config_overrides_context(DB_TYPE="mysql", POSITION_TOOL_INCLUDES="time", POSITION_TOOL_EXCLUDES=""):
        response = harness.client.get(f"{target.path}/candidates", headers=harness.headers)
    assert response.status_code == HTTPStatus.OK, response.get_json()
    body = response.get_json()
    outputs = body["allowed_node_job_candidates"]["previous_node_outputs"]
    [output] = [candidate for candidate in outputs if candidate["inferred"]]
    assert (output["selector"], output["value_type"], output["inferred"]) == (["upstream", "answer"], "string", True)
    assert ["upstream-agent", "summary"] in [candidate["selector"] for candidate in outputs]
    [knowledge] = body["allowed_soul_candidates"]["knowledge_sets"]
    assert knowledge["missing_dataset_ids"] == [foreign_dataset_id]
    assert [(dataset["name"], dataset["missing"]) for dataset in knowledge["datasets"]] == [
        ("Stored dataset", False),
        (foreign_dataset_id, True),
    ]
    assert composer_backends.tool_tenants == [harness.tenant_id]
    assert composer_backends.tool_connections == [0]

    rejected = harness.client.post(
        f"{target.path}/validate",
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "agent_soul": {"knowledge": {"sets": [knowledge_set]}},
        },
    )
    assert rejected.status_code == HTTPStatus.BAD_REQUEST
    assert rejected.get_json()["code"] == "invalid_composer_config_error"
    assert rejected.get_json()["message"] == (
        "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: " + foreign_dataset_id
    )
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft.id)) is None
        assert session.scalar(select(AgentDebugConversation.id)) is None


def test_node_composer_copy_retry_preserves_binding_after_inline_agent_cleanup(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Retrying a historical dangling inline binding returns its node state without recreating resources."""
    target = node_composer_target
    missing_agent_id, missing_snapshot_id = str(uuid4()), str(uuid4())
    with harness.sessions.begin() as session:
        binding = WorkflowAgentNodeBinding(
            tenant_id=harness.tenant_id,
            app_id=target.app_id,
            workflow_id=target.workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-1",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=missing_agent_id,
            current_snapshot_id=missing_snapshot_id,
            node_job_config=WorkflowNodeJobConfig(workflow_prompt="Keep this node job"),
        )
        session.add(binding)
        binding_id = binding.id

    response = harness.client.post(
        f"{target.path}/copy-from-roster",
        json={"source_agent_id": str(uuid4()), "idempotency_key": "copy-node"},
        headers=harness.headers,
    )

    assert response.status_code == HTTPStatus.OK, response.get_json()
    state = response.get_json()
    assert state["binding"]["id"] == binding_id
    assert state["binding"]["binding_type"] == WorkflowAgentBindingType.INLINE_AGENT.value
    assert state["binding"]["agent_id"] == missing_agent_id
    assert state["binding"]["current_snapshot_id"] == missing_snapshot_id
    assert state["node_job"]["workflow_prompt"] == "Keep this node job"
    assert state["agent"] is None
    assert state["active_config_snapshot"] is None
    assert state["debug_conversation_id"] is None
    assert state["debug_conversation_message_count"] == 0
    with harness.sessions() as session:
        persisted_binding = session.get_one(WorkflowAgentNodeBinding, binding_id)
        assert persisted_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert persisted_binding.agent_id == missing_agent_id
        assert persisted_binding.current_snapshot_id == missing_snapshot_id
        assert persisted_binding.node_job_config.workflow_prompt == "Keep this node job"
        assert session.scalar(select(Agent.id)) is None
        assert session.scalar(select(App.id).where(App.mode == AppMode.AGENT)) is None
        assert session.scalar(select(AgentConfigSnapshot.id)) is None
        assert session.scalar(select(AgentConfigDraft.id)) is None
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None


@pytest.mark.parametrize("target_failure", ["missing", "foreign", "unsupported-mode"])
def test_workflow_composer_validates_payload_before_resolving_unavailable_app(
    harness: Harness, target_failure: str
) -> None:
    """After Console admission, payload errors precede target errors when both conditions fail."""
    app_id = str(uuid4())
    if target_failure != "missing":
        with harness.sessions.begin() as session:
            session.add(
                App(
                    id=app_id,
                    name="Unavailable Workflow",
                    tenant_id=str(uuid4()) if target_failure == "foreign" else harness.tenant_id,
                    mode=AppMode.WORKFLOW if target_failure == "foreign" else AppMode.COMPLETION,
                    enable_api=False,
                    enable_site=False,
                )
            )
    path = f"/console/api/apps/{app_id}/workflows/draft/nodes/node-1/agent-composer"
    invalid = harness.client.put(path, json={}, headers=harness.headers)
    assert invalid.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, invalid.get_json()
    assert invalid.get_json()["code"] == "unprocessable_entity"

    valid = harness.client.put(
        path, json={"variant": "workflow", "save_strategy": "node_job_only"}, headers=harness.headers
    )
    assert valid.status_code == HTTPStatus.NOT_FOUND, valid.get_json()
    assert valid.get_json()["code"] == "app_not_found"


def test_agent_config_selects_personal_build_draft_and_persists_shared_file_upload(harness: Harness) -> None:
    """Exercise the real Agent asset routes with distinct shared and owner-scoped Build drafts."""
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        shared = AgentConfigDraft(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DRAFT,
            config_snapshot=AgentSoulConfig(),
        )
        build = AgentConfigDraft(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            account_id=harness.account_id,
            draft_owner_key=harness.account_id,
            config_snapshot=AgentSoulConfig(),
        )
        upload = UploadFile(
            tenant_id=harness.tenant_id,
            storage_type=StorageType.LOCAL,
            key="uploads/review.txt",
            name="review.txt",
            size=5,
            extension="txt",
            mime_type="text/plain",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=harness.account_id,
            created_at=naive_utc_now(),
            used=False,
        )
        session.add_all([shared, build, upload])
        session.flush()
        shared_id, build_id, upload_id = shared.id, build.id, upload.id
    path = f"/console/api/agent/{agent_id}/config"
    manifest = harness.client.get(f"{path}/manifest?draft_type=debug_build", headers=harness.headers)
    assert manifest.status_code == HTTPStatus.OK, manifest.get_json()
    assert manifest.get_json()["config_version"]["id"] == build_id
    missing = harness.client.get(f"{path}/skills/missing/files/download?path=README.md", headers=harness.headers)
    assert missing.status_code == HTTPStatus.NOT_FOUND, missing.get_json()
    response = harness.client.post(
        f"{path}/files/batch", headers=harness.headers, json={"upload_file_ids": [upload_id]}
    )
    assert response.status_code == HTTPStatus.CREATED, response.get_json()
    assert response.get_json()["config_version"]["id"] == shared_id
    with harness.sessions() as session:
        draft = session.get_one(AgentConfigDraft, shared_id)
        assert [ref.file_id for ref in AgentSoulConfig.model_validate(draft.config_snapshot_dict).config_files] == [
            upload_id
        ]
        assert not AgentSoulConfig.model_validate(
            session.get_one(AgentConfigDraft, build_id).config_snapshot_dict
        ).config_files


@pytest.mark.parametrize("foreign", [False, True], ids=["missing", "foreign"])
def test_agent_config_rejects_unavailable_agent(harness: Harness, foreign: bool) -> None:
    """Return the same Agent error for missing and foreign IDs on reads and uploads."""
    agent_id = harness.create_agent(tenant_id=str(uuid4()))[0] if foreign else str(uuid4())
    path = f"/console/api/agent/{agent_id}/config"
    manifest = harness.client.get(f"{path}/manifest", headers=harness.headers)
    upload = harness.client.post(
        f"{path}/files/batch", headers=harness.headers, json={"upload_file_ids": [str(uuid4())]}
    )
    for response in (manifest, upload):
        assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
        assert response.get_json()["code"] == "agent_not_found_error"
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft.id)) is None


@pytest.mark.parametrize("failure", ["missing", "foreign", "unsupported-mode"])
def test_workflow_config_rejects_unavailable_app(harness: Harness, failure: str) -> None:
    """Require a tenant-owned Workflow or Chatflow App before reaching node config."""
    app_id = str(uuid4())
    if failure != "missing":
        with harness.sessions.begin() as session:
            session.add(
                make_app(
                    app_id=app_id,
                    tenant_id=str(uuid4()) if failure == "foreign" else harness.tenant_id,
                    mode=AppMode.COMPLETION if failure == "unsupported-mode" else AppMode.WORKFLOW,
                )
            )
    path = f"/console/api/apps/{app_id}/agent/config"
    manifest = harness.client.get(f"{path}/manifest?node_id=node-1", headers=harness.headers)
    upload = harness.client.post(
        f"{path}/files/batch?node_id=node-1", headers=harness.headers, json={"upload_file_ids": [str(uuid4())]}
    )
    for response in (manifest, upload):
        assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
        assert response.get_json()["code"] == "app_not_found"
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft.id)) is None


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        ("unbound", HTTPStatus.BAD_REQUEST, "agent_not_bound"),
        ("foreign-binding", HTTPStatus.BAD_REQUEST, "agent_not_bound"),
        ("foreign-agent", HTTPStatus.NOT_FOUND, "agent_not_found_error"),
    ],
)
def test_workflow_config_requires_owned_node_binding_and_agent(
    harness: Harness, failure: str, status: HTTPStatus, code: str
) -> None:
    """Reject a different node, a foreign binding, or a binding to a foreign Agent."""
    tenant_id = str(uuid4()) if failure == "foreign-agent" else harness.tenant_id
    agent_id, _ = harness.create_agent(tenant_id=tenant_id)
    app_id = str(uuid4())
    with harness.sessions.begin() as session:
        workflow = make_workflow(app_id=app_id, tenant_id=harness.tenant_id, created_by=harness.account_id)
        session.add_all(
            [
                make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW),
                workflow,
                WorkflowAgentNodeBinding(
                    tenant_id=str(uuid4()) if failure == "foreign-binding" else harness.tenant_id,
                    app_id=app_id,
                    workflow_id=workflow.id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="other-node" if failure == "unbound" else "node-1",
                    binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                    agent_id=agent_id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )
    response = harness.client.post(
        f"/console/api/apps/{app_id}/agent/config/files/batch?node_id=node-1",
        headers=harness.headers,
        json={"upload_file_ids": [str(uuid4())]},
    )
    assert response.status_code == status, response.get_json()
    assert response.get_json()["code"] == code
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft.id)) is None


@pytest.mark.parametrize(
    ("workflow_version", "binding_version"),
    [
        ("2026-01-01 00:00:00", "2026-01-01 00:00:00"),
        ("2026-01-01 00:00:00", Workflow.VERSION_DRAFT),
        (Workflow.VERSION_DRAFT, "2026-01-01 00:00:00"),
    ],
    ids=["published-only", "published-workflow", "published-binding"],
)
def test_workflow_config_rejects_non_draft_node_binding(
    harness: Harness, workflow_version: str, binding_version: str
) -> None:
    """Require a draft workflow and binding before reading config or preparing an asset write."""
    agent_id, _ = harness.create_agent()
    app_id = str(uuid4())
    with harness.sessions.begin() as session:
        workflow = make_workflow(
            app_id=app_id, tenant_id=harness.tenant_id, created_by=harness.account_id, version=workflow_version
        )
        soul = AgentSoulConfig(config_note="Existing config")
        snapshot = AgentConfigSnapshot(tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=soul)
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id
        upload_file = make_upload_file(tenant_id=harness.tenant_id, created_by=harness.account_id)
        snapshot_id, upload_file_id = snapshot.id, upload_file.id
        session.add_all(
            [
                make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW),
                workflow,
                snapshot,
                upload_file,
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=app_id,
                    workflow_id=workflow.id,
                    workflow_version=binding_version,
                    node_id="node-1",
                    binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                    agent_id=agent_id,
                    current_snapshot_id=snapshot_id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )

    path = f"/console/api/apps/{app_id}/agent/config"
    manifest = harness.client.get(f"{path}/manifest?node_id=node-1", headers=harness.headers)
    uploaded = harness.client.post(
        f"{path}/files/batch?node_id=node-1", headers=harness.headers, json={"upload_file_ids": [upload_file_id]}
    )
    for response in (manifest, uploaded):
        assert response.status_code == HTTPStatus.BAD_REQUEST, response.get_json()
        assert response.get_json()["code"] == "agent_not_bound"
    with harness.sessions() as session:
        assert session.scalars(select(AgentConfigDraft)).all() == []
        stored_snapshot = session.get_one(AgentConfigSnapshot, snapshot_id)
        assert AgentSoulConfig.model_validate(stored_snapshot.config_snapshot_dict) == soul


def test_workflow_config_selects_only_draft_agent_when_published_binding_exists(harness: Harness) -> None:
    """Read the draft binding's Agent and limit asset writes to that Agent's shared draft."""
    app_id = str(uuid4())
    with harness.sessions.begin() as session:
        app = make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW)
        published_workflow = make_workflow(
            app_id=app_id, tenant_id=harness.tenant_id, created_by=harness.account_id, version="2026-01-01 00:00:00"
        )
        draft_workflow = make_workflow(app_id=app_id, tenant_id=harness.tenant_id, created_by=harness.account_id)
        app.workflow_id = published_workflow.id
        upload_file = make_upload_file(tenant_id=harness.tenant_id, created_by=harness.account_id)
        session.add_all([app, published_workflow, draft_workflow, upload_file])
        upload_file_id = upload_file.id
        targets: dict[str, tuple[str, str]] = {}
        for workflow, name in ((published_workflow, "Published Agent"), (draft_workflow, "Draft Agent")):
            agent = Agent(tenant_id=harness.tenant_id, name=name, scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
            snapshot = AgentConfigSnapshot(
                tenant_id=harness.tenant_id,
                agent_id=agent.id,
                version=1,
                config_snapshot=AgentSoulConfig(config_note=name),
            )
            agent.active_config_snapshot_id = snapshot.id
            session.add_all(
                [
                    agent,
                    snapshot,
                    WorkflowAgentNodeBinding(
                        tenant_id=harness.tenant_id,
                        app_id=app_id,
                        workflow_id=workflow.id,
                        workflow_version=workflow.version,
                        node_id="node-1",
                        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                        agent_id=agent.id,
                        current_snapshot_id=snapshot.id,
                        node_job_config=WorkflowNodeJobConfig(),
                    ),
                ]
            )
            targets[workflow.version] = (agent.id, snapshot.id)
        draft_agent_id, draft_snapshot_id = targets[Workflow.VERSION_DRAFT]

    path = f"/console/api/apps/{app_id}/agent/config"
    manifest = harness.client.get(f"{path}/manifest?node_id=node-1", headers=harness.headers)
    assert manifest.status_code == HTTPStatus.OK, manifest.get_json()
    assert manifest.get_json()["agent_id"] == draft_agent_id
    assert manifest.get_json()["config_version"]["id"] == draft_snapshot_id

    uploaded = harness.client.post(
        f"{path}/files/batch?node_id=node-1", headers=harness.headers, json={"upload_file_ids": [upload_file_id]}
    )
    assert uploaded.status_code == HTTPStatus.CREATED, uploaded.get_json()
    with harness.sessions() as session:
        draft = session.scalars(select(AgentConfigDraft)).one()
        assert uploaded.get_json()["config_version"]["id"] == draft.id
        assert draft.agent_id == draft_agent_id
        assert draft.base_snapshot_id == draft_snapshot_id
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        assert [file.file_id for file in soul.config_files] == [upload_file_id]


@pytest.mark.parametrize("failure", ["missing-build", "other-editor-build", "missing-snapshot", "other-agent-snapshot"])
def test_agent_config_rejects_missing_or_unowned_config_version(harness: Harness, failure: str) -> None:
    """Failed reads and uploads never fall back to, or prepare, a shared draft."""
    agent_id, _ = harness.create_agent()
    snapshot_id = str(uuid4()) if failure.endswith("snapshot") else None
    with harness.sessions.begin() as session:
        upload_file = make_upload_file(tenant_id=harness.tenant_id, created_by=harness.account_id)
        owned_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.get_one(Agent, agent_id).active_config_snapshot_id = owned_snapshot.id
        session.add_all([upload_file, owned_snapshot])
        upload_file_id = upload_file.id
        before_draft_ids: list[str] = []
        if failure == "other-editor-build":
            other_editor_id = str(uuid4())
            draft = AgentConfigDraft(
                tenant_id=harness.tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=other_editor_id,
                draft_owner_key=other_editor_id,
                config_snapshot=AgentSoulConfig(),
            )
            session.add(draft)
            before_draft_ids.append(draft.id)
        if snapshot_id is not None and failure == "other-agent-snapshot":
            other_agent = Agent(
                tenant_id=harness.tenant_id,
                name="Other roster Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
            )
            session.add_all(
                [
                    other_agent,
                    AgentConfigSnapshot(
                        id=snapshot_id,
                        tenant_id=harness.tenant_id,
                        agent_id=other_agent.id,
                        version=1,
                        config_snapshot=AgentSoulConfig(),
                    ),
                ]
            )

    query = {"version_id": snapshot_id} if snapshot_id is not None else {"draft_type": "debug_build"}
    path = f"/console/api/agent/{agent_id}/config"
    manifest = harness.client.get(f"{path}/manifest", headers=harness.headers, query_string=query)
    upload = harness.client.post(
        f"{path}/files/batch", headers=harness.headers, query_string=query, json={"upload_file_ids": [upload_file_id]}
    )
    for response in (manifest, upload):
        assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
        assert response.get_json()["code"] == "config_version_not_found"
    with harness.sessions() as session:
        assert list(session.scalars(select(AgentConfigDraft.id))) == before_draft_ids


def test_workflow_config_validates_request_before_resolving_missing_app(harness: Harness) -> None:
    """An invalid query or body precedes target resolution after Console admission."""
    path = f"/console/api/apps/{uuid4()}/agent/config"
    manifest = harness.client.get(f"{path}/manifest?draft_type=invalid", headers=harness.headers)
    assert manifest.status_code == HTTPStatus.BAD_REQUEST, manifest.get_json()
    assert manifest.get_json()["code"] == "invalid_param"
    upload = harness.client.post(f"{path}/files/batch", headers=harness.headers, json={"upload_file_ids": []})
    assert upload.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, upload.get_json()
    assert upload.get_json()["code"] == "unprocessable_entity"


@dataclass(frozen=True)
class _AgentGenerationCall:
    app_id: str
    account_id: str
    args: dict[str, object]
    invoke_from: InvokeFrom
    streaming: bool


@dataclass(frozen=True)
class _AgentFinalizationCall:
    app_id: str
    account_id: str
    conversation_id: str
    external_trace_id: str | None


class _ClosableAgentStream:
    """Iterator wrapper that counts only explicit ``close()`` calls rather than generator exhaustion or GC."""

    def __init__(self, chunks: Generator[str], on_close: Callable[[], None]) -> None:
        self._chunks = chunks
        self._on_close = on_close
        self._closed = False

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> str:
        return next(self._chunks)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._on_close()
        self._chunks.close()


@dataclass
class _AgentGenerator:
    calls: list[_AgentGenerationCall] = field(default_factory=list)
    finalizations: list[_AgentFinalizationCall] = field(default_factory=list)
    closed_streams: int = 0
    collected_bindings: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    custom_chunks: list[str] | None = None
    finalize_error: Exception | None = None

    def _record_stream_close(self) -> None:
        self.closed_streams += 1

    def __call__(
        self,
        *,
        app_model: App,
        user: Account,
        args: Mapping[str, object],
        invoke_from: InvokeFrom,
        session: Session,
        streaming: bool,
    ) -> Iterator[str]:
        """Record the call and stage a write that requires the runtime's final commit."""
        conversation_id = args["conversation_id"]
        assert isinstance(conversation_id, str)
        self.calls.append(_AgentGenerationCall(app_model.id, user.id, dict(args), invoke_from, streaming))
        session.get_one(Conversation, conversation_id).name = f"Generation {len(self.calls)}"
        return _ClosableAgentStream(self._stream(conversation_id), self._record_stream_close)

    def _stream(self, conversation_id: str) -> Generator[str]:
        if self.custom_chunks is not None:
            yield from self.custom_chunks
            return
        yield "event: ping\n\n"
        for event_name in ("message", "message_end"):
            payload = {"event": event_name, "conversation_id": conversation_id}
            yield f"data: {json.dumps(payload)}\n\n"

    def finalize_build_chat(
        self,
        *,
        session: Session,
        app_model: App,
        user: Account,
        conversation_id: str,
        external_trace_id: str | None = None,
    ) -> None:
        """Record finalization after the runtime closes its preparation transaction."""
        self.finalizations.append(_AgentFinalizationCall(app_model.id, user.id, conversation_id, external_trace_id))
        assert not session.in_transaction()
        if self.finalize_error is not None:
            raise self.finalize_error


@pytest.fixture
def agent_generator(harness: Harness) -> _AgentGenerator:
    """Keep admission and persistence real while recording the engine calls."""
    app = harness.client.application
    with app.app_context():
        services = application_services()
    generator = _AgentGenerator()

    def collect_resources(*, tenant_id: str, binding_ids: tuple[str, ...]) -> None:
        """Only observe retirement after it is visible to an independent transaction."""
        with harness.sessions() as session:
            for binding_id in binding_ids:
                binding = session.get_one(AgentWorkspaceBinding, binding_id)
                assert binding.tenant_id == tenant_id
                assert binding.status == AgentWorkingResourceStatus.RETIRED
        generator.collected_bindings.append((tenant_id, binding_ids))

    runtime = AgentConsoleRuntime(
        session_factory=harness.sessions,
        preview_enabled=FeatureService.is_agent_preview_enabled,
        generate=generator,
        finalize_build_chat=generator.finalize_build_chat,
        collect_resources=collect_resources,
    )
    app.extensions["application_services"] = replace(services, agent_apps=replace(services.agent_apps, runtime=runtime))
    return generator


@dataclass(frozen=True)
class _AgentChatTarget:
    agent_id: str
    app_id: str
    path: str


@pytest.fixture(params=["agent", "apps"], ids=["agent-id-route", "app-id-route"])
def agent_chat_target(harness: Harness, request: pytest.FixtureRequest) -> _AgentChatTarget:
    """Create the same Agent App for each of its two real debugger entry points."""
    agent_id, app_id = harness.create_agent()
    surface: str = request.param
    target_id = app_id if surface == "apps" else agent_id
    return _AgentChatTarget(agent_id, app_id, f"/console/api/{surface}/{target_id}/chat-messages")


@pytest.mark.parametrize(
    ("edition", "start_payload"),
    [
        (DeploymentEdition.CLOUD, {}),
        (DeploymentEdition.CLOUD, {"conversation_id": None}),
        (DeploymentEdition.CLOUD, {"conversation_id": ""}),
        (DeploymentEdition.ENTERPRISE, {}),
    ],
    ids=["cloud-omitted", "cloud-null", "cloud-empty", "enterprise"],
)
def test_agent_preview_chat_creates_and_reuses_conversation(
    harness: Harness,
    agent_chat_target: _AgentChatTarget,
    agent_generator: _AgentGenerator,
    edition: DeploymentEdition,
    start_payload: dict[str, str | None],
) -> None:
    """Start and resume Preview over SSE, committing generation work in the selected conversation."""
    agent_id, app_id, path = agent_chat_target.agent_id, agent_chat_target.app_id, agent_chat_target.path
    headers = {**harness.headers, "X-Trace-Id": "preview-trace"}
    with config_overrides_context(DEPLOYMENT_EDITION=edition):
        started = harness.client.post(
            path,
            headers=headers,
            json={"inputs": {}, "query": "Start", "_agent_runtime_exit_intent": "delete", **start_payload},
            buffered=True,
        )
        assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
        with harness.sessions() as session:
            preview = session.scalars(
                select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            assert preview.draft_type == AgentConfigDraftType.DRAFT
            assert preview.tenant_id == harness.tenant_id
            assert (preview.account_id, preview.app_id) == (harness.account_id, app_id)
            conversation_id = preview.conversation_id
            assert session.get_one(Conversation, conversation_id).name == "Generation 1"
        resumed = harness.client.post(
            path,
            headers=headers,
            json={"inputs": {}, "query": "Resume", "conversation_id": conversation_id, "response_mode": "streaming"},
            buffered=True,
        )

    for response in (started, resumed):
        assert response.status_code == HTTPStatus.OK, response.get_data(as_text=True)
        assert response.mimetype == "text/event-stream"
        ping, message, end, trailing = response.get_data(as_text=True).split("\n\n")
        assert (ping, trailing) == ("event: ping", "")
        assert json.loads(message.removeprefix("data: ")) == {"event": "message", "conversation_id": conversation_id}
        assert json.loads(end.removeprefix("data: ")) == {"event": "message_end", "conversation_id": conversation_id}

    assert len(agent_generator.calls) == 2
    for call, query in zip(agent_generator.calls, ("Start", "Resume"), strict=True):
        assert (call.app_id, call.account_id, call.invoke_from, call.streaming) == (
            app_id,
            harness.account_id,
            InvokeFrom.DEBUGGER,
            True,
        )
        assert call.args["draft_type"] == "draft"
        assert call.args["conversation_id"] == conversation_id
        assert call.args["query"] == query
        assert call.args["external_trace_id"] == "preview-trace"
        assert call.args["response_mode"] == "streaming"
        assert call.args["auto_generate_name"] is False
        assert "_agent_runtime_exit_intent" not in call.args
    with harness.sessions() as session:
        assert session.get_one(Conversation, conversation_id).name == "Generation 2"


def _attach_preview_binding(
    session: Session, *, tenant_id: str, app_id: str, conversation_id: str, agent_id: str
) -> str:
    """Stage an active Binding owned by the prior Preview conversation."""
    workspace = AgentWorkspace(
        tenant_id=tenant_id,
        app_id=app_id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id=conversation_id,
        owner_scope_key="root",
        backend_workspace_ref="preview-workspace",
    )
    binding = AgentWorkspaceBinding(
        tenant_id=tenant_id,
        app_id=app_id,
        workspace_id=workspace.id,
        agent_id=agent_id,
        agent_config_version_id=str(uuid4()),
        agent_config_version_kind=AgentConfigVersionKind.DRAFT,
        backend_binding_ref="preview-binding",
    )
    session.get_one(Conversation, conversation_id).agent_workspace_binding_id = binding.id
    session.add_all([workspace, binding])
    return binding.id


@pytest.mark.parametrize("has_binding", [False, True], ids=["without-binding", "with-binding"])
def test_agent_preview_rotation_schedules_collection_only_for_a_retired_binding(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator, has_binding: bool
) -> None:
    """Rotate the Preview mapping and, if present, collect its prior Binding after commit."""
    agent_id, app_id, path = agent_chat_target.agent_id, agent_chat_target.app_id, agent_chat_target.path
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        response = harness.client.post(
            path, headers=harness.headers, json={"inputs": {}, "query": "First preview"}, buffered=True
        )
        assert response.status_code == HTTPStatus.OK, response.get_data(as_text=True)
        with harness.sessions.begin() as session:
            preview = session.scalars(
                select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            preview_id = preview.id
            prior_id = preview.conversation_id
            assert session.get_one(Conversation, prior_id).agent_workspace_binding_id is None
            binding_id = None
            if has_binding:
                binding_id = _attach_preview_binding(
                    session, tenant_id=harness.tenant_id, app_id=app_id, conversation_id=prior_id, agent_id=agent_id
                )

        rotated = harness.client.post(
            path, headers=harness.headers, json={"inputs": {}, "query": "Next preview"}, buffered=True
        )

    assert rotated.status_code == HTTPStatus.OK, rotated.get_data(as_text=True)
    expected_collections = [(harness.tenant_id, (binding_id,))] if binding_id is not None else []
    assert agent_generator.collected_bindings == expected_collections
    with harness.sessions() as session:
        new_id = session.get_one(AgentDebugConversation, preview_id).conversation_id
        assert new_id != prior_id
        assert session.get_one(Conversation, new_id).app_id == app_id
        assert agent_generator.calls[-1].args["conversation_id"] == new_id


def test_agent_preview_rotation_rolls_back_for_another_agents_binding(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """A Binding for another Agent prevents rotation even with a matching Conversation owner."""
    agent_id, app_id, path = agent_chat_target.agent_id, agent_chat_target.app_id, agent_chat_target.path
    other_agent_id, _ = harness.create_agent(name="Other Agent")
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        started = harness.client.post(
            path, headers=harness.headers, json={"inputs": {}, "query": "First preview"}, buffered=True
        )
        assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
        with harness.sessions.begin() as session:
            preview = session.scalars(
                select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            preview_id = preview.id
            prior_id = preview.conversation_id
            binding_id = _attach_preview_binding(
                session, tenant_id=harness.tenant_id, app_id=app_id, conversation_id=prior_id, agent_id=other_agent_id
            )

        rejected = harness.client.post(
            path, headers=harness.headers, json={"inputs": {}, "query": "Next preview"}, buffered=True
        )

    assert rejected.status_code == HTTPStatus.INTERNAL_SERVER_ERROR, rejected.get_json()
    assert len(agent_generator.calls) == 1
    assert agent_generator.collected_bindings == []
    with harness.sessions() as session:
        assert session.get_one(AgentDebugConversation, preview_id).conversation_id == prior_id
        assert session.get_one(Conversation, prior_id).agent_workspace_binding_id == binding_id
        assert session.get_one(AgentWorkspaceBinding, binding_id).status == AgentWorkingResourceStatus.ACTIVE
        assert set(session.scalars(select(Conversation.id).where(Conversation.app_id == app_id))) == {prior_id}


def test_agent_build_finalize_reuses_the_editors_build_conversation(
    harness: Harness, agent_generator: _AgentGenerator
) -> None:
    """Pass the editor's existing Build conversation and trace ID to finalization."""
    agent_id, app_id = harness.create_agent()
    path = f"/console/api/agent/{agent_id}"
    started = harness.client.post(
        f"{path}/chat-messages",
        headers=harness.headers,
        json={"inputs": {}, "query": "Build", "draft_type": "debug_build"},
        buffered=True,
    )
    assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
    with harness.sessions() as session:
        build = session.scalars(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)).one()
        assert build.draft_type == AgentConfigDraftType.DEBUG_BUILD
        assert (build.tenant_id, build.account_id, build.app_id) == (harness.tenant_id, harness.account_id, app_id)
        conversation_id = build.conversation_id
        name = session.get_one(Conversation, conversation_id).name

    response = harness.client.post(
        f"{path}/build-chat/finalize",
        headers={**harness.headers, "X-Trace-Id": "finalize-trace"},
        json={"query": "Client-supplied query", "draft_type": "draft"},
    )

    assert response.status_code == HTTPStatus.OK, response.get_json()
    assert response.get_json() == {"result": "success"}
    assert len(agent_generator.calls) == 1
    assert agent_generator.finalizations == [
        _AgentFinalizationCall(app_id, harness.account_id, conversation_id, "finalize-trace")
    ]
    with harness.sessions() as session:
        assert session.get_one(Conversation, conversation_id).name == name


def test_agent_build_finalize_persists_a_new_build_conversation(
    harness: Harness, agent_generator: _AgentGenerator
) -> None:
    """Persist a Build conversation for a first finalization without a preceding chat turn."""
    agent_id, app_id = harness.create_agent()
    query = select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
    with harness.sessions() as session:
        assert session.scalar(query) is None

    response = harness.client.post(
        f"/console/api/agent/{agent_id}/build-chat/finalize",
        headers=harness.headers,
        json={"query": "Client-supplied query", "draft_type": "draft"},
    )

    assert response.status_code == HTTPStatus.OK, response.get_json()
    assert response.get_json() == {"result": "success"}
    assert agent_generator.calls == []
    with harness.sessions() as session:
        build = session.scalars(query).one()
        assert build.draft_type == AgentConfigDraftType.DEBUG_BUILD
        assert (build.tenant_id, build.account_id, build.app_id) == (harness.tenant_id, harness.account_id, app_id)
        assert session.get_one(Conversation, build.conversation_id).name == "Agent Debugging Conversation"
        assert agent_generator.finalizations == [
            _AgentFinalizationCall(app_id, harness.account_id, build.conversation_id, None)
        ]


@dataclass(frozen=True, slots=True)
class _CheckedOutBuildDraft:
    agent_id: str
    path: str
    build_draft_id: str
    binding_id: str
    prior_turn: ModelRequest
    history: SessionSnapshot


def _seed_checked_out_build_draft(harness: Harness, *, config_note: str | None = None) -> _CheckedOutBuildDraft:
    agent_id, app_id = harness.create_agent()
    soul = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai", model_provider="langgenius/openai/openai", model="gpt-4o-mini"
        ),
        config_note=config_note or "",
    )
    with harness.sessions.begin() as session:
        session.add(
            AgentConfigDraft(
                tenant_id=harness.tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DRAFT,
                config_snapshot=soul,
            )
        )

    path = f"/console/api/agent/{agent_id}"
    checkout = harness.client.post(f"{path}/build-draft/checkout", headers=harness.headers, json={})
    assert checkout.status_code == HTTPStatus.OK, checkout.get_json()
    if config_note is not None:
        assert checkout.get_json()["agent_soul"]["config_note"] == config_note
    build_draft_id = checkout.get_json()["draft"]["id"]

    prior_turn = ModelRequest(parts=[UserPromptPart(content="Existing Build chat context")])
    history = SessionSnapshot(layers={"history": HistoryState(messages=[prior_turn]).model_dump(mode="json")})
    with harness.sessions.begin() as session:
        build = session.get_one(AgentConfigDraft, build_draft_id)
        workspace = AgentWorkspace(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            owner_type=AgentWorkspaceOwnerType.BUILD_DRAFT,
            owner_id=build.id,
            owner_scope_key="root",
            backend_workspace_ref="backend-workspace",
        )
        binding = AgentWorkspaceBinding(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            workspace_id=workspace.id,
            agent_id=agent_id,
            agent_config_version_id=build.id,
            agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT,
            base_home_snapshot_id=build.home_snapshot_id,
            backend_binding_ref="backend-binding",
            session_snapshot=history.model_dump_json(),
        )
        build.agent_workspace_binding_id = binding.id
        session.add_all([workspace, binding])
        binding_id = binding.id

    return _CheckedOutBuildDraft(
        agent_id=agent_id,
        path=path,
        build_draft_id=build_draft_id,
        binding_id=binding_id,
        prior_turn=prior_turn,
        history=history,
    )


@pytest.mark.usefixtures("finalization_model_bundle")
def test_agent_build_finalize_persists_draft_note_and_keeps_build_history(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the production Finalize path with a backend that writes to the checked-out Build draft."""
    initial_note = "Existing Build note"
    updated_note = "Use the checked-out Build configuration."
    seeded = _seed_checked_out_build_draft(harness, config_note=initial_note)

    class NoteWritingAgentBackend(FakeAgentBackendRunClient):
        @override
        def stream_events(
            self,
            run_id: str,
            *,
            after: str | None = None,
            timeout_seconds: float | None = None,
            should_stop: Callable[[], bool] | None = None,
        ) -> Iterator[RunEvent]:
            assert self.request is not None
            assert self.request.session_snapshot == seeded.history
            execution_context = next(
                layer for layer in self.request.composition.layers if layer.name == "execution_context"
            )
            context = DifyExecutionContextLayerConfig.model_validate(execution_context.config)
            assert context.agent_id == seeded.agent_id
            assert context.user_id == harness.account_id
            assert context.agent_config_version_id is not None
            assert context.agent_config_version_id == seeded.build_draft_id
            assert context.agent_config_version_kind == "build_draft"
            application_services().agent_apps.config_assets.update_note(
                tenant_id=context.tenant_id,
                agent_id=context.agent_id,
                user_id=context.user_id,
                config_version_id=context.agent_config_version_id,
                config_version_kind=ConfigServiceVersionKind(context.agent_config_version_kind),
                note=updated_note,
            )
            output = "FINISHED"
            terminal_history = HistoryState(
                messages=[seeded.prior_turn, ModelResponse(parts=[TextPart(content=output)])]
            )
            yield RunSucceededEvent(
                id="1-0",
                run_id=run_id,
                data=RunSucceededEventData(
                    output=output,
                    session_snapshot=SessionSnapshot(layers={"history": terminal_history.model_dump(mode="json")}),
                ),
            )

    backend = NoteWritingAgentBackend()
    monkeypatch.setattr(app_generator, "create_agent_backend_run_client", lambda **_kwargs: backend)
    finalized = harness.client.post(f"{seeded.path}/build-chat/finalize", headers=harness.headers)
    assert finalized.status_code == HTTPStatus.OK, finalized.get_json()
    assert finalized.get_json() == {"result": "success"}

    fetched = harness.client.get(f"{seeded.path}/build-draft", headers=harness.headers)
    assert fetched.status_code == HTTPStatus.OK, fetched.get_json()
    assert fetched.get_json()["draft"]["id"] == seeded.build_draft_id
    assert fetched.get_json()["agent_soul"]["config_note"] == updated_note
    with harness.sessions() as session:
        assert (
            session.get_one(AgentConfigDraft, seeded.build_draft_id).config_snapshot_dict["config_note"] == updated_note
        )
        assert (
            session.get_one(AgentWorkspaceBinding, seeded.binding_id).session_snapshot
            == seeded.history.model_dump_json()
        )
        assert session.scalars(select(Message.id)).all() == []
        assert session.scalars(select(MessageAgentThought.id)).all() == []


@pytest.mark.usefixtures("finalization_model_bundle")
def test_agent_build_finalize_relays_model_rate_limit_from_real_engine_without_persisting_messages(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the real finalization stack against a rate-limited backend and relay 429 with zero chat writes."""
    seeded = _seed_checked_out_build_draft(harness)

    class RateLimitedAgentBackend(FakeAgentBackendRunClient):
        @override
        def stream_events(
            self,
            run_id: str,
            *,
            after: str | None = None,
            timeout_seconds: float | None = None,
            should_stop: Callable[[], bool] | None = None,
        ) -> Iterator[RunEvent]:
            del after, timeout_seconds, should_stop
            yield RunFailedEvent(
                id="1-0",
                run_id=run_id,
                data=RunFailedEventData(
                    error="Provider rate limit exceeded",
                    reason="InvokeRateLimitError",
                ),
            )

    monkeypatch.setattr(app_generator, "create_agent_backend_run_client", lambda **_kwargs: RateLimitedAgentBackend())
    response = harness.client.post(
        f"{seeded.path}/build-chat/finalize",
        headers={**harness.headers, "X-Trace-Id": "finalize-rate-limit-trace"},
    )

    with harness.sessions() as session:
        build = session.scalars(
            select(AgentDebugConversation).where(AgentDebugConversation.agent_id == seeded.agent_id)
        ).one()
        conversation_id = build.conversation_id
        assert session.scalars(select(Message.id)).all() == []
        assert session.scalars(select(MessageAgentThought.id)).all() == []
        assert (
            session.get_one(AgentWorkspaceBinding, seeded.binding_id).session_snapshot
            == seeded.history.model_dump_json()
        )

    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    body = response.get_json()
    assert body["code"] == "rate_limit_error"
    assert body["status"] == HTTPStatus.TOO_MANY_REQUESTS
    assert body["message"] == "Provider rate limit exceeded"
    assert body["details"]["conversation_id"] == conversation_id
    assert body["details"]["trace_id"] == "finalize-rate-limit-trace"


def test_agent_build_finalize_relays_backend_http_error_status_code_and_details(
    harness: Harness, agent_generator: _AgentGenerator
) -> None:
    """Relay downstream backend HTTP error status, code, message, and correlation IDs."""
    agent_id, _ = harness.create_agent()
    agent_generator.finalize_error = AgentBackendHTTPError(
        "Agent backend HTTP 503: Upstream overloaded",
        status_code=503,
        detail={"code": "backend_unavailable", "message": "Upstream overloaded"},
    )

    response = harness.client.post(
        f"/console/api/agent/{agent_id}/build-chat/finalize",
        headers={**harness.headers, "X-Trace-Id": "finalize-error-trace"},
    )

    with harness.sessions() as session:
        build = session.scalars(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)).one()
        conversation_id = build.conversation_id

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    body = response.get_json()
    assert body["code"] == "backend_unavailable"
    assert body["status"] == HTTPStatus.SERVICE_UNAVAILABLE
    assert body["message"] == "Agent backend HTTP 503: Upstream overloaded"
    assert body["details"]["conversation_id"] == conversation_id
    assert body["details"]["trace_id"] == "finalize-error-trace"
    assert len(agent_generator.finalizations) == 1


def test_agent_chat_messages_preflight_relays_sse_error_before_streaming(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """Relay an immediate post-ping SSE error as a JSON HTTP error before committing text/event-stream."""
    agent_generator.custom_chunks = [
        "event: ping\n\n",
        (
            'data: {"event":"error","status":503,"code":"backend_unavailable",'
            '"message":"Upstream overloaded","conversation_id":"conv-1","message_id":"msg-1","task_id":"task-1"}\n\n'
        ),
    ]

    response = harness.client.post(
        agent_chat_target.path,
        headers={**harness.headers, "X-Trace-Id": "chat-error-trace"},
        json={"inputs": {}, "query": "Build", "draft_type": "debug_build"},
    )

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.mimetype == "application/json"
    body = response.get_json()
    assert body["code"] == "backend_unavailable"
    assert body["status"] == HTTPStatus.SERVICE_UNAVAILABLE
    assert body["message"] == "Upstream overloaded"
    assert body["details"]["conversation_id"] == "conv-1"
    assert body["details"]["message_id"] == "msg-1"
    assert body["details"]["task_id"] == "task-1"
    assert body["details"]["trace_id"] == "chat-error-trace"
    assert agent_generator.closed_streams == 1


@pytest.mark.parametrize("foreign_agent", [False, True], ids=["missing-agent", "foreign-workspace"])
def test_agent_chat_validates_payload_before_resolving_unavailable_agent(harness: Harness, foreign_agent: bool) -> None:
    """After Console admission, reject invalid chat input before resolving an unavailable Agent."""
    agent_id = harness.create_agent(tenant_id=str(uuid4()))[0] if foreign_agent else str(uuid4())
    url = f"/console/api/agent/{agent_id}/chat-messages"
    inputs: dict[str, object] = {}
    for payload, status, code in (
        ({"inputs": inputs}, HTTPStatus.BAD_REQUEST, "invalid_param"),
        ({"inputs": inputs, "query": "Hello", "response_mode": "blocking"}, HTTPStatus.BAD_REQUEST, "bad_request"),
        (
            {"inputs": inputs, "query": "Hello", "response_mode": "streaming"},
            HTTPStatus.NOT_FOUND,
            "agent_not_found_error",
        ),
    ):
        response = harness.client.post(url, headers=harness.headers, json=payload)

        assert response.status_code == status, response.get_json()
        assert response.get_json()["code"] == code


def test_agent_build_chat_reuses_build_conversation(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """Build resumes its stable editor conversation with either an omitted or supplied matching ID."""
    agent_id, app_id, path = agent_chat_target.agent_id, agent_chat_target.app_id, agent_chat_target.path
    inputs: dict[str, object] = {}
    args: dict[str, object] = {"inputs": inputs, "query": "Build", "draft_type": "debug_build"}
    started = harness.client.post(path, headers=harness.headers, json=args, buffered=True)
    assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
    with harness.sessions() as session:
        build = session.scalars(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)).one()
        assert build.draft_type == AgentConfigDraftType.DEBUG_BUILD
        assert (build.tenant_id, build.account_id, build.app_id) == (harness.tenant_id, harness.account_id, app_id)
        conversation_id = build.conversation_id
    resumed = harness.client.post(path, headers=harness.headers, json=args, buffered=True)
    explicit = harness.client.post(
        path, headers=harness.headers, json={**args, "conversation_id": conversation_id}, buffered=True
    )
    for response in (started, resumed, explicit):
        assert response.status_code == HTTPStatus.OK, response.get_data(as_text=True)
        assert response.mimetype == "text/event-stream"
        assert f'"conversation_id": "{conversation_id}"' in response.get_data(as_text=True)
    assert len(agent_generator.calls) == 3
    for call in agent_generator.calls:
        assert (call.app_id, call.account_id, call.invoke_from, call.streaming) == (
            app_id,
            harness.account_id,
            InvokeFrom.DEBUGGER,
            True,
        )
        assert call.args["draft_type"] == "debug_build"
        assert call.args["conversation_id"] == conversation_id
    with harness.sessions() as session:
        assert (
            session.scalars(
                select(AgentDebugConversation.conversation_id).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            == conversation_id
        )
        assert session.get_one(Conversation, conversation_id).name == "Generation 3"


@pytest.mark.parametrize("draft_type", [AgentConfigDraftType.DRAFT, AgentConfigDraftType.DEBUG_BUILD])
def test_agent_chat_checks_conversation_ownership_before_invoking_generation(
    harness: Harness,
    agent_chat_target: _AgentChatTarget,
    agent_generator: _AgentGenerator,
    draft_type: AgentConfigDraftType,
) -> None:
    """Both debugger entry points reject a conversation owned by a different Agent."""
    agent_id, path = agent_chat_target.agent_id, agent_chat_target.path
    other_agent_id, _ = harness.create_agent(name="Other Agent")
    inputs: dict[str, object] = {}
    args: dict[str, object] = {"inputs": inputs, "query": "Hello", "draft_type": draft_type.value}
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        for url in (path, f"/console/api/agent/{other_agent_id}/chat-messages"):
            started = harness.client.post(url, headers=harness.headers, json=args, buffered=True)
            assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
        with harness.sessions() as session:
            owned_id = session.scalars(
                select(AgentDebugConversation.conversation_id).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            foreign_id = session.scalars(
                select(AgentDebugConversation.conversation_id).where(AgentDebugConversation.agent_id == other_agent_id)
            ).one()
        for conversation_id in (foreign_id, str(uuid4())):
            response = harness.client.post(
                path, headers=harness.headers, json={**args, "conversation_id": conversation_id}
            )
            assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
            assert response.get_json()["message"].startswith("Conversation Not Exists.")
    assert len(agent_generator.calls) == 2
    assert agent_generator.collected_bindings == []
    with harness.sessions() as session:
        assert (
            session.scalars(
                select(AgentDebugConversation.conversation_id).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            == owned_id
        )
        assert session.get_one(Conversation, owned_id).name == "Generation 1"
        assert session.get_one(Conversation, foreign_id).name == "Generation 2"


def test_agent_chat_rejects_preview_without_preparing_a_conversation(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """Community preview attempts return the public policy error before creating a conversation."""
    agent_id = agent_chat_target.agent_id
    response = harness.client.post(
        agent_chat_target.path,
        headers=harness.headers,
        json={"inputs": {}, "query": "Hello"},
    )
    assert response.status_code == HTTPStatus.FORBIDDEN, response.get_json()
    assert response.get_json()["code"] == "agent_preview_unavailable"
    assert agent_generator.calls == []
    with harness.sessions() as session:
        conversation = session.scalar(
            select(AgentDebugConversation.id).where(AgentDebugConversation.agent_id == agent_id)
        )
        assert conversation is None


@pytest.mark.parametrize("draft_type", [AgentConfigDraftType.DRAFT, AgentConfigDraftType.DEBUG_BUILD])
def test_agent_chat_rejects_explicit_blocking_without_preparing_a_conversation(
    harness: Harness,
    agent_chat_target: _AgentChatTarget,
    agent_generator: _AgentGenerator,
    draft_type: AgentConfigDraftType,
) -> None:
    """Unsupported blocking mode cannot mutate the editor's Build or Preview mappings."""
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        response = harness.client.post(
            agent_chat_target.path,
            headers=harness.headers,
            json={"inputs": {}, "query": "Hello", "draft_type": draft_type.value, "response_mode": "blocking"},
        )
    assert response.status_code == HTTPStatus.BAD_REQUEST, response.get_json()
    assert response.get_json()["message"].startswith("Agent App only supports streaming response mode.")
    assert agent_generator.calls == []
    assert agent_generator.collected_bindings == []
    with harness.sessions() as session:
        assert (
            session.scalar(
                select(AgentDebugConversation.id).where(AgentDebugConversation.agent_id == agent_chat_target.agent_id)
            )
            is None
        )
        assert session.scalar(select(Conversation.id).where(Conversation.app_id == agent_chat_target.app_id)) is None


def test_agent_preview_blocking_request_preserves_conversation_and_binding(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """An unsupported blocking request must not rotate an existing Preview or retire its active Binding."""
    agent_id, app_id, path = agent_chat_target.agent_id, agent_chat_target.app_id, agent_chat_target.path
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        started = harness.client.post(
            path, headers=harness.headers, json={"inputs": {}, "query": "First preview"}, buffered=True
        )
        assert started.status_code == HTTPStatus.OK, started.get_data(as_text=True)
        with harness.sessions.begin() as session:
            preview = session.scalars(
                select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
            ).one()
            preview_id = preview.id
            conversation_id = preview.conversation_id
            binding_id = _attach_preview_binding(
                session, tenant_id=harness.tenant_id, app_id=app_id, conversation_id=conversation_id, agent_id=agent_id
            )
        rejected = harness.client.post(
            path,
            headers=harness.headers,
            json={"inputs": {}, "query": "Next preview", "response_mode": "blocking"},
        )

    assert rejected.status_code == HTTPStatus.BAD_REQUEST, rejected.get_json()
    assert rejected.get_json()["code"] == "bad_request"
    assert len(agent_generator.calls) == 1
    assert agent_generator.collected_bindings == []
    with harness.sessions() as session:
        preview = session.scalars(
            select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent_id)
        ).one()
        assert (preview.id, preview.conversation_id) == (preview_id, conversation_id)
        conversation = session.get_one(Conversation, conversation_id)
        assert conversation.agent_workspace_binding_id == binding_id
        assert conversation.name == "Generation 1"
        assert session.get_one(AgentWorkspaceBinding, binding_id).status == AgentWorkingResourceStatus.ACTIVE
        assert set(session.scalars(select(Conversation.id).where(Conversation.app_id == app_id))) == {conversation_id}


@pytest.mark.parametrize(
    ("draft_type", "has_agent", "status", "code"),
    [
        (AgentConfigDraftType.DRAFT, True, HTTPStatus.FORBIDDEN, "agent_preview_unavailable"),
        (AgentConfigDraftType.DRAFT, False, HTTPStatus.FORBIDDEN, "agent_preview_unavailable"),
        (AgentConfigDraftType.DEBUG_BUILD, False, HTTPStatus.NOT_FOUND, "agent_not_found_error"),
    ],
    ids=["preview-disabled", "preview-disabled-missing-agent", "missing-build-agent"],
)
def test_legacy_agent_chat_preserves_error_precedence_over_blocking_mode(
    harness: Harness,
    agent_generator: _AgentGenerator,
    draft_type: AgentConfigDraftType,
    has_agent: bool,
    status: HTTPStatus,
    code: str,
) -> None:
    """Preserve legacy Preview policy and backing-Agent lookup precedence over blocking-mode validation."""
    agent_id, app_id = harness.create_agent()
    if not has_agent:
        with harness.sessions.begin() as session:
            session.delete(session.get_one(Agent, agent_id))
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY):
        response = harness.client.post(
            f"/console/api/apps/{app_id}/chat-messages",
            headers=harness.headers,
            json={"inputs": {}, "query": "Hello", "draft_type": draft_type.value, "response_mode": "blocking"},
        )
    assert response.status_code == status, response.get_json()
    assert response.get_json()["code"] == code
    assert agent_generator.calls == []
    assert agent_generator.collected_bindings == []
    with harness.sessions() as session:
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None


@pytest.mark.parametrize("foreign_app", [False, True], ids=["missing-app", "foreign-workspace"])
def test_legacy_agent_chat_admission_rejects_unavailable_app_before_runtime(
    harness: Harness, agent_generator: _AgentGenerator, foreign_app: bool
) -> None:
    """Retain the App-ID route's tenant resolution before request validation and generation."""
    app_id = harness.create_agent(tenant_id=str(uuid4()))[1] if foreign_app else str(uuid4())
    path = f"/console/api/apps/{app_id}/chat-messages"
    inputs: dict[str, object] = {}
    for args in ({"inputs": inputs}, {"inputs": inputs, "query": "Hello", "draft_type": "debug_build"}):
        response = harness.client.post(path, headers=harness.headers, json=args)
        assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
        assert response.get_json()["code"] == "app_not_found"
    assert agent_generator.calls == []
    with harness.sessions() as session:
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None


def test_legacy_agent_chat_requires_a_backing_agent(harness: Harness, agent_generator: _AgentGenerator) -> None:
    """An admitted Agent-mode App without its active roster Agent cannot start a debugger conversation."""
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        session.delete(session.get_one(Agent, agent_id))
    response = harness.client.post(
        f"/console/api/apps/{app_id}/chat-messages",
        headers=harness.headers,
        json={"inputs": {}, "query": "Hello", "draft_type": "debug_build"},
    )
    assert response.status_code == HTTPStatus.NOT_FOUND, response.get_json()
    assert response.get_json()["code"] == "agent_not_found_error"
    assert agent_generator.calls == []
    with harness.sessions() as session:
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None


def test_agent_chat_requires_workspace_edit_permission(
    harness: Harness, agent_chat_target: _AgentChatTarget, agent_generator: _AgentGenerator
) -> None:
    """With RBAC off, both debugger entry points reject a non-editor before preparing a conversation."""
    with harness.sessions.begin() as session:
        membership = session.scalars(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == harness.tenant_id, TenantAccountJoin.account_id == harness.account_id
            )
        ).one()
        membership.role = TenantAccountRole.NORMAL
    response = harness.client.post(
        agent_chat_target.path,
        headers=harness.headers,
        json={"inputs": {}, "query": "Hello", "draft_type": "debug_build"},
    )
    assert response.status_code == HTTPStatus.FORBIDDEN, response.get_json()
    assert agent_generator.calls == []
    with harness.sessions() as session:
        assert session.scalar(select(AgentDebugConversation.id)) is None
        assert session.scalar(select(Conversation.id)) is None


@pytest.mark.parametrize(
    ("agent_exists", "task_owned"),
    [(True, True), (True, False), (False, True)],
    ids=["owned-task", "another-accounts-task", "missing-agent"],
)
def test_agent_chat_stop_requires_an_agent_before_setting_the_accounts_stop_flag(
    harness: Harness, agent_exists: bool, task_owned: bool
) -> None:
    """Resolve the Agent before checking task ownership and set the stop flag only for its owner."""
    agent_id = harness.create_agent()[0] if agent_exists else str(uuid4())
    task_id = "task-with-non-uuid-id"
    owner_key = f"generate_task_belong:{task_id}"
    flag_key = f"generate_task_stopped:{task_id}"
    owner_id = harness.account_id if task_owned else str(uuid4())
    redis = _StopRedis(values={owner_key: f"account-{owner_id}".encode()})
    app = harness.client.application
    with app.app_context():
        services = application_services()
    app.extensions["application_services"] = replace(services, app_tasks=AppTaskControlService(redis_client=redis))
    try:
        response = harness.client.post(
            f"/console/api/agent/{agent_id}/chat-messages/{task_id}/stop", headers=harness.headers
        )
    finally:
        app.extensions["application_services"] = services

    if agent_exists:
        assert response.status_code == HTTPStatus.OK
        assert response.get_json() == {"result": "success"}
    else:
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json()["code"] == "agent_not_found_error"
    assert redis.reads == ([owner_key] if agent_exists else [])
    if agent_exists and task_owned:
        assert redis.values[flag_key] == b"1"
        assert redis.expirations[flag_key] == 600
    else:
        assert flag_key not in redis.values


def test_agent_asr_uses_account_owned_build_configuration(harness: Harness) -> None:
    """Reject a missing Build draft and enforce that draft's ASR feature before upload handling."""
    agent_id, _ = harness.create_agent()
    path = f"/console/api/agent/{agent_id}/audio-to-text"
    missing = harness.client.post(path, headers=harness.headers, data={"draft_type": "debug_build"})
    assert missing.status_code == HTTPStatus.NOT_FOUND
    assert missing.get_json()["code"] == "agent_version_not_found_error"
    with harness.sessions.begin() as session:
        session.add(
            AgentConfigDraft(
                tenant_id=harness.tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=harness.account_id,
                draft_owner_key=harness.account_id,
                config_snapshot=AgentSoulConfig(),
            )
        )
    disabled = harness.client.post(path, headers=harness.headers, data={"draft_type": "debug_build"})
    assert disabled.status_code == HTTPStatus.BAD_REQUEST
    assert disabled.get_json()["code"] == "speech_to_text_disabled"


def test_publish_with_no_model_does_not_create_a_draft_or_enable_access(harness: Harness) -> None:
    """Reject an unpublishable Soul before making any publication writes."""
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id

    response = harness.client.post(f"/console/api/agent/{agent_id}/publish", json={}, headers=harness.headers)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "agent_model_not_configured"
    with harness.sessions() as session:
        app = session.get_one(App, app_id)
        assert not app.enable_site
        assert not app.enable_api
        assert session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id)) is None


@pytest.mark.parametrize("retired_home", [False, True], ids=["committed", "rolled-back"])
def test_publication_commits_knowledge_binding_with_the_snapshot(harness: Harness, retired_home: bool) -> None:
    """Publish through Console and roll back the flushed KnowledgeFS binding when the Home is retired."""
    agent_id, app_id = harness.create_agent()
    skill_id = str(uuid4())
    watermark: KnowledgeFSCutoverRevisionWatermark = {
        "membership_epoch": 1,
        "space_acl_epoch": 1,
        "external_access_epoch": 1,
        "content_policy_revision": 1,
    }
    now = naive_utc_now()
    with harness.sessions.begin() as session:
        session.add(
            KnowledgeFSWorkspaceCutoverLedger(
                tenant_id=harness.tenant_id,
                source_revision_watermark=watermark,
                applied_revision_watermark=watermark,
                phase=KnowledgeFSWorkspaceCutoverPhase.CUTOVER,
                freeze_at=now,
                cutover_at=now,
                product_routes_enabled=True,
                capability_v2_enabled=True,
                integrated_mode_enabled=True,
                legacy_acl_read_only=True,
            )
        )
        space = KnowledgeFSControlSpace(
            tenant_id=harness.tenant_id,
            owner_account_id=harness.account_id,
            provisioning_key=str(uuid4()),
            knowledge_space_id=str(uuid4()),
            state=KnowledgeFSControlSpaceState.ACTIVE,
        )
        home = AgentHomeSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            snapshot_ref="home",
            status=AgentWorkingResourceStatus.RETIRED if retired_home else AgentWorkingResourceStatus.ACTIVE,
        )
        session.add_all([space, home])
        session.flush()
        space_id = space.id
        soul = AgentSoulConfig.model_validate(
            {
                "model": {
                    "plugin_id": "langgenius/openai",
                    "model_provider": "langgenius/openai/openai",
                    "model": "gpt-4o",
                },
                "knowledge": {"spaces": [{"id": "docs", "name": "Docs", "control_space_id": space_id}]},
            }
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            version=1,
            home_snapshot_id=home.id,
            config_snapshot=soul,
        )
        session.add_all(
            [
                snapshot,
                KnowledgeFSAuthorizationRevision(tenant_id=harness.tenant_id, control_space_id=space_id),
                AgentSkillBinding(tenant_id=harness.tenant_id, agent_id=agent_id, skill_id=skill_id, priority=0),
            ]
        )
        snapshot_id = snapshot.id
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot_id

    staged_space_ids: list[str] = []

    def record_binding_insert(_mapper: object, _connection: object, binding: AppKnowledgeFSSpaceJoin) -> None:
        """Observe the SQL flush so a rollback assertion cannot pass if binding staging was skipped."""
        staged_space_ids.append(binding.control_space_id)

    event.listen(AppKnowledgeFSSpaceJoin, "after_insert", record_binding_insert)
    try:
        with config_overrides_context(
            KNOWLEDGE_FS_BASE_URL="https://knowledge-fs.example.test", KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=False
        ):
            response = harness.client.post(f"/console/api/agent/{agent_id}/publish", json={}, headers=harness.headers)
    finally:
        event.remove(AppKnowledgeFSSpaceJoin, "after_insert", record_binding_insert)

    assert staged_space_ids == [space_id]
    if retired_home:
        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert response.get_json() == {
            "code": "invalid_composer_config_error",
            "status": HTTPStatus.BAD_REQUEST,
            "message": "The Agent draft Home snapshot is unavailable.",
        }
    else:
        assert response.status_code == HTTPStatus.OK, response.get_json()
        assert response.get_json()["publication_kind"] == "first"
    with harness.sessions() as session:
        agent = session.get_one(Agent, agent_id)
        app = session.get_one(App, app_id)
        expected_published = not retired_home
        assert agent.active_config_is_published is expected_published
        assert agent.active_config_has_model is expected_published
        assert app.enable_site is expected_published
        assert app.enable_api is expected_published
        bindings = session.scalars(
            select(AppKnowledgeFSSpaceJoin).where(AppKnowledgeFSSpaceJoin.app_id == app_id)
        ).all()
        snapshots = session.scalars(
            select(AgentConfigSnapshot)
            .where(AgentConfigSnapshot.agent_id == agent_id)
            .order_by(AgentConfigSnapshot.version)
        ).all()
        revisions = session.scalars(select(AgentConfigRevision).where(AgentConfigRevision.agent_id == agent_id)).all()
        skill_snapshots = session.scalars(
            select(AgentSkillBindingSnapshot).where(AgentSkillBindingSnapshot.agent_id == agent_id)
        ).all()
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id))
        if retired_home:
            assert agent.active_config_snapshot_id == snapshot_id
            assert [snapshot.id for snapshot in snapshots] == [snapshot_id]
            assert bindings == []
            assert revisions == []
            assert skill_snapshots == []
            assert draft is None
        else:
            [binding] = bindings
            assert binding.control_space_id == space_id
            assert binding.join_type == KnowledgeFSAppSpaceJoinType.AGENT
            [_, published_snapshot] = snapshots
            assert agent.active_config_snapshot_id == published_snapshot.id
            assert published_snapshot.config_snapshot_dict["knowledge"]["spaces"][0]["control_space_id"] == space_id
            [revision] = revisions
            assert revision.current_snapshot_id == published_snapshot.id
            [skill_snapshot] = skill_snapshots
            assert skill_snapshot.skill_id == skill_id
            assert skill_snapshot.config_snapshot_id == published_snapshot.id
            assert draft is not None
            assert draft.base_snapshot_id == published_snapshot.id


def test_workflow_inspector_reads_snapshot_and_prepares_draft_only_for_asset_write(harness: Harness) -> None:
    """Exercise the real workflow binding lookup, snapshot fallback, and commit before file mutation."""
    with harness.sessions.begin() as session:
        app = App(
            tenant_id=harness.tenant_id,
            name="Workflow",
            mode=AppMode.WORKFLOW,
            created_by=harness.account_id,
            enable_site=False,
            enable_api=False,
        )
        session.add(app)
        session.flush()
        app_id = app.id
        session.add(
            Workflow.new(
                tenant_id=harness.tenant_id,
                app_id=app_id,
                type=WorkflowType.WORKFLOW,
                version=Workflow.VERSION_DRAFT,
                graph='{"nodes": [], "edges": []}',
                features="{}",
                created_by=harness.account_id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
        )
        upload = UploadFile(
            tenant_id=harness.tenant_id,
            storage_type=StorageType.LOCAL,
            key="uploads/asset.txt",
            name="asset.txt",
            size=5,
            extension="txt",
            mime_type="text/plain",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=harness.account_id,
            created_at=naive_utc_now(),
            used=False,
        )
        session.add(upload)
        session.flush()
        upload_id = upload.id
    node_path = f"/console/api/apps/{app_id}/workflows/draft/nodes/node-1/agent-composer"
    node = harness.client.put(
        node_path, headers=harness.headers, json={"variant": "workflow", "save_strategy": "node_job_only"}
    )
    assert node.status_code == HTTPStatus.OK, node.get_json()
    agent_id = node.get_json()["agent"]["id"]

    path = f"/console/api/apps/{app_id}/agent/config"
    manifest = harness.client.get(f"{path}/manifest?node_id=node-1", headers=harness.headers)
    assert manifest.status_code == HTTPStatus.OK, manifest.get_json()
    assert manifest.get_json()["config_version"]["kind"] == "snapshot"
    with harness.sessions() as session:
        assert session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id)) is None

    uploaded = harness.client.post(
        f"{path}/files/batch?node_id=node-1", headers=harness.headers, json={"upload_file_ids": [upload_id]}
    )
    assert uploaded.status_code == HTTPStatus.CREATED, uploaded.get_json()
    assert uploaded.get_json()["config_version"]["kind"] == "draft"
    assert uploaded.get_json()["files"][0]["file_id"] == upload_id


@pytest.mark.parametrize("stale", [False, True], ids=["current-shared-draft", "stale-inline-draft"])
def test_workflow_inspector_selects_effective_config_without_committing(harness: Harness, stale: bool) -> None:
    """GET reads the current shared draft or active snapshot and leaves the stored draft intact."""
    app_id = str(uuid4())
    with harness.sessions.begin() as session:
        workflow = make_workflow(app_id=app_id, tenant_id=harness.tenant_id, created_by=harness.account_id)
        agent = Agent(
            tenant_id=harness.tenant_id,
            name="Inline Agent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
        )
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id,
            agent_id=agent.id,
            version=2,
            config_snapshot=AgentSoulConfig(config_note="Active snapshot"),
        )
        previous_snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent.id, version=1, config_snapshot=AgentSoulConfig()
        )
        agent.active_config_snapshot_id = snapshot.id
        draft = AgentConfigDraft(
            tenant_id=harness.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            base_snapshot_id=previous_snapshot.id if stale else snapshot.id,
            config_snapshot=AgentSoulConfig(config_note="Shared draft"),
        )
        session.add_all(
            [
                make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=AppMode.WORKFLOW),
                workflow,
                agent,
                previous_snapshot,
                snapshot,
                draft,
                WorkflowAgentNodeBinding(
                    tenant_id=harness.tenant_id,
                    app_id=app_id,
                    workflow_id=workflow.id,
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="node-1",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id=agent.id,
                    current_snapshot_id=snapshot.id,
                    node_job_config=WorkflowNodeJobConfig(),
                ),
            ]
        )
        session.flush()
        agent_id, draft_id, snapshot_id = agent.id, draft.id, snapshot.id
        draft_before = (draft.base_snapshot_id, draft.config_snapshot_dict, draft.updated_at)

    commits: list[Session] = []
    observe_commit = commits.append
    event.listen(harness.sessions, "after_commit", observe_commit)
    try:
        manifest = harness.client.get(
            f"/console/api/apps/{app_id}/agent/config/manifest?node_id=node-1", headers=harness.headers
        )
    finally:
        event.remove(harness.sessions, "after_commit", observe_commit)

    assert manifest.status_code == HTTPStatus.OK, manifest.get_json()
    body = manifest.get_json()
    assert body["agent_id"] == agent_id
    assert body["config_version"]["id"] == (snapshot_id if stale else draft_id)
    assert body["config_version"]["kind"] == ("snapshot" if stale else "draft")
    assert body["note"] == ("Active snapshot" if stale else "Shared draft")
    assert not commits
    with harness.sessions() as session:
        stored_draft = session.scalars(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent_id)).one()
        assert stored_draft.id == draft_id
        draft_after = (stored_draft.base_snapshot_id, stored_draft.config_snapshot_dict, stored_draft.updated_at)
        assert draft_after == draft_before


@pytest.mark.parametrize(
    ("join_type", "base_url", "expected_status"),
    [
        (KnowledgeFSAppSpaceJoinType.AGENT, "https://knowledge-fs.example.test", KnowledgeFSAppSpaceJoinStatus.REVOKED),
        (KnowledgeFSAppSpaceJoinType.WORKFLOW, None, KnowledgeFSAppSpaceJoinStatus.ACTIVE),
    ],
    ids=["revoke-agent-binding", "skip-unconfigured-knowledge-fs"],
)
def test_publication_with_no_spaces_only_clears_agent_bindings(
    harness: Harness,
    join_type: KnowledgeFSAppSpaceJoinType,
    base_url: str | None,
    expected_status: KnowledgeFSAppSpaceJoinStatus,
) -> None:
    """Publish an empty space list and reconcile existing bindings for the Agent channel only."""
    agent_id, app_id = harness.create_agent()
    soul = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai", model_provider="langgenius/openai/openai", model="gpt-4o"
        )
    )
    with harness.sessions.begin() as session:
        space = KnowledgeFSControlSpace(
            tenant_id=harness.tenant_id,
            owner_account_id=harness.account_id,
            provisioning_key=str(uuid4()),
            knowledge_space_id=str(uuid4()),
            state=KnowledgeFSControlSpaceState.ACTIVE,
        )
        session.add(space)
        session.flush()
        binding = AppKnowledgeFSSpaceJoin(
            tenant_id=harness.tenant_id, app_id=app_id, control_space_id=space.id, join_type=join_type
        )
        session.add_all(
            [
                binding,
                KnowledgeFSAuthorizationRevision(tenant_id=harness.tenant_id, control_space_id=space.id),
                AgentConfigDraft(
                    tenant_id=harness.tenant_id,
                    agent_id=agent_id,
                    draft_type=AgentConfigDraftType.DRAFT,
                    config_snapshot=soul,
                ),
            ]
        )
        binding_id = binding.id

    with config_overrides_context(KNOWLEDGE_FS_BASE_URL=base_url, KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=False):
        response = harness.client.post(f"/console/api/agent/{agent_id}/publish", json={}, headers=harness.headers)
    assert response.status_code == HTTPStatus.OK, response.get_json()
    with harness.sessions() as session:
        assert session.get_one(AppKnowledgeFSSpaceJoin, binding_id).status is expected_status
        snapshot = session.get_one(AgentConfigSnapshot, response.get_json()["active_config_snapshot_id"])
        assert snapshot.config_snapshot_dict["knowledge"]["spaces"] == []


def test_publication_rejects_a_draft_changed_after_preparation(harness: Harness) -> None:
    """Return the public conflict error when a save completes during publication authorization."""
    agent_id, _ = harness.create_agent()
    soul = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai", model_provider="langgenius/openai/openai", model="gpt-4o"
        )
    )
    with harness.sessions.begin() as session:
        draft = AgentConfigDraft(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DRAFT,
            config_snapshot=soul,
        )
        session.add(draft)
        session.flush()
        draft_id = draft.id

    knowledge = build_agent_knowledge_authorization(
        database_client=harness.sessions, store=AgentKnowledgeRepository(session_factory=harness.sessions)
    )

    def authorize_with_concurrent_save(*, tenant_id: str, account_id: str, soul: AgentSoulConfig) -> None:
        """Commit another writer's change after the publication read and before writeback."""
        knowledge.authorize(tenant_id=tenant_id, account_id=account_id, soul=soul)
        with harness.sessions.begin() as session:
            latest = session.get_one(AgentConfigDraft, draft_id)
            updated_soul = soul.model_copy(deep=True)
            updated_soul.prompt.system_prompt = "newer edit"
            latest.config_snapshot = updated_soul

    app = harness.client.application
    with app.app_context():
        services = application_services()
    composer = AgentAppComposer(
        store=AgentAppRepository(
            session_factory=harness.sessions, stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup
        ),
        authorize_knowledge=knowledge.authorize,
        workspace_tools=list_workspace_dify_tools,
        tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(harness.sessions)),
        authorize_publication_bindings=authorize_with_concurrent_save,
    )
    app.extensions["application_services"] = replace(
        services, agent_apps=replace(services.agent_apps, composer=composer)
    )
    try:
        response = harness.client.post(f"/console/api/agent/{agent_id}/publish", json={}, headers=harness.headers)
    finally:
        app.extensions["application_services"] = services
    assert response.status_code == HTTPStatus.CONFLICT
    assert response.get_json()["code"] == "agent_version_conflict_error"
    with harness.sessions() as session:
        assert session.get_one(Agent, agent_id).active_config_snapshot_id is None
        assert (
            session.get_one(AgentConfigDraft, draft_id).config_snapshot_dict["prompt"]["system_prompt"] == "newer edit"
        )


def test_agent_copy_requires_workspace_create_even_for_source_owner(harness: Harness, rbac_domain: RBACDomain) -> None:
    """Owning the source Agent does not grant workspace permission to create an Agent."""
    agent_id, _ = harness.create_agent()
    rbac_domain.transport.response = {"allowed": False}
    with config_overrides_context(RBAC_ENABLED=True):
        result = harness.client.post(f"/console/api/agent/{agent_id}/copy", headers=harness.headers, json={})
    assert result.status_code == HTTPStatus.FORBIDDEN
    request_data = rbac_domain.transport.only_request.json
    assert request_data is not None
    assert request_data["scene"] == "agent_create"


@pytest.mark.parametrize(
    ("read_status", "expected_mode"),
    [(HTTPStatus.OK, "public"), (HTTPStatus.NOT_FOUND, "private")],
    ids=["inherit-public", "unreadable-starts-private"],
)
def test_agent_copy_inherits_enterprise_webapp_access(
    harness: Harness, read_status: HTTPStatus, expected_mode: str
) -> None:
    """Inherit a readable source mode, or start private when Enterprise cannot read the source."""
    agent_id, source_app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(snapshot)
        session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id

    reads: list[str] = []
    updates: list[dict[str, str]] = []
    modes: dict[str, str] = {}
    source_settings: dict[str, object] = (
        {"accessMode": "public"} if read_status == HTTPStatus.OK else {"message": "Missing app settings"}
    )

    class EnterpriseHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            """Serve the active license and the source or copied App's access mode."""
            request = urlsplit(self.path)
            if request.path == "/info":
                self._respond(HTTPStatus.OK, {"License": {"status": "active"}})
                return
            if request.path != "/webapp/access-mode/id":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            [app_id] = parse_qs(request.query)["appId"]
            reads.append(app_id)
            if app_id == source_app_id:
                self._respond(read_status, source_settings)
            else:
                self._respond(HTTPStatus.OK, {"accessMode": modes[app_id]})

        def do_POST(self) -> None:
            """Record the requested Web App mode and acknowledge the write."""
            if self.path != "/webapp/access-mode":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            data: dict[str, str] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            updates.append(data)
            modes[data["appId"]] = data["accessMode"]
            self._respond(HTTPStatus.OK, {"result": True})

        def _respond(self, status: HTTPStatus, payload: dict[str, object]) -> None:
            """Send an Enterprise JSON response over the test connection."""
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), EnterpriseHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        previous_url = EnterpriseRequest.base_url
        EnterpriseRequest.base_url = f"http://127.0.0.1:{server.server_port}"
        EnterpriseService.get_info.cache_clear()
        try:
            with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE):
                response = harness.client.post(f"/console/api/agent/{agent_id}/copy", headers=harness.headers, json={})
                assert response.status_code == HTTPStatus.CREATED, response.get_json()
                copied = response.get_json()
                detail = harness.client.get(f"/console/api/agent/{copied['id']}", headers=harness.headers)
        finally:
            EnterpriseService.get_info.cache_clear()
            EnterpriseRequest.base_url = previous_url
            server.shutdown()
            thread.join()

    assert detail.status_code == HTTPStatus.OK, detail.get_json()
    assert copied["access_mode"] == detail.get_json()["access_mode"] == expected_mode
    assert copied["permission_keys"]
    assert copied["permission_keys"] == detail.get_json()["permission_keys"]
    target_id = copied["app_id"]
    assert reads == [source_app_id, target_id, target_id]
    assert updates == [
        {"appId": target_id, "accessMode": "private"},
        {"appId": target_id, "accessMode": expected_mode},
    ]
