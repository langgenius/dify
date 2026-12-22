"""Database repository for externally visible app definitions."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, cast, override

from pydantic import ValidationError
from sqlalchemy import ColumnElement, String, and_, or_, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from core.app.apps.agent_app.app_feature_projection import merge_agent_app_features
from core.app.apps.agent_app.app_variable_projection import agent_app_variables_to_user_input_form
from core.app.apps.agent_app.errors import AgentAppGeneratorError, AgentAppNotPublishedError
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.agent import AgentScope, AgentStatus
from models.agent_config_entities import AgentSoulConfig
from models.enums import ApiTokenType, AppStatus
from models.model import ApiToken, App, AppMode, AppModelConfig, Site, load_annotation_reply_config
from models.resource_access_token import (
    ResourceAccessToken,
    ResourceAccessTokenRelation,
    ResourceAccessTokenResourceType,
)
from models.tools import ApiToolProvider
from models.workflow import Workflow
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.app.audio import speech_enabled, speech_settings, speech_source, workflow_speech_settings
from repositories.app.availability import available_agent_binding
from repositories.installed_app_repository import find_installed_target
from repositories.web_passport_repository import find_web_audio_app
from services.app.audio.contracts import (
    AudioAppRef,
    InstalledAudioAppRef,
    ServiceApiAudioAppRef,
    SpeechSettings,
    SpeechSource,
    WebAudioAppRef,
)
from services.app_definition_query_service import (
    AppDefinitionQuery,
    AppDefinitionSummary,
    AppDefinitionUnavailableError,
    AppParameterConfig,
    AppRuntimeIdentity,
    AppSiteConfiguration,
    AppToolIconSource,
    ServiceApiAppRecord,
    WebAppParameterConfig,
)
from services.auth.api_key_contracts import ServiceApiCredential
from services.entities.message_entities import MessageActor
from services.errors.app import IsDraftWorkflowError, WorkflowNotFoundError
from services.web_app_runtime_query_service import WebAppRuntimeRecord
from services.workflow.entities import TriggerWorkflowSnapshot
from services.workflow.tool_credentials import requires_end_user_connections
from services.workflow_test_credentials import BuilderScope, BuilderTestMembership


def map_site_configuration(site: Site) -> AppSiteConfiguration:
    return AppSiteConfiguration(
        title=site.title,
        chat_color_theme=site.chat_color_theme,
        chat_color_theme_inverted=site.chat_color_theme_inverted,
        icon_type=site.icon_type.value if site.icon_type is not None else None,
        icon=site.icon,
        icon_background=site.icon_background,
        description=site.description,
        copyright=site.copyright,
        privacy_policy=site.privacy_policy,
        input_placeholder=site.input_placeholder,
        custom_disclaimer=site.custom_disclaimer,
        default_language=site.default_language,
        prompt_public=site.prompt_public,
        show_workflow_steps=site.show_workflow_steps,
        use_icon_as_answer_icon=site.use_icon_as_answer_icon,
    )


def load_app_model_config(app: App, *, session: Session) -> AppModelConfig | None:
    if not app.app_model_config_id:
        return None
    return session.scalar(
        select(AppModelConfig).where(AppModelConfig.id == app.app_model_config_id, AppModelConfig.app_id == app.id)
    )


def load_published_workflow(app: App, *, session: Session) -> Workflow | None:
    """Read only the owner's selected publication, rejecting stale or draft pointers."""
    if not app.workflow_id:
        return None
    return session.scalar(
        select(Workflow).where(
            Workflow.id == app.workflow_id,
            Workflow.tenant_id == app.tenant_id,
            Workflow.app_id == app.id,
            Workflow.version != Workflow.VERSION_DRAFT,
        )
    )


def load_app_parameter_config(app: App, *, session: Session) -> AppParameterConfig | None:
    """Materialize the app's own selected config within the caller-owned Session."""
    if app.mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
        workflow = load_published_workflow(app, session=session)
        if workflow is None:
            return None
        return AppParameterConfig(
            features_dict=workflow.features_dict,
            user_input_form=workflow.user_input_form(to_old_structure=True),
        )

    app_model_config = load_app_model_config(app, session=session)
    if app_model_config is None:
        return None
    features_dict = app_model_config.to_dict(annotation_reply=load_annotation_reply_config(session, app.id))
    return AppParameterConfig(
        features_dict=features_dict,
        user_input_form=cast(list[dict[str, Any]], features_dict.get("user_input_form", [])),
    )


def _public_agent_soul(app: App, *, session: Session) -> AgentSoulConfig | None:
    """Only an unbound historical Agent App can fall back without a publication."""
    agent = app.agent_app_binding_with_session(session=session, include_archived=True)
    if agent is None:
        return None
    if agent.status != AgentStatus.ACTIVE or agent.scope != AgentScope.ROSTER:
        raise AgentAppNotPublishedError("Agent is unavailable")
    if not agent_has_workflow_callable_active_snapshot(session=session, agent=agent):
        raise AgentAppNotPublishedError("Agent has not been published")

    snapshot = find_agent_snapshot(
        session=session, tenant_id=app.tenant_id, agent_id=agent.id, version_id=agent.active_config_snapshot_id
    )
    if snapshot is None:
        raise AgentAppGeneratorError("Agent published version not found")

    return AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)


def _get_public_agent_parameter_config(app: App, *, session: Session) -> AppParameterConfig:
    agent_soul = _public_agent_soul(app, session=session)
    if agent_soul is None:
        raise AgentAppGeneratorError("Agent App has no bound Agent")
    app_model_config = load_app_model_config(app, session=session)
    annotation_reply = load_annotation_reply_config(session, app.id) if app_model_config else None
    return AppParameterConfig(
        features_dict=merge_agent_app_features(
            agent_soul=agent_soul,
            app_model_config=app_model_config,
            annotation_reply=annotation_reply,
        ),
        user_input_form=agent_app_variables_to_user_input_form(agent_soul.app_variables),
    )


def _app_token_binding(credential: ServiceApiCredential) -> ColumnElement[bool]:
    """Correlate the original key with the exact App read by this statement, without recording another use."""
    if credential.is_resource_token:
        return (
            select(ResourceAccessToken.id)
            .join(ResourceAccessTokenRelation, ResourceAccessTokenRelation.token_id == ResourceAccessToken.id)
            .where(
                ResourceAccessToken.id == credential.token_id,
                ResourceAccessToken.tenant_id == App.tenant_id,
                ResourceAccessTokenRelation.resource_type == ResourceAccessTokenResourceType.APP,
                ResourceAccessTokenRelation.app_id == App.id,
            )
            .correlate(App)
            .exists()
        )
    return (
        select(ApiToken.id)
        .where(
            ApiToken.id == credential.token_id,
            ApiToken.type == ApiTokenType.APP,
            ApiToken.app_id == App.id,
            or_(ApiToken.tenant_id.is_(None), ApiToken.tenant_id == App.tenant_id),
        )
        .correlate(App)
        .exists()
    )


def _service_api_audio_app(session: Session, ref: ServiceApiAudioAppRef) -> App | None:
    return session.scalar(
        select(App)
        .join(Tenant, Tenant.id == App.tenant_id)
        .where(
            App.id == ref.app_id,
            App.enable_api.is_(True),
            sql_cast(App.status, String) == "normal",
            available_agent_binding(),
            Tenant.status == TenantStatus.NORMAL,
            _app_token_binding(ref.credential),
            or_(App.mode.not_in([AppMode.WORKFLOW, AppMode.ADVANCED_CHAT]), App.workflow_id == ref.workflow_id),
        )
    )


def require_published_app(session: Session, ref: AudioAppRef) -> App:
    """Each surface resolves its original grant and target together before reading the selected settings."""
    if isinstance(ref, WebAudioAppRef):
        app = find_web_audio_app(session, ref)
    elif isinstance(ref, InstalledAudioAppRef):
        app = find_installed_target(
            session,
            account_id=ref.account_id,
            installation_id=ref.installation_id,
            tenant_id=ref.installing_tenant_id,
            app_id=ref.app_id,
        )
    elif isinstance(ref, ServiceApiAudioAppRef):
        app = _service_api_audio_app(session, ref)
    else:
        # Filter historical statuses before the ORM tries to decode the enum.
        app = session.scalar(
            select(App).where(
                App.id == ref.app_id,
                App.tenant_id == ref.tenant_id,
                App.status == AppStatus.NORMAL,
                available_agent_binding(),
            )
        )
    if app is None or app.tenant_id != ref.tenant_id or app.mode != ref.app_mode:
        raise AppDefinitionUnavailableError("The admitted App is no longer available.")
    return app


def _published_audio_soul(session: Session, app: App) -> AgentSoulConfig | None:
    if app.mode != AppMode.AGENT:
        return None
    try:
        return _public_agent_soul(app, session=session)
    except (AgentAppGeneratorError, ValidationError):
        raise AppDefinitionUnavailableError("Agent publication unavailable") from None


def audio_asr_enabled(session: Session, app: App, *, soul: AgentSoulConfig | None) -> bool:
    """Read published STT for a scoped App, giving an explicit Soul setting precedence."""
    if soul is not None and soul.app_features.speech_to_text is not None:
        return soul.app_features.speech_to_text.enabled
    if app.mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
        workflow = load_published_workflow(app, session=session)
        return workflow is not None and speech_enabled(workflow.features_dict.get("speech_to_text"))
    config = load_app_model_config(app, session=session)
    return config is not None and speech_enabled(config.speech_to_text_dict)


def _published_speech_settings(session: Session, app: App) -> SpeechSettings:
    if app.mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
        return workflow_speech_settings(load_published_workflow(app, session=session))
    soul = _published_audio_soul(session, app)
    if soul is not None and (feature := soul.app_features.text_to_speech) is not None:
        return SpeechSettings(enabled=feature.enabled, voice=feature.voice)
    config = load_app_model_config(app, session=session)
    settings = config.text_to_speech_dict if config else {}
    return speech_settings(settings)


class AppDefinitionQueryRepository(AppDefinitionQuery):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_published_asr(self, app: AudioAppRef) -> bool:
        """Load published STT for an admitted App in a short read."""
        with self._session_factory() as session:
            published = require_published_app(session, app)
            return audio_asr_enabled(session, published, soul=_published_audio_soul(session, published))

    def get_published_tts_source(self, app: AudioAppRef, actor: MessageActor, message_id: str | None) -> SpeechSource:
        """Load published settings and the owned answer for the previously admitted App."""
        with self._session_factory() as session:
            published = require_published_app(session, app)
            source = speech_source(session, app=published, actor=actor, message_id=message_id)
            return replace(source, settings=_published_speech_settings(session, published))

    def get_test_draft_graph(self, scope: BuilderScope) -> Mapping[str, Any] | None:
        with self._session_factory() as session:
            workflow = session.scalar(
                select(Workflow)
                .join(App, App.id == Workflow.app_id)
                .where(
                    Workflow.tenant_id == scope.tenant_id,
                    Workflow.app_id == scope.app_id,
                    Workflow.version == Workflow.VERSION_DRAFT,
                    App.tenant_id == scope.tenant_id,
                    App.mode.in_([AppMode.WORKFLOW, AppMode.ADVANCED_CHAT]),
                )
            )
            return workflow.graph_dict if workflow is not None else None

    def get_test_membership(self, scope: BuilderScope) -> BuilderTestMembership | None:
        with self._session_factory() as session:
            row = session.execute(
                select(App.created_by, TenantAccountJoin.role)
                .select_from(App)
                .join(TenantAccountJoin, TenantAccountJoin.tenant_id == App.tenant_id)
                .join(Account, Account.id == TenantAccountJoin.account_id)
                .where(
                    App.id == scope.app_id,
                    App.tenant_id == scope.tenant_id,
                    Account.id == scope.account_id,
                    Account.status == AccountStatus.ACTIVE,
                )
            ).one_or_none()
            if row is None:
                return None
            owner_id, role = row
            return BuilderTestMembership(owner_id, role.value)

    def get_trigger_workflow(self, *, tenant_id: str, app_id: str, workflow_id: str | None) -> TriggerWorkflowSnapshot:
        with self._session_factory() as session:
            app = session.scalar(
                select(App).where(App.id == app_id, App.tenant_id == tenant_id, App.status == AppStatus.NORMAL)
            )
            if app is None:
                raise WorkflowNotFoundError(f"App not found: {app_id}")
            selected_id = workflow_id or app.workflow_id
            workflow = (
                session.scalar(
                    select(Workflow).where(
                        Workflow.id == selected_id, Workflow.app_id == app_id, Workflow.tenant_id == tenant_id
                    )
                )
                if selected_id
                else None
            )
            if workflow is None:
                if workflow_id:
                    raise WorkflowNotFoundError(f"Published workflow not found: {workflow_id}")
                raise WorkflowNotFoundError(f"No published workflow found for app: {app_id}")
            if workflow_id and workflow.version == Workflow.VERSION_DRAFT:
                raise IsDraftWorkflowError(
                    f"Cannot use draft workflow version. Workflow ID: {workflow_id}. "
                    "Please use a published workflow version or leave workflow_id empty."
                )
            return self._trigger_workflow_snapshot(workflow)

    def get_published_trigger_workflows(
        self, *, tenant_id: str, app_ids: Sequence[str]
    ) -> Mapping[str, TriggerWorkflowSnapshot]:
        if not app_ids:
            return {}
        with self._session_factory() as session:
            workflows = session.scalars(
                select(Workflow)
                .join(App, App.workflow_id == Workflow.id)
                .where(
                    App.id.in_(app_ids),
                    App.tenant_id == tenant_id,
                    App.status == AppStatus.NORMAL,
                    Workflow.app_id == App.id,
                    Workflow.tenant_id == App.tenant_id,
                    Workflow.version != Workflow.VERSION_DRAFT,
                )
            ).all()
            return {workflow.app_id: self._trigger_workflow_snapshot(workflow) for workflow in workflows}

    @staticmethod
    def _trigger_workflow_snapshot(workflow: Workflow) -> TriggerWorkflowSnapshot:
        return TriggerWorkflowSnapshot(
            id=workflow.id,
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
            type=workflow.type,
            version=workflow.version,
            graph=workflow.graph,
        )

    @override
    def get_service_api_record(
        self,
        app_id: str,
        *,
        tenant_id: str | None = None,
        for_end_user: bool = False,
        credential: ServiceApiCredential | None = None,
    ) -> ServiceApiAppRecord | None:
        with self._session_factory() as session:
            statement = (
                # Let admission reject abnormal historical statuses with a domain
                # error instead of failing enum deserialization before policy runs.
                select(App.id, App.tenant_id, App.mode, sql_cast(App.status, String), App.enable_api, Tenant.status)
                .outerjoin(Tenant, Tenant.id == App.tenant_id)
                .where(App.id == app_id, available_agent_binding())
            )
            if tenant_id is not None:
                statement = statement.where(App.tenant_id == tenant_id)
            # Read lifecycle and the selected publication in one statement, even
            # under READ COMMITTED. App-only requests never need the graph.
            if credential is not None:
                statement = statement.where(_app_token_binding(credential))
            workflow_id = workflow_graph = None
            if for_end_user:
                scoped = statement.add_columns(Workflow.id, Workflow.graph).outerjoin(
                    Workflow,
                    and_(
                        App.mode.in_([AppMode.WORKFLOW, AppMode.ADVANCED_CHAT]),
                        Workflow.id == App.workflow_id,
                        Workflow.tenant_id == App.tenant_id,
                        Workflow.app_id == App.id,
                        Workflow.version != Workflow.VERSION_DRAFT,
                    ),
                )
                result = session.execute(scoped).one_or_none()
                if result is None:
                    return None
                resolved_id, tenant_id, mode, status, enable_api, tenant_status, workflow_id, workflow_graph = result
            else:
                row = session.execute(statement).one_or_none()
                if row is None:
                    return None
                resolved_id, tenant_id, mode, status, enable_api, tenant_status = row
            return ServiceApiAppRecord(
                app_id=resolved_id,
                tenant_id=tenant_id,
                mode=mode.value,
                status=status,
                enable_api=enable_api,
                tenant_status=tenant_status.value if tenant_status is not None else None,
                workflow_id=workflow_id,
                workflow_graph=workflow_graph,
            )

    @override
    def get_service_api_owner_id(self, tenant_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(
                select(Account.id)
                .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    Tenant.id == tenant_id,
                    Tenant.status == TenantStatus.NORMAL,
                    TenantAccountJoin.role == TenantAccountRole.OWNER,
                )
                .limit(1)
            )

    def get_runtime_identity(self, app_id: str) -> AppRuntimeIdentity | None:
        """Read the app's owner and mode without applying public admission policy.

        Return None when the app is missing. The caller can distinguish a
        foreign tenant from absence and apply its own runtime policy.
        """
        with self._session_factory() as session:
            row = session.execute(select(App.tenant_id, App.mode).where(App.id == app_id)).one_or_none()
            if row is None:
                return None
            tenant_id, mode = row
            return AppRuntimeIdentity(tenant_id=tenant_id, mode=mode.value)

    @override
    def get_mode(self, app_id: str) -> str | None:
        with self._session_factory() as session:
            mode = session.scalar(select(App.mode).where(App.id == app_id).limit(1))
            return mode.value if mode is not None else None

    @override
    def get_published_parameter_config(
        self,
        app_id: str,
        *,
        public_runtime: bool = False,
    ) -> AppParameterConfig | None:
        with self._session_factory() as session:
            app = session.get(App, app_id)
            if app is None:
                return None

            if public_runtime and app.mode == AppMode.AGENT:
                return _get_public_agent_parameter_config(app, session=session)

            return load_app_parameter_config(app, session=session)

    @override
    def get_web_parameter_config(self, app_id: str, tenant_id: str) -> WebAppParameterConfig | None:
        with self._session_factory() as session:
            record = session.execute(
                select(App, Site.default_language)
                .outerjoin(Site, Site.app_id == App.id)
                .where(App.id == app_id, App.tenant_id == tenant_id)
                .limit(1)
            ).one_or_none()
            if record is None:
                return None
            app, default_language = record
            if app.mode in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}:
                workflow = load_published_workflow(app, session=session)
                if workflow is None:
                    return None
                return WebAppParameterConfig(
                    default_language=default_language or "en-US",
                    parameters=AppParameterConfig(
                        features_dict=workflow.features_dict,
                        user_input_form=workflow.user_input_form(to_old_structure=True),
                    ),
                    workflow_id=workflow.id,
                    requires_end_user_connections=requires_end_user_connections(workflow.graph_dict),
                    graph=workflow.graph_dict,
                )
            config = (
                _get_public_agent_parameter_config(app, session=session)
                if app.mode == AppMode.AGENT
                else load_app_parameter_config(app, session=session)
            )
            if config is None:
                return None
            return WebAppParameterConfig(
                parameters=config,
                default_language=default_language or "en-US",
                workflow_id=None,
                requires_end_user_connections=False,
                graph=None,
            )

    @override
    def get_tool_icon_sources(self, app_id: str) -> tuple[AppToolIconSource, ...] | None:
        with self._session_factory() as session:
            app = session.get(App, app_id)
            if app is None:
                return None

            records: list[AppToolIconSource] = []
            for tool in self._get_tools(session, app):
                if len(tool) < 4:
                    continue

                provider_type = str(tool.get("provider_type", ""))
                provider_id = str(tool.get("provider_id", ""))
                tool_name = str(tool.get("tool_name", ""))
                provider_icon: str | None = None
                if provider_type == "api":
                    try:
                        provider = session.get(ApiToolProvider, provider_id)
                        provider_icon = provider.icon if provider is not None else None
                    except Exception:
                        # Preserve the legacy response fallback when a provider cannot be loaded.
                        provider_icon = None

                records.append(
                    AppToolIconSource(
                        provider_type=provider_type,
                        provider_id=provider_id,
                        tool_name=tool_name,
                        provider_icon=provider_icon,
                    )
                )

            return tuple(records)

    @override
    def get_summary(self, app_id: str) -> AppDefinitionSummary | None:
        with self._session_factory() as session:
            app = session.get(App, app_id)
            if app is None:
                return None

            return AppDefinitionSummary(
                name=app.name,
                description=app.description,
                tags=tuple(tag.name for tag in app.tags_with_session(session=session)),
                mode=app.mode.value,
                author_name=app.author_name_with_session(session=session),
            )

    @override
    def get_site_configuration(self, app_id: str) -> AppSiteConfiguration | None:
        with self._session_factory() as session:
            site = session.scalar(select(Site).where(Site.app_id == app_id).limit(1))
            if site is None:
                return None

            return map_site_configuration(site)

    def get_runtime_record(self, app_id: str) -> WebAppRuntimeRecord | None:
        with self._session_factory() as session:
            app = session.get(App, app_id)
            if app is None:
                return None

            site = session.scalar(select(Site).where(Site.app_id == app_id).limit(1))
            if site is None:
                return None

            tenant = session.get(Tenant, app.tenant_id)
            if tenant is None:
                return None

            app_id = app.id
            tenant_id = app.tenant_id
            enable_site = app.enable_site
            site_configuration = map_site_configuration(site)
            plan = tenant.plan
            tenant_status = tenant.status.value
            tenant_custom_config_json = tenant.custom_config
            mode = AppMode.value_of(app.mode).value
            if tenant.status != TenantStatus.ARCHIVE:
                mode = AppMode.value_of(app.mode_compatible_with_agent_with_session(session=session)).value
            return WebAppRuntimeRecord(
                app_id=app_id,
                tenant_id=tenant_id,
                mode=mode,
                enable_site=enable_site,
                site=site_configuration,
                plan=plan,
                tenant_status=tenant_status,
                tenant_custom_config_json=tenant_custom_config_json,
            )

    @staticmethod
    def _get_tools(session: Session, app: App) -> list[dict[str, Any]]:
        if app.mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
            workflow = session.get(Workflow, app.workflow_id) if app.workflow_id else None
            if workflow is None:
                return []

            tools: list[dict[str, Any]] = []
            nodes = cast(list[dict[str, Any]], workflow.graph_dict.get("nodes", []))
            for node in nodes:
                node_data = node.get("data", {})
                if node_data.get("type") == "tool":
                    tools.append(
                        {
                            "provider_type": node_data.get("provider_type"),
                            "provider_id": node_data.get("provider_id"),
                            "tool_name": node_data.get("tool_name"),
                            "tool_parameters": {},
                        }
                    )
            return tools

        app_model_config = session.get(AppModelConfig, app.app_model_config_id) if app.app_model_config_id else None
        if app_model_config is None:
            return []
        return cast(list[dict[str, Any]], app_model_config.agent_mode_dict.get("tools", []))
