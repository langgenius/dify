"""Agent App persistence, reusing the roster's canonical app and reference queries."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from constants.resource_access_token import ResourceAccessTokenResourceType
from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from core.agent.workspace import AgentWorkspaceBindingGenerationMismatchError, WorkspaceOwnerScope
from domain.app_quota import UNLIMITED_APP_QUOTA, AppQuotaAllowance
from events.app_event import app_model_config_was_updated
from libs.agent_prompt_tokens import agent_mention_tokens
from libs.datetime_utils import naive_utc_now
from libs.uuid_utils import canonical_uuid_strings
from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentHomeSnapshot,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentCallCandidateKind, AgentSoulConfig
from models.agent_soul_state import agent_soul_has_model, build_initial_agent_soul
from models.enums import ApiTokenType, AppStatus
from models.model import (
    ApiToken,
    App,
    AppMode,
    AppModelConfig,
    AppModelConfigDict,
    Conversation,
    IconType,
    UploadFile,
)
from models.workflow import Workflow
from repositories.agent.agent_app_composer_queries import (
    composer_snapshot,
    publication_source,
    read_composer_dataset_labels,
    read_composer_state,
    require_composer_agent,
)
from repositories.agent.agent_app_queries import (
    app_backed_agent_filter,
    find_roster_agent_app_id,
    get_roster_agent_app,
)
from repositories.agent.agent_app_references import load_calling_apps
from repositories.agent.agent_debug_conversations import (
    count_agent_debug_conversation_messages,
    create_agent_debug_conversation,
    get_or_create_agent_debug_conversation,
)
from repositories.agent.agent_drafts import (
    agent_soul_matches_active_config,
    create_composer_snapshot,
    find_agent_snapshot,
    get_or_create_agent_draft,
    save_agent_draft,
)
from repositories.agent.agent_package_resources import load_package_soul_facts
from repositories.agent.agent_roster_queries import (
    find_agent_draft,
    load_published_workflows_by_agent_id,
    load_reference_counts_by_agent_id,
    project_agent_draft_summary,
    project_referencing_workflow,
    unique_roster_name,
)
from repositories.agent.agent_runtime_app import (
    create_backing_agent_for_app,
    ensure_workflow_agent_backing_app,
    find_existing_agent_runtime_app,
    resolve_agent_runtime_app,
)
from repositories.agent.agent_skill_bindings import copy_agent_bindings, publish_agent_bindings
from repositories.agent.agent_workspace_repository import (
    AgentWorkspaceRepository,
    has_owned_home_snapshot,
    validate_binding_generation,
)
from repositories.agent.composer_candidate_repository import (
    add_call_candidate,
    advance_composer_revision,
    agent_composer_scope,
    check_composer_revision,
    load_candidate_receipt,
    merge_composer_call_agents,
    record_candidate_receipt,
)
from repositories.agent.console_visibility import find_console_agent, read_console_agent_projection
from repositories.agent_call_publication import require_valid_call_agents
from repositories.app.audio import speech_enabled, speech_source
from repositories.app.availability import find_disabled_workflow_tool_provider_ids
from repositories.app.console_repository import (
    ConsoleAppRepository,
    StageTargetEvaluationCleanup,
    console_app_actor,
)
from repositories.app.console_visibility import find_console_app
from repositories.app.response import app_record
from repositories.app_definition_query_repository import load_app_model_config
from repositories.app_quota_repository import create_app_record, lock_tenant_app_quota
from repositories.file.upload_file_repository import (
    lock_added_upload_file_references,
    lock_and_validate_owned_upload_files_in_session,
)
from repositories.knowledge_fs_app_bindings import StageAgentPublicationBindings
from repositories.resource_access_token_repository import ResourceAccessTokenCleanupRepository
from repositories.tag_repository import TagRepository
from services.agent.agent_app_contracts import (
    AgentApiAccess,
    AgentApiAccessChange,
    AgentAppAccessNotReadyError,
    AgentAppCopied,
    AgentAppCopy,
    AgentAppDetail,
    AgentAppListItem,
    AgentAppListPage,
    AgentAppNameConflictError,
    AgentAppNotFoundError,
    AgentAppReference,
    AgentReferencingWorkflow,
)
from services.agent.agent_config_contracts import (
    AgentConfigNodeUnboundError,
    AgentConfigRuntimeMissingError,
    AgentConfigSelection,
    AgentConfigVersionMissingError,
    AgentConfigWorkflowMissingError,
)
from services.agent.agent_config_contracts import (
    AgentConfigVersionKind as ConfigSelectionKind,
)
from services.agent.app_composer_store import (
    AgentComposerAgentMissingError,
    AgentComposerCandidateSource,
    AgentComposerSnapshotMissingError,
    AgentComposerState,
    AgentPublication,
    AgentPublicationChangedError,
    AgentPublicationHomeUnavailableError,
    AgentPublicationKind,
    AgentPublicationSource,
)
from services.agent.build_session_store import (
    AgentBuildAgentNotFoundError,
    AgentBuildApplied,
    AgentBuildApplyChangedError,
    AgentBuildApplyRolledBackError,
    AgentBuildApplySource,
    AgentBuildBaseUnavailableError,
    AgentBuildBindingUnavailableError,
    AgentBuildCheckout,
    AgentBuildDraft,
    AgentBuildDraftNotFoundError,
    AgentBuildHomeSnapshot,
    AgentBuildInvalidConfigError,
    AgentBuildRefresh,
    AgentBuildSandbox,
)
from services.agent.dsl_entities import AgentPackageMetadata
from services.agent.package_store import PackageSoulFacts
from services.agent_call_publication import CallAgentCheckSource
from services.app.audio.contracts import AudioAppRef, SpeechSource
from services.app_creation_records import create_installed_app_record, create_site_record
from services.entities.app_entities import (
    AppCreationSettings,
    AppDeletion,
    AppListParams,
    AppRecord,
    CreateAppParams,
    UpdateAppParams,
)
from services.entities.message_entities import MessageAccount
from services.entities.site_dsl import SiteDsl, apply_site_dsl
from services.errors.app_model_config import AppModelConfigBrokenError
from services.icon_configuration import DEFAULT_ICON, DEFAULT_ICON_BACKGROUND, DEFAULT_ICON_TYPE, is_valid_image_icon


class AgentAppRepository:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        stage_evaluation_cleanup: StageTargetEvaluationCleanup,
        stage_publication_bindings: StageAgentPublicationBindings | None = None,
    ) -> None:
        """Bind the session factory and the transaction participants for deletion and publication."""
        self._session_factory = session_factory
        self._stage_evaluation_cleanup = stage_evaluation_cleanup
        self._stage_publication_bindings = stage_publication_bindings

    def create_agent_app(
        self,
        context: RequestContext,
        params: CreateAppParams,
        settings: AppCreationSettings,
        *,
        default_model: tuple[str, str] | None,
        quota: AppQuotaAllowance = UNLIMITED_APP_QUOTA,
    ) -> AppRecord:
        """Commit an Agent App and its backing Agent, snapshot, and Build conversation together.

        The caller supplies prepared settings and a resolved default model. None
        seeds an empty Soul. A roster name conflict rolls back all inserted rows.
        """
        if params.mode != AppMode.AGENT:
            raise ValueError("Agent App creation requires agent mode")

        tenant_id = context.active_workspace_id
        initial_soul = build_initial_agent_soul(tenant_id, default_model)
        with self._session_factory.begin() as session:
            account = console_app_actor(session, context)
            app = ConsoleAppRepository.insert_app_record(
                tenant_id, params, account, settings, session=session, quota=quota
            )
            try:
                agent = create_backing_agent_for_app(
                    session,
                    tenant_id=tenant_id,
                    account_id=context.account_id,
                    app_id=app.id,
                    name=params.name,
                    description=params.description or "",
                    role=params.agent_role,
                    icon_type=AgentIconType(params.icon_type) if params.icon_type else None,
                    icon=params.icon,
                    icon_background=params.icon_background,
                    initial_soul=initial_soul,
                    quota=quota,
                )
            except IntegrityError as exc:
                raise AgentAppNameConflictError from exc
            return app_record(app, session=session, projection="detail-with-site", bound_agent_id=agent.id)

    def is_valid_image_icon(self, *, tenant_id: str, icon_type: str | None, icon: str | None) -> bool:
        """Validate an optional imported image against tenant-owned upload records without mutation."""
        with self._session_factory() as session:
            return is_valid_image_icon(session=session, tenant_id=tenant_id, icon_type=icon_type, icon=icon)

    def load_package_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Load tenant-scoped reference facts for the supplied Soul and close the read session."""
        with self._session_factory() as session:
            return load_package_soul_facts(session, tenant_id=tenant_id, soul=soul)

    def persist_import(
        self,
        *,
        tenant_id: str,
        account_id: str,
        interface_language: str | None,
        metadata: AgentPackageMetadata,
        soul: AgentSoulConfig,
        allow_premium_site_settings: bool,
        app_metadata: AgentPackageMetadata,
        site_data: SiteDsl | None,
        quota: AppQuotaAllowance,
    ) -> tuple[str, str]:
        """Persist the localized, validated package as a private Roster Agent App.

        Its file records are already committed in the destination workspace.
        Name selection, reference validation and all aggregate writes run within
        one transaction. None for site data preserves the default Site. A
        concurrent duplicate roster name is a conflict; other failures propagate
        and leave the App and associated records uncommitted.
        """
        try:
            with self._session_factory.begin() as session:
                name = unique_roster_name(session, tenant_id=tenant_id, requested=metadata.name)
                resolved_icon_type = DEFAULT_ICON_TYPE
                resolved_icon = DEFAULT_ICON
                resolved_icon_background = DEFAULT_ICON_BACKGROUND
                if app_metadata.icon_type in {item.value for item in IconType} and is_valid_image_icon(
                    session=session, tenant_id=tenant_id, icon_type=app_metadata.icon_type, icon=app_metadata.icon
                ):
                    resolved_icon_type = IconType(app_metadata.icon_type)
                    resolved_icon = app_metadata.icon or DEFAULT_ICON
                    resolved_icon_background = app_metadata.icon_background or DEFAULT_ICON_BACKGROUND
                app = create_app_record(
                    session,
                    tenant_id=tenant_id,
                    name=name,
                    description=metadata.description,
                    mode=AppMode.AGENT,
                    enable_site=False,
                    enable_api=False,
                    icon_type=resolved_icon_type,
                    icon=resolved_icon,
                    icon_background=resolved_icon_background,
                    api_rph=0,
                    api_rpm=0,
                    max_active_requests=None,
                    created_by=account_id,
                    maintainer=account_id,
                    updated_by=account_id,
                    quota=quota,
                )

                app_model_config = AppModelConfig(app_id=app.id, created_by=account_id, updated_by=account_id)
                session.add(app_model_config)
                app.app_model_config_id = app_model_config.id

                agent = create_backing_agent_for_app(
                    session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    app_id=app.id,
                    name=name,
                    description=metadata.description,
                    role=metadata.role,
                    icon_type=AgentIconType(app.icon_type) if app.icon_type is not None else None,
                    icon=app.icon,
                    icon_background=app.icon_background,
                    source=AgentSource.IMPORTED,
                    initial_soul=soul,
                    quota=quota,
                    revision_operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
                )
                if metadata.icon_type in {item.value for item in AgentIconType} and is_valid_image_icon(
                    session=session, tenant_id=tenant_id, icon_type=metadata.icon_type, icon=metadata.icon
                ):
                    if metadata.icon and metadata.icon != agent.icon:
                        lock_and_validate_owned_upload_files_in_session(
                            session,
                            tenant_id=tenant_id,
                            upload_file_ids=(metadata.icon,),
                        )
                    agent.icon_type = AgentIconType(metadata.icon_type)
                    agent.icon = metadata.icon
                    agent.icon_background = metadata.icon_background
                snapshot = session.get(AgentConfigSnapshot, agent.active_config_snapshot_id)
                if snapshot is None:
                    raise RuntimeError("Imported Agent snapshot was not created")
                session.add(
                    AgentConfigDraft(
                        tenant_id=tenant_id,
                        agent_id=agent.id,
                        draft_type=AgentConfigDraftType.DRAFT,
                        account_id=None,
                        draft_owner_key="",
                        base_snapshot_id=snapshot.id,
                        home_snapshot_id=snapshot.home_snapshot_id,
                        config_snapshot=soul,
                        created_by=account_id,
                        updated_by=account_id,
                    )
                )
                agent.active_config_is_published = False
                upload_file_ids = canonical_uuid_strings(
                    item.file_id
                    for item in soul.config_files
                    if item.file_kind == "upload_file" and not item.is_missing
                )
                if upload_file_ids:
                    session.execute(
                        update(UploadFile)
                        .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(upload_file_ids))
                        .values(used=True, used_by=account_id, used_at=naive_utc_now())
                    )
                create_site_record(app=app, interface_language=interface_language, session=session)
                if site_data is not None:
                    site = app.site_with_session(session=session)
                    if site is None:
                        raise RuntimeError("Imported App Site is unavailable")
                    apply_site_dsl(
                        site=site,
                        app=app,
                        data=site_data,
                        session=session,
                        allow_premium_settings=allow_premium_site_settings,
                    )
                create_installed_app_record(app=app, session=session)
                return app.id, agent.id
        except IntegrityError as exc:
            if "roster_unique_name" in str(exc):
                raise AgentAppNameConflictError from exc
            raise

    def copy_agent_app(
        self,
        context: RequestContext,
        agent_id: str,
        overrides: AgentAppCopy,
        settings: AppCreationSettings,
        *,
        quota: AppQuotaAllowance = UNLIMITED_APP_QUOTA,
    ) -> AgentAppCopied:
        """Commit the new private App, copied Soul, feature config and skill bindings together."""
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        with self._session_factory.begin() as session:
            account = console_app_actor(session, context)
            source_agent, source_app = self._require_roster_agent_app(session, tenant_id=tenant_id, agent_id=agent_id)
            source = find_agent_snapshot(
                session=session,
                tenant_id=tenant_id,
                agent_id=source_agent.id,
                version_id=source_agent.active_config_snapshot_id,
            )
            if source is None:
                raise AgentComposerSnapshotMissingError

            params = CreateAppParams(
                name=overrides.name or self._copy_name(session, tenant_id=tenant_id, base_name=source_app.name),
                description=source_app.description if overrides.description is None else overrides.description,
                mode="agent",
                agent_role=(source_agent.role or "") if overrides.role is None else overrides.role,
                icon_type=source_app.icon_type if overrides.icon_type is None else overrides.icon_type,
                icon=source_app.icon if overrides.icon is None else overrides.icon,
                icon_background=source_app.icon_background
                if overrides.icon_background is None
                else overrides.icon_background,
                api_rph=source_app.api_rph or 0,
                api_rpm=source_app.api_rpm or 0,
                max_active_requests=source_app.max_active_requests,
            )
            target_app = ConsoleAppRepository.insert_app_record(
                tenant_id, params, account, settings, session=session, quota=quota
            )
            target_app.enable_site = False
            target_app.enable_api = False
            target_app.use_icon_as_answer_icon = source_app.use_icon_as_answer_icon
            target_app.tracing = source_app.tracing
            try:
                target_agent = create_backing_agent_for_app(
                    session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    app_id=target_app.id,
                    name=params.name,
                    description=params.description or "",
                    role=params.agent_role,
                    icon_type=AgentIconType(params.icon_type) if params.icon_type else None,
                    icon=params.icon,
                    icon_background=params.icon_background,
                    initial_soul=AgentSoulConfig.model_validate(source.config_snapshot_dict),
                    quota=quota,
                )
            except IntegrityError as exc:
                raise AgentAppNameConflictError from exc
            target_snapshot = find_agent_snapshot(
                session=session,
                tenant_id=tenant_id,
                agent_id=target_agent.id,
                version_id=target_agent.active_config_snapshot_id,
            )
            if target_snapshot is None:
                raise AgentComposerSnapshotMissingError
            target_snapshot.summary = source.summary
            target_snapshot.version_note = source.version_note
            self._copy_model_config(session, source=source_app, target=target_app, account_id=account_id)
            copy_agent_bindings(
                session,
                tenant_id=tenant_id,
                source_agent_id=source_agent.id,
                source_snapshot_id=source.id,
                target_agent_id=target_agent.id,
                user_id=account_id,
                source_include_draft=not source_agent.active_config_is_published,
            )
            return AgentAppCopied(
                app_record(target_app, session=session, projection="detail-with-site", bound_agent_id=target_agent.id),
                source_app.id,
            )

    @staticmethod
    def _copy_name(session: Session, *, tenant_id: str, base_name: str) -> str:
        """Choose the first unused legacy copy name, within the Agent name limit."""
        suffixes = [" copy", *(f" copy {index}" for index in range(2, 100))]
        candidates = [base_name[: 255 - len(suffix)] + suffix for suffix in suffixes]
        existing = set(
            session.scalars(
                select(Agent.name).where(
                    Agent.tenant_id == tenant_id,
                    Agent.scope == AgentScope.ROSTER,
                    Agent.status != AgentStatus.ARCHIVED,
                    Agent.name.in_(candidates),
                )
            )
        )
        return next(
            (name for name in candidates if name not in existing),
            f"{base_name[:245]} copy {int(naive_utc_now().timestamp())}",
        )

    @staticmethod
    def _copy_model_config(session: Session, *, source: App, target: App, account_id: str) -> None:
        """Copy Agent presentation settings while keeping target identity and audit columns."""
        source_config = source.app_model_config_with_session(session=session)
        target_config = target.app_model_config_with_session(session=session)
        if source_config is None or target_config is None:
            return
        target_config.opening_statement = source_config.opening_statement
        target_config.suggested_questions = source_config.suggested_questions
        target_config.suggested_questions_after_answer = source_config.suggested_questions_after_answer
        target_config.speech_to_text = source_config.speech_to_text
        target_config.text_to_speech = source_config.text_to_speech
        target_config.more_like_this = source_config.more_like_this
        target_config.model = source_config.model
        target_config.user_input_form = source_config.user_input_form
        target_config.dataset_query_variable = source_config.dataset_query_variable
        target_config.pre_prompt = source_config.pre_prompt
        target_config.agent_mode = source_config.agent_mode
        target_config.sensitive_word_avoidance = source_config.sensitive_word_avoidance
        target_config.retriever_resource = source_config.retriever_resource
        target_config.prompt_type = source_config.prompt_type
        target_config.chat_prompt_config = source_config.chat_prompt_config
        target_config.completion_prompt_config = source_config.completion_prompt_config
        target_config.dataset_configs = source_config.dataset_configs
        target_config.external_data_tools = source_config.external_data_tools
        target_config.file_upload = source_config.file_upload
        target_config.updated_by = account_id

    def list_apps(
        self, context: RequestContext, params: AppListParams, *, accessible_agent_ids: set[str] | None
    ) -> AgentAppListPage:
        """Load an admitted account's Agent App page and commit its Build conversations together.

        Preconditions: params contains validated filters for the admitted workspace.
        Postconditions: tags, totals and publication counts reflect the same Agent
        tag filters; Studio tags never appear on Agent cards. A None visibility
        set leaves the App filters unrestricted by Agent id. Each status comes
        from the matched Agent, or is None if its identity cannot be resolved.
        The editor mapping's unique key prevents concurrent duplicate mappings.
        A write or projection failure rolls back the page's conversation changes.
        """
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        with self._session_factory.begin() as session:
            scoped_params = params
            if accessible_agent_ids is not None:
                app_ids = self._load_app_ids_for_agents(
                    session, tenant_id=tenant_id, agent_ids=sorted(accessible_agent_ids)
                )
                scoped_params = params.model_copy(update={"accessible_app_ids": app_ids})
            counts = ConsoleAppRepository.get_agent_publication_counts(account_id, tenant_id, scoped_params, session)
            page = ConsoleAppRepository.get_paginate_apps(account_id, tenant_id, scoped_params, session)
            if page is None:
                return AgentAppListPage(
                    page=params.page, limit=params.limit, total=0, has_more=False, publication_counts=counts, data=[]
                )

            agents = self._load_app_backing_agents_by_app_id(
                session, tenant_id=tenant_id, app_ids=[app.id for app in page.items]
            )
            agent_ids = [agent.id for agent in agents.values()]
            tags = TagRepository.load_tags_for_targets(
                session, tenant_id=tenant_id, tag_type="agent", target_ids=agent_ids
            )
            references = load_published_workflows_by_agent_id(session, tenant_id=tenant_id, agent_ids=agent_ids)
            calling_apps = load_calling_apps(
                session, tenant_id=tenant_id, agent_ids=agent_ids, accessible_agent_ids=accessible_agent_ids
            )
            reference_counts = load_reference_counts_by_agent_id(
                session, tenant_id=tenant_id, agent_ids=agent_ids, calling_apps=calling_apps
            )
            items: list[AgentAppListItem] = []
            for app in page.items:
                agent = agents.get(app.id)
                backing_app_id = (agent.backing_app_id or app.id) if agent else None
                conversation_id = (
                    get_or_create_agent_debug_conversation(
                        session,
                        tenant_id=tenant_id,
                        agent_id=agent.id,
                        backing_app_id=backing_app_id,
                        account_id=account_id,
                        draft_type=AgentConfigDraftType.DEBUG_BUILD,
                    )
                    if agent and backing_app_id and agent.status == AgentStatus.ACTIVE
                    else None
                )
                items.append(
                    AgentAppListItem(
                        app=replace(
                            app_record(
                                app,
                                session=session,
                                bound_agent_id=agent.id if agent else None,
                                tags=tags.get(agent.id, []) if agent else [],
                            ),
                            has_draft_trigger=app.has_draft_trigger,
                        ),
                        agent_id=agent.id if agent else None,
                        agent_status=agent.status if agent else None,
                        backing_app_id=backing_app_id,
                        role=(agent.role or "") if agent else None,
                        debug_conversation_id=conversation_id,
                        active_config_is_published=bool(
                            agent and agent.active_config_snapshot_id and agent.active_config_is_published
                        ),
                        reference_count=reference_counts.get(agent.id, 0) if agent else None,
                        agent_app_references=calling_apps.get(agent.id, []) if agent else [],
                        published_references=[
                            project_referencing_workflow(reference)
                            for reference in (references.get(agent.id, ()) if agent else ())
                        ],
                        permission_keys=[],
                    )
                )
            return AgentAppListPage(
                page=page.page,
                limit=page.per_page,
                total=page.total,
                has_more=page.has_next,
                publication_counts=counts,
                data=items,
            )

    @staticmethod
    def _load_app_backing_agents_by_app_id(session: Session, *, tenant_id: str, app_ids: list[str]) -> dict[str, Agent]:
        """Return non-archived app-backed Agents keyed by Agent App id."""
        ids = canonical_uuid_strings(app_ids)
        if not ids:
            return {}
        agents = session.scalars(
            select(Agent).where(
                app_backed_agent_filter(tenant_id),
                Agent.app_id.in_(ids),
            )
        ).all()
        return {agent.app_id: agent for agent in agents if agent.app_id and agent.id}

    @staticmethod
    def _load_app_ids_for_agents(session: Session, *, tenant_id: str, agent_ids: Sequence[str]) -> list[str]:
        """Return active Agent App ids for the requested roster Agents."""
        ids = canonical_uuid_strings(agent_ids)
        if not ids:
            return []
        app_ids = session.scalars(
            select(Agent.app_id).where(
                app_backed_agent_filter(tenant_id),
                Agent.id.in_(ids),
                Agent.app_id.is_not(None),
            )
        ).all()
        return sorted({str(app_id) for app_id in app_ids if app_id})

    def delete_agent(self, context: RequestContext, agent_id: str, *, backfill: bool) -> AppDeletion:
        """Delete a non-archived Roster Agent App in its workspace or raise if absent.

        Lock before reading the Agent so a concurrent plan change cannot alter
        its status between lookup and archival.
        """
        with self._session_factory.begin() as session:
            if backfill:
                lock_tenant_app_quota(session, tenant_id=context.active_workspace_id)
            _, app = self._require_roster_agent_app(
                session, tenant_id=context.active_workspace_id, agent_id=agent_id, include_disabled=True
            )
            ResourceAccessTokenCleanupRepository(session=session).delete_resource_relations(
                tenant_id=context.active_workspace_id,
                resource_type=ResourceAccessTokenResourceType.APP,
                resource_id=app.id,
            )
            return ConsoleAppRepository.delete_app_record(
                app,
                backfill=backfill,
                account_id=context.account_id,
                session=session,
                stage_evaluation_cleanup=self._stage_evaluation_cleanup,
                expected_agent_id=agent_id,
            )

    def get_agent_detail(self, context: RequestContext, agent_id: str) -> AgentAppDetail:
        """Return an admitted Agent's detached detail and its independent Agent tags.

        Preconditions: context is admitted to the active workspace and agent_id
        passed Agent visibility checks. Postconditions: the runtime App is
        materialized when needed, tags use the canonical Agent identity rather
        than Studio App bindings, and missing or foreign Agents raise
        AgentAppNotFoundError without returning another workspace's metadata.
        """
        with self._session_factory() as session:
            target = resolve_agent_runtime_app(session, tenant_id=context.active_workspace_id, agent_id=agent_id)
            if target is None:
                raise AgentAppNotFoundError
            agent, app = target
            tags = TagRepository.load_tags_for_targets(
                session, tenant_id=context.active_workspace_id, tag_type="agent", target_ids=[agent.id]
            )
            # A roster Agent may run against a different App with its own public binding.
            owns_runtime_app = agent.scope == AgentScope.WORKFLOW_ONLY or agent.app_id == app.id
            record = app_record(
                app,
                session=session,
                projection="detail-with-site",
                bound_agent_id=agent.id if owns_runtime_app else None,
                tags=tags.get(agent.id, []),
            )
            # The legacy response view detects old Agent configurations here,
            # including its existing mode update and commit.
            should_mask_agent_mode = bool(
                record.app_model_config is not None and app.is_agent_with_session(session=session)
            )
            return AgentAppDetail(
                app=record,
                agent_id=agent.id,
                app_id=agent.app_id,
                backing_app_id=agent.backing_app_id or agent.app_id,
                hidden_app_backed=bool(agent.backing_app_id and agent.backing_app_id != agent.app_id),
                role=agent.role or "",
                access_ready=agent_has_workflow_callable_active_snapshot(session=session, agent=agent),
                should_mask_agent_mode=should_mask_agent_mode,
            )

    def get_agent_build_conversation(self, context: RequestContext, agent_id: str, *, app_id: str) -> tuple[str, int]:
        """Commit the caller's Build conversation if the Agent still owns the same runtime App."""
        with self._session_factory.begin() as session:
            agent = session.scalar(
                select(Agent).where(
                    Agent.tenant_id == context.active_workspace_id,
                    Agent.id == agent_id,
                    Agent.status != AgentStatus.ARCHIVED,
                )
            )
            if agent is None or (agent.backing_app_id or agent.app_id) != app_id:
                raise AgentAppNotFoundError
            backing_app_id = ensure_workflow_agent_backing_app(session, agent=agent, account_id=context.account_id)
            if backing_app_id is None:
                raise AgentAppNotFoundError
            conversation_id = get_or_create_agent_debug_conversation(
                session,
                tenant_id=context.active_workspace_id,
                agent_id=agent_id,
                backing_app_id=backing_app_id,
                account_id=context.account_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
            )
            return conversation_id, count_agent_debug_conversation_messages(session, conversation_id=conversation_id)

    def refresh_build_conversation(self, *, tenant_id: str, agent_id: str, account_id: str) -> AgentBuildRefresh:
        """Replace the active Agent's account-owned conversation and retire its Build binding in one commit."""
        with self._session_factory.begin() as session:
            agent = find_console_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=True)
            if agent is None:
                raise AgentBuildAgentNotFoundError
            app_id = ensure_workflow_agent_backing_app(
                session, agent=agent, account_id=agent.updated_by or agent.created_by
            )
            if not app_id:
                raise AgentBuildAgentNotFoundError

            draft = find_agent_draft(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
                for_update=True,
            )
            retired_binding_id = None
            if draft is not None and draft.agent_workspace_binding_id is not None:
                retired_binding_id = self._retire_build_binding(session, draft, app_id=app_id, require_generation=False)
                draft.agent_workspace_binding_id = None

            conversation_id = create_agent_debug_conversation(session, app_id=app_id, account_id=account_id)
            mapping = session.scalar(
                select(AgentDebugConversation).where(
                    AgentDebugConversation.tenant_id == tenant_id,
                    AgentDebugConversation.agent_id == agent_id,
                    AgentDebugConversation.account_id == account_id,
                    AgentDebugConversation.draft_type == AgentConfigDraftType.DEBUG_BUILD,
                )
            )
            if mapping is None:
                session.add(
                    AgentDebugConversation(
                        tenant_id=tenant_id,
                        agent_id=agent_id,
                        app_id=app_id,
                        account_id=account_id,
                        draft_type=AgentConfigDraftType.DEBUG_BUILD,
                        conversation_id=conversation_id,
                    )
                )
            else:
                mapping.app_id = app_id
                mapping.conversation_id = conversation_id
            return AgentBuildRefresh(conversation_id=conversation_id, retired_binding_id=retired_binding_id)

    def resolve_config_selection(
        self, context: RequestContext, agent_id: str, *, version_id: str | None, build: bool, for_write: bool
    ) -> AgentConfigSelection:
        """Select the eligible Agent's config and prepare a normal draft for asset writes.

        Runtime App resolution may also create and commit a missing hidden
        backing App for a workflow-only Agent, including on reads.
        """
        tenant_id = context.active_workspace_id
        with self._session_factory() as session:
            target = resolve_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise AgentConfigRuntimeMissingError
            agent, _ = target
            return self._config_selection(
                session,
                context,
                agent.id,
                resolved_agent=agent,
                version_id=version_id,
                build=build,
                for_write=for_write,
            )

    def resolve_workflow_config_selection(
        self,
        context: RequestContext,
        app_id: str,
        *,
        node_id: str | None,
        version_id: str | None,
        build: bool,
        for_write: bool,
    ) -> AgentConfigSelection:
        """Resolve a draft node's Agent without creating a runtime App or editing its active snapshot."""
        tenant_id = context.active_workspace_id
        with self._session_factory() as session:
            app = find_console_app(session, workspace_id=tenant_id, app_id=app_id)
            if app is None:
                raise AgentConfigWorkflowMissingError
            if AppMode.value_of(app.mode) not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}:
                raise AgentConfigWorkflowMissingError(
                    "App mode is not in the supported list: {'workflow', 'advanced-chat'}"
                )
            if node_id:
                agent_id = session.scalar(
                    select(WorkflowAgentNodeBinding.agent_id)
                    .join(Workflow, Workflow.id == WorkflowAgentNodeBinding.workflow_id)
                    .where(
                        Workflow.tenant_id == tenant_id,
                        Workflow.app_id == app_id,
                        Workflow.version == Workflow.VERSION_DRAFT,
                        WorkflowAgentNodeBinding.tenant_id == tenant_id,
                        WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
                        WorkflowAgentNodeBinding.node_id == node_id,
                    )
                    .limit(1)
                )
            else:
                agent_id = app.bound_agent_id_with_session(session=session)
            if not agent_id:
                raise AgentConfigNodeUnboundError
            return self._config_selection(
                session, context, agent_id, resolved_agent=None, version_id=version_id, build=build, for_write=for_write
            )

    @staticmethod
    def _config_selection(
        session: Session,
        context: RequestContext,
        agent_id: str,
        *,
        resolved_agent: Agent | None,
        version_id: str | None,
        build: bool,
        for_write: bool,
    ) -> AgentConfigSelection:
        """Resolve shared, private Build, or immutable config and commit explicit draft preparation."""
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        try:
            # Verify the owning Agent's quota availability on every path (including explicit
            # snapshots and personal debug_build drafts) before exposing or mutating its config.
            agent = resolved_agent or require_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id)
            if version_id:
                return AgentConfigSelection(tenant_id, agent_id, account_id, version_id, ConfigSelectionKind.SNAPSHOT)
            if build:
                draft = find_agent_draft(
                    session,
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    draft_type=AgentConfigDraftType.DEBUG_BUILD,
                    account_id=account_id,
                )
                if draft is None:
                    raise AgentConfigVersionMissingError
                return AgentConfigSelection(tenant_id, agent_id, account_id, draft.id, ConfigSelectionKind.BUILD_DRAFT)
            if for_write:
                draft = get_or_create_agent_draft(
                    session=session,
                    tenant_id=tenant_id,
                    agent=agent,
                    draft_type=AgentConfigDraftType.DRAFT,
                    account_id=None,
                    created_by=account_id,
                )
                draft_id = draft.id
                session.commit()
                return AgentConfigSelection(tenant_id, agent_id, account_id, draft_id, ConfigSelectionKind.DRAFT)
            state = read_composer_state(session, agent=agent)
        except (AgentComposerAgentMissingError, AgentBuildAgentNotFoundError) as exc:
            raise AgentConfigRuntimeMissingError from exc
        except (AgentComposerSnapshotMissingError, AgentBuildBaseUnavailableError) as exc:
            raise AgentConfigVersionMissingError from exc
        snapshot = state.active_config_snapshot
        draft_summary = state.draft
        stale_inline = (
            agent.scope == AgentScope.WORKFLOW_ONLY
            and snapshot is not None
            and draft_summary is not None
            and draft_summary.base_snapshot_id != snapshot.id
        )
        if draft_summary is not None and not stale_inline:
            return AgentConfigSelection(tenant_id, agent_id, account_id, draft_summary.id, ConfigSelectionKind.DRAFT)
        if snapshot is None:
            raise AgentConfigVersionMissingError
        return AgentConfigSelection(tenant_id, agent_id, account_id, snapshot.id, ConfigSelectionKind.SNAPSHOT)

    def get_composer(self, *, tenant_id: str, agent_id: str) -> AgentComposerState:
        """Read one consistent Soul/revision pair without creating a draft.

        The tenant-scoped Agent exists. Holding its shared row lock until the
        read session closes prevents a Composer writer from committing between
        the effective Soul read and its revision read under READ COMMITTED.
        Missing Agents raise the existing error, and successful reads write no
        metadata or draft state.
        """
        with self._session_factory() as session:
            agent = read_console_agent_projection(
                session,
                select(Agent).with_for_update(read=True),
                tenant_id=tenant_id,
                agent_id=agent_id,
                include_archived=True,
            )
            if agent is None:
                raise AgentComposerAgentMissingError
            return read_composer_state(session, agent=agent)

    @staticmethod
    def _workflow_tool_provider_ids(soul: AgentSoulConfig) -> set[str]:
        return {
            provider_id
            for item in soul.tools.dify_tools
            if item.provider_type.value == "workflow" and (provider_id := item.provider_id or item.provider)
        }

    def save_composer(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        soul: AgentSoulConfig,
        expected_config_revision: str | None = None,
    ) -> AgentComposerState:
        """Save a current draft and its revision under the shared Agent write lock.

        The admitted caller owns the supplied tenant Agent. Before any draft
        write, the expected revision must match the locked scope; legacy saves
        may omit it only until a candidate operation manages that scope. Omitted
        candidates retain latest state, and full saves cannot add candidates.
        Failures roll back the draft, revision, and publication flag together.
        """
        try:
            with self._session_factory.begin() as session, session.no_autoflush:
                agent = read_console_agent_projection(
                    session,
                    select(Agent).with_for_update().execution_options(populate_existing=True),
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    include_archived=True,
                )
                if agent is None:
                    raise AgentComposerAgentMissingError
                scope = agent_composer_scope(agent_id)
                current = read_composer_state(session, agent=agent)
                current_soul = AgentSoulConfig.model_validate(current.agent_soul)
                resolved_soul, delegation_changed = merge_composer_call_agents(
                    session,
                    tenant_id=tenant_id,
                    parent_agent_id=agent.id,
                    current=current_soul,
                    proposed=soul,
                )
                check_composer_revision(
                    session,
                    tenant_id=tenant_id,
                    scope=scope,
                    expected=expected_config_revision,
                    require_expected=delegation_changed,
                )
                new_workflow_tool_ids = self._workflow_tool_provider_ids(
                    resolved_soul
                ) - self._workflow_tool_provider_ids(current_soul)
                if new_workflow_tool_ids and find_disabled_workflow_tool_provider_ids(
                    session,
                    tenant_id=tenant_id,
                    provider_ids=tuple(new_workflow_tool_ids),
                ):
                    raise ValueError("Cannot add a disabled workflow tool.")
                draft = save_agent_draft(
                    session=session,
                    tenant_id=tenant_id,
                    agent=agent,
                    draft_type=AgentConfigDraftType.DRAFT,
                    account_id=None,
                    agent_soul=resolved_soul,
                    account_id_for_audit=account_id,
                )
                agent.updated_by = account_id
                agent.active_config_is_published = agent_soul_matches_active_config(
                    session=session,
                    tenant_id=tenant_id,
                    agent=agent,
                    agent_soul=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
                    home_snapshot_id=draft.home_snapshot_id,
                )
                advance_composer_revision(session, tenant_id=tenant_id, scope=scope, managed=delegation_changed)
                session.flush()
                return read_composer_state(session, agent=agent)
        except AgentBuildAgentNotFoundError as exc:
            raise AgentComposerAgentMissingError from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentComposerSnapshotMissingError from exc

    def add_call_agent(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        candidate_agent_id: str,
        operation_key: str,
        expected_revision: str,
        candidate_kind: AgentCallCandidateKind = AgentCallCandidateKind.EXTERNAL,
    ) -> AgentComposerState:
        """Add one authorized External target or recover its committed operation.

        The caller has current edit access. The Agent lock serializes receipt
        lookup, draft mutation, and revision advancement. A matching receipt
        returns current state without target revalidation or reapplying the Add,
        so later explicit removal always wins. New Adds, including membership
        no-ops, atomically persist a managed revision and scoped receipt. Invalid
        targets, stale revisions, and failed commits leave no partial mutation.
        """
        try:
            with self._session_factory.begin() as session, session.no_autoflush:
                agent = read_console_agent_projection(
                    session,
                    select(Agent).with_for_update().execution_options(populate_existing=True),
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    include_archived=True,
                )
                if agent is None:
                    raise AgentComposerAgentMissingError
                scope = agent_composer_scope(agent_id)
                receipt = load_candidate_receipt(
                    session,
                    tenant_id=tenant_id,
                    scope=scope,
                    account_id=account_id,
                    operation_key=operation_key,
                    candidate_agent_id=candidate_agent_id,
                    expected_revision=expected_revision,
                    candidate_kind=candidate_kind,
                )
                if receipt is not None:
                    return replace(read_composer_state(session, agent=agent), candidate_operation=receipt)
                check_composer_revision(session, tenant_id=tenant_id, scope=scope, expected=expected_revision)
                current = read_composer_state(session, agent=agent)
                soul, applied = add_call_candidate(
                    session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    soul=AgentSoulConfig.model_validate(current.agent_soul),
                    candidate_agent_id=candidate_agent_id,
                    candidate_kind=candidate_kind,
                    parent_agent_id=agent.id,
                )
                draft = save_agent_draft(
                    session=session,
                    tenant_id=tenant_id,
                    agent=agent,
                    draft_type=AgentConfigDraftType.DRAFT,
                    account_id=None,
                    agent_soul=soul,
                    account_id_for_audit=account_id,
                )
                agent.updated_by = account_id
                agent.active_config_is_published = agent_soul_matches_active_config(
                    session=session,
                    tenant_id=tenant_id,
                    agent=agent,
                    agent_soul=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
                    home_snapshot_id=draft.home_snapshot_id,
                )
                revision = advance_composer_revision(session, tenant_id=tenant_id, scope=scope, managed=True)
                receipt = record_candidate_receipt(
                    session,
                    tenant_id=tenant_id,
                    scope=scope,
                    account_id=account_id,
                    operation_key=operation_key,
                    candidate_agent_id=candidate_agent_id,
                    expected_revision=expected_revision,
                    applied=applied,
                    revision=revision,
                    candidate_kind=candidate_kind,
                )
                session.flush()
                return replace(read_composer_state(session, agent=agent), candidate_operation=receipt)
        except AgentBuildAgentNotFoundError as exc:
            raise AgentComposerAgentMissingError from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentComposerSnapshotMissingError from exc

    def missing_composer_datasets(self, *, tenant_id: str, dataset_ids: list[str]) -> list[str]:
        """Return malformed, missing and foreign dataset IDs in the request order."""
        with self._session_factory() as session:
            datasets = read_composer_dataset_labels(session, tenant_id=tenant_id, dataset_ids=dataset_ids)
        return [dataset_id for dataset_id in dataset_ids if dataset_id not in datasets]

    def prepare_publication(self, *, tenant_id: str, agent_id: str) -> AgentPublicationSource:
        """Read the candidate publication without creating a draft."""
        with self._session_factory() as session:
            agent = require_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id)
            return publication_source(session, agent=agent, for_update=False)

    def publish_composer(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        source: AgentPublicationSource,
        version_note: str | None,
    ) -> AgentPublication:
        """Publish a matching source only after checking its direct Call references under lock.

        A rejected or incomplete check creates no snapshot, draft, KnowledgeFS
        binding or access change. Existing published versions remain untouched.
        The source comparison and final gate share this publication transaction.
        """
        with self._session_factory.begin() as session:
            agent = find_console_agent(
                session, tenant_id=tenant_id, agent_id=agent_id, include_archived=True, for_update=True
            )
            if agent is None:
                raise AgentComposerAgentMissingError
            if publication_source(session, agent=agent, for_update=True) != source:
                raise AgentPublicationChangedError
            soul = AgentSoulConfig.model_validate(source.soul)
            require_valid_call_agents(
                session,
                tenant_id=tenant_id,
                sources=(
                    CallAgentCheckSource(
                        agent_id=agent.id,
                        soul=soul,
                        source_name=agent.name,
                        maintainer_id=agent.created_by,
                    ),
                ),
            )
            access_was_ready = agent_has_workflow_callable_active_snapshot(session=session, agent=agent)
            draft = get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                created_by=account_id,
            )
            knowledge_app_id = source.knowledge_app_id
            if knowledge_app_id is not None:
                if self._stage_publication_bindings is None:
                    raise RuntimeError("Agent publication requires a KnowledgeFS binding participant")
                self._stage_publication_bindings(
                    session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    app_id=knowledge_app_id,
                    control_space_ids=[binding.control_space_id for binding in soul.knowledge.spaces],
                )
            if source.home_snapshot_id is not None and not has_owned_home_snapshot(
                session, agent=agent, home_snapshot_id=source.home_snapshot_id
            ):
                raise AgentPublicationHomeUnavailableError

            version = create_composer_snapshot(
                session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                account_id=account_id,
                agent_soul=soul,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                version_note=version_note,
                previous_snapshot_id=source.active_snapshot_id,
                home_snapshot_id=source.home_snapshot_id,
                summary=agent.description or None,
            )
            agent.active_config_snapshot_id = version.id
            agent.active_config_has_model = agent_soul_has_model(soul)
            agent.active_config_is_published = True
            agent.updated_by = account_id
            draft.base_snapshot_id = version.id
            draft.updated_by = account_id
            publish_agent_bindings(
                session, tenant_id=tenant_id, agent_id=agent.id, snapshot_id=version.id, user_id=account_id
            )
            if not access_was_ready:
                app = session.scalar(select(App).where(App.tenant_id == tenant_id, App.id == agent.app_id))
                if app is None:
                    raise AgentComposerAgentMissingError
                app.enable_site = True
                app.enable_api = True
                app.updated_by = account_id
            session.flush()
            snapshot = composer_snapshot(version)
            assert snapshot is not None
            return AgentPublication(
                publication_kind=AgentPublicationKind.UPDATE if access_was_ready else AgentPublicationKind.FIRST,
                active_config_snapshot_id=version.id,
                active_config_snapshot=snapshot,
                draft=project_agent_draft_summary(draft),
            )

    def get_composer_candidates(self, *, tenant_id: str, agent_id: str) -> AgentComposerCandidateSource:
        """Detach the effective Soul and labels, retaining empty Soul candidates for an unknown Agent."""
        with self._session_factory() as session:
            try:
                agent = require_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id)
            except AgentComposerAgentMissingError:
                return AgentComposerCandidateSource(soul=None, datasets={})
            soul = AgentSoulConfig.model_validate(read_composer_state(session, agent=agent).agent_soul)
            datasets = read_composer_dataset_labels(
                session, tenant_id=tenant_id, dataset_ids=soul.knowledge.dataset_ids()
            )
            return AgentComposerCandidateSource(soul=soul, datasets=datasets)

    def get_build_draft(self, *, tenant_id: str, agent_id: str, account_id: str) -> AgentBuildDraft:
        """Return the existing account-owned draft and its stored Soul without creating or changing rows."""
        with self._session_factory() as session:
            self._require_build_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=False)
            draft = find_agent_draft(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
            )
            if draft is None:
                raise AgentBuildDraftNotFoundError
            return self._build_draft_record(draft)

    @staticmethod
    def _build_draft_record(draft: AgentConfigDraft) -> AgentBuildDraft:
        """Detach the draft metadata and stored Soul while the caller owns the session."""
        return AgentBuildDraft(summary=project_agent_draft_summary(draft), agent_soul=draft.config_snapshot_dict)

    @staticmethod
    def _require_build_agent(session: Session, *, tenant_id: str, agent_id: str, for_update: bool) -> Agent:
        """Load the tenant's Agent, optionally taking the parent lock used by draft writers."""
        agent = find_console_agent(
            session, tenant_id=tenant_id, agent_id=agent_id, include_archived=True, for_update=for_update
        )
        if agent is None:
            raise AgentBuildAgentNotFoundError
        return agent

    def save_build_draft(
        self, *, tenant_id: str, agent_id: str, account_id: str, agent_soul: dict[str, object]
    ) -> AgentBuildDraft:
        """Save ordinary Builder configuration without changing delegation under the draft lock.

        Omitted candidates, temporary creation, and prompt retain the current
        personal draft values. Explicit delegation edits or changed Agent token
        sequences fail atomically; ordinary prompt text remains editable.
        """
        soul = AgentSoulConfig.model_validate(agent_soul)
        with self._session_factory.begin() as session:
            agent = self._require_build_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=False)
            current = get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
                created_by=account_id,
            )
            current_soul = AgentSoulConfig.model_validate(current.config_snapshot_dict)
            if (
                ("call_agents" in soul.model_fields_set and soul.call_agents != current_soul.call_agents)
                or (
                    "allow_temporary_agents" in soul.model_fields_set
                    and soul.allow_temporary_agents != current_soul.allow_temporary_agents
                )
                or (
                    "prompt" in soul.model_fields_set
                    and agent_mention_tokens(soul.prompt.system_prompt)
                    != agent_mention_tokens(current_soul.prompt.system_prompt)
                )
            ):
                raise AgentBuildInvalidConfigError("Builder cannot edit Call agent configuration or references.")
            soul = soul.model_copy(
                update={
                    "call_agents": current_soul.call_agents,
                    "allow_temporary_agents": current_soul.allow_temporary_agents,
                    "prompt": soul.prompt if "prompt" in soul.model_fields_set else current_soul.prompt,
                }
            )
            draft = save_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
                agent_soul=soul,
                account_id_for_audit=account_id,
            )
            return self._build_draft_record(draft)

    def checkout_build_draft(
        self, *, tenant_id: str, agent_id: str, account_id: str, force: bool
    ) -> AgentBuildCheckout:
        """Copy the shared draft into the caller's draft and retire a replaced binding in the same transaction."""
        with self._session_factory.begin() as session:
            agent = self._require_build_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=False)
            shared = get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                created_by=account_id,
            )
            draft = find_agent_draft(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
                for_update=True,
            )
            if draft is not None and not force:
                return AgentBuildCheckout(self._build_draft_record(draft), None)

            retired = None
            if draft is not None and draft.agent_workspace_binding_id is not None:
                retired = self._retire_build_binding(
                    session, draft, app_id=agent.backing_app_id or agent.app_id, require_generation=True
                )
                draft.agent_workspace_binding_id = None

            soul = AgentSoulConfig.model_validate(shared.config_snapshot_dict)
            previous_payload = draft.config_snapshot_dict if draft is not None else None
            if draft is None:
                draft = AgentConfigDraft(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    draft_type=AgentConfigDraftType.DEBUG_BUILD,
                    account_id=account_id,
                    draft_owner_key=account_id,
                    created_by=account_id,
                    config_snapshot=soul,
                )
                session.add(draft)
                session.flush()
            lock_added_upload_file_references(
                session=session, tenant_id=tenant_id, previous=previous_payload, current=soul.model_dump(mode="json")
            )
            draft.config_snapshot = soul
            draft.base_snapshot_id = shared.base_snapshot_id
            draft.home_snapshot_id = shared.home_snapshot_id
            draft.updated_by = account_id
            session.flush()
            return AgentBuildCheckout(self._build_draft_record(draft), retired)

    def prepare_build_apply(self, *, tenant_id: str, agent_id: str, account_id: str) -> AgentBuildApplySource:
        """Materialize the caller's draft and its exact Sandbox before returning the read connection."""
        with self._session_factory() as session:
            agent, draft = self._require_build_apply_draft(
                session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, for_update=False
            )
            return self._build_apply_source(session, agent=agent, draft=draft, for_update=False)

    def _require_build_apply_draft(
        self, session: Session, *, tenant_id: str, agent_id: str, account_id: str, for_update: bool
    ) -> tuple[Agent, AgentConfigDraft]:
        """Return the account's Build draft with its Agent, locking the parent first when writing."""
        agent = self._require_build_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=for_update)
        draft = find_agent_draft(
            session,
            tenant_id=tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            account_id=account_id,
            for_update=for_update,
        )
        if draft is None:
            raise AgentBuildDraftNotFoundError
        return agent, draft

    def _build_apply_source(
        self, session: Session, *, agent: Agent, draft: AgentConfigDraft, for_update: bool
    ) -> AgentBuildApplySource:
        """Detach the loaded draft's checkpoint source, with no Sandbox if unavailable."""
        sandbox = None
        try:
            binding = self._get_build_binding(
                session,
                draft,
                app_id=agent.backing_app_id or agent.app_id,
                require_generation=True,
                for_update=for_update,
            )
        except AgentBuildBindingUnavailableError:
            # Apply validates the Soul before reporting a missing Sandbox, as the legacy flow did.
            pass
        else:
            sandbox = AgentBuildSandbox(binding.id, binding.workspace_id, binding.app_id, binding.backend_binding_ref)
        return AgentBuildApplySource(
            draft.id, draft.base_snapshot_id, draft.home_snapshot_id, draft.config_snapshot_dict, sandbox
        )

    def commit_build_apply(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        source: AgentBuildApplySource,
        snapshot: AgentBuildHomeSnapshot | None,
    ) -> AgentBuildApplied:
        """Recheck the prepared state and atomically attach the checkpoint and retire the old bindings.

        Report a rolled-back write only after a staging failure and successful rollback.
        A failure once commit starts leaves the checkpoint's attachment uncertain.
        """
        with self._session_factory() as session:
            try:
                result = self._stage_build_apply(
                    session,
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    account_id=account_id,
                    source=source,
                    snapshot=snapshot,
                )
            except (AgentBuildApplyChangedError, AgentBuildBaseUnavailableError, AgentBuildBindingUnavailableError):
                raise
            except Exception as exc:
                session.rollback()
                raise AgentBuildApplyRolledBackError from exc
            session.commit()
            return result

    def _stage_build_apply(
        self,
        session: Session,
        *,
        tenant_id: str,
        agent_id: str,
        account_id: str,
        source: AgentBuildApplySource,
        snapshot: AgentBuildHomeSnapshot | None,
    ) -> AgentBuildApplied:
        """Apply a matching Build source without changing Composer-owned candidates.

        The prepared private draft and sandbox must still match under the Agent
        lock. The latest shared candidates and temporary-creation setting win
        over the Builder's copy, including removals made since checkout.
        Agent token sequences must match the latest shared prompt; concurrent
        reference edits cause a conflict rather than restoring old tokens. Updating the
        normal draft also advances its Composer revision in this transaction;
        failures roll back all staged configuration and lifecycle changes.
        """
        try:
            agent, draft = self._require_build_apply_draft(
                session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, for_update=True
            )
        except (AgentBuildAgentNotFoundError, AgentBuildDraftNotFoundError) as exc:
            raise AgentBuildApplyChangedError from exc
        current = self._build_apply_source(session, agent=agent, draft=draft, for_update=True)
        if current != source or current.sandbox is None:
            raise AgentBuildApplyChangedError

        current_shared = get_or_create_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            created_by=account_id,
        )
        shared_soul = AgentSoulConfig.model_validate(current_shared.config_snapshot_dict)
        soul = AgentSoulConfig.model_validate(source.agent_soul)
        if agent_mention_tokens(soul.prompt.system_prompt) != agent_mention_tokens(shared_soul.prompt.system_prompt):
            raise AgentBuildApplyChangedError
        soul = soul.model_copy(
            update={
                "call_agents": shared_soul.call_agents,
                "allow_temporary_agents": shared_soul.allow_temporary_agents,
            }
        )
        shared = save_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            agent_soul=soul,
            account_id_for_audit=account_id,
            base_snapshot_id=source.base_snapshot_id,
        )
        retired = self._retire_preview_bindings(session, agent=agent, draft=shared)
        workspaces = AgentWorkspaceRepository(session=session)
        binding_id = workspaces.retire_binding(tenant_id=tenant_id, binding_id=current.sandbox.binding_id)
        if binding_id is None:
            raise AgentBuildApplyChangedError
        if snapshot is not None:
            session.add(
                AgentHomeSnapshot(id=snapshot.id, tenant_id=tenant_id, agent_id=agent_id, snapshot_ref=snapshot.ref)
            )
        shared.home_snapshot_id = snapshot.id if snapshot is not None else None
        agent.active_config_is_published = agent_soul_matches_active_config(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            agent_soul=soul,
            home_snapshot_id=shared.home_snapshot_id,
        )
        agent.updated_by = account_id
        session.delete(draft)
        advance_composer_revision(session, tenant_id=tenant_id, scope=agent_composer_scope(agent_id))
        session.flush()
        return AgentBuildApplied(project_agent_draft_summary(shared), (*retired, binding_id))

    @staticmethod
    def _retire_preview_bindings(session: Session, *, agent: Agent, draft: AgentConfigDraft) -> list[str]:
        """Retire participants for the old shared Home and clear their pointers in the apply transaction."""
        conversations = (
            session.scalars(
                select(Conversation)
                .join(
                    AgentDebugConversation,
                    (AgentDebugConversation.conversation_id == Conversation.id)
                    & (AgentDebugConversation.app_id == Conversation.app_id),
                )
                .where(
                    AgentDebugConversation.tenant_id == agent.tenant_id,
                    AgentDebugConversation.agent_id == agent.id,
                    AgentDebugConversation.draft_type == AgentConfigDraftType.DRAFT,
                    Conversation.is_deleted.is_(False),
                    Conversation.agent_workspace_binding_id.is_not(None),
                )
            )
            .unique()
            .all()
        )
        workspaces = AgentWorkspaceRepository(session=session)
        retired: list[str] = []
        for conversation in conversations:
            binding_id = conversation.agent_workspace_binding_id
            if binding_id is not None:
                binding = workspaces.get_active_binding(
                    tenant_id=agent.tenant_id,
                    binding_id=binding_id,
                    expected_owner_scope=WorkspaceOwnerScope(
                        tenant_id=agent.tenant_id,
                        app_id=conversation.app_id,
                        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
                        owner_id=conversation.id,
                    ),
                    for_update=True,
                )
                if binding is None or binding.agent_id != agent.id:
                    raise AgentBuildBindingUnavailableError
                try:
                    validate_binding_generation(
                        binding,
                        base_home_snapshot_id=draft.home_snapshot_id,
                        agent_config_version_id=draft.id,
                        agent_config_version_kind=AgentConfigVersionKind.DRAFT,
                    )
                except AgentWorkspaceBindingGenerationMismatchError as exc:
                    raise AgentBuildBindingUnavailableError from exc
                if workspaces.retire_binding(tenant_id=agent.tenant_id, binding_id=binding_id) is None:
                    raise AgentBuildBindingUnavailableError
                conversation.agent_workspace_binding_id = None
                retired.append(binding_id)
        return retired

    def discard_build_draft(self, *, tenant_id: str, agent_id: str, account_id: str) -> str | None:
        """Discard only this account's draft. An existing Agent with no such draft is a no-op."""
        with self._session_factory.begin() as session:
            # Preserve the legacy discard behavior for archived Agents.
            agent = self._require_build_agent(session, tenant_id=tenant_id, agent_id=agent_id, for_update=True)
            draft = find_agent_draft(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id=account_id,
                for_update=True,
            )
            if draft is None:
                return None
            retired_binding_id = None
            if draft.agent_workspace_binding_id is not None:
                retired_binding_id = self._retire_build_binding(
                    session, draft, app_id=agent.backing_app_id or agent.app_id, require_generation=True
                )
            session.delete(draft)
            return retired_binding_id

    @staticmethod
    def _retire_build_binding(
        session: Session, draft: AgentConfigDraft, *, app_id: str | None, require_generation: bool
    ) -> str:
        """Stage retirement of the exact draft-owned binding, failing if it cannot be retired.

        Discard requires a matching generation and reports a mismatch as an
        unavailable binding. Refresh can reset an owned binding from an older
        generation.
        """
        binding = AgentAppRepository._get_build_binding(
            session, draft, app_id=app_id, require_generation=require_generation, for_update=True
        )
        retired_binding_id = AgentWorkspaceRepository(session=session).retire_binding(
            tenant_id=draft.tenant_id, binding_id=binding.id
        )
        if retired_binding_id is None:
            raise AgentBuildBindingUnavailableError
        return retired_binding_id

    @staticmethod
    def _get_build_binding(
        session: Session,
        draft: AgentConfigDraft,
        *,
        app_id: str | None,
        require_generation: bool,
        for_update: bool,
    ) -> AgentWorkspaceBinding:
        """Require the draft's active binding in the exact owner scope and, when requested, generation."""
        binding_id = draft.agent_workspace_binding_id
        if binding_id is None or app_id is None:
            raise AgentBuildBindingUnavailableError
        workspaces = AgentWorkspaceRepository(session=session)
        binding = workspaces.get_active_binding(
            tenant_id=draft.tenant_id,
            binding_id=binding_id,
            expected_owner_scope=WorkspaceOwnerScope(
                tenant_id=draft.tenant_id,
                app_id=app_id,
                owner_type=AgentWorkspaceOwnerType.BUILD_DRAFT,
                owner_id=draft.id,
            ),
            for_update=for_update,
        )
        if binding is None or binding.agent_id != draft.agent_id:
            raise AgentBuildBindingUnavailableError
        if require_generation:
            try:
                validate_binding_generation(
                    binding,
                    base_home_snapshot_id=draft.home_snapshot_id,
                    agent_config_version_id=draft.id,
                    agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT,
                )
            except AgentWorkspaceBindingGenerationMismatchError as exc:
                raise AgentBuildBindingUnavailableError from exc
        return binding

    def update_agent(self, context: RequestContext, agent_id: str, params: UpdateAppParams) -> str:
        """Commit updates for the tenant's active roster Agent App and return its id."""
        with self._session_factory() as session:
            # Lock both rows so a concurrent rename cannot leave us with a stale Agent identity.
            agent, app = self._require_roster_agent_app(
                session, tenant_id=context.active_workspace_id, agent_id=agent_id, for_update=True
            )
            app_id = app.id
            ConsoleAppRepository.update_locked_app(
                app, params, agent=agent, account_id=context.account_id, session=session
            )
            return app_id

    @staticmethod
    def _require_roster_agent_app(
        session: Session, *, tenant_id: str, agent_id: str, include_disabled: bool = False, for_update: bool = False
    ) -> tuple[Agent, App]:
        """Require the workspace's roster Agent and its public App, allowing disabled owners only for deletion."""
        target = get_roster_agent_app(
            session, tenant_id=tenant_id, agent_id=agent_id, include_disabled=include_disabled, for_update=for_update
        )
        if target is None:
            raise AgentAppNotFoundError
        return target

    @staticmethod
    def _api_access(session: Session, agent: Agent, app: App) -> AgentApiAccess:
        """Project access for the resolved Agent without inferring its identity from the App."""
        ready = agent_has_workflow_callable_active_snapshot(session=session, agent=agent)
        count = session.scalar(
            select(func.count(ApiToken.id)).where(
                or_(ApiToken.tenant_id == app.tenant_id, ApiToken.tenant_id.is_(None)),
                ApiToken.type == ApiTokenType.APP,
                ApiToken.app_id == app.id,
            )
        )
        return AgentApiAccess(
            app_id=app.id,
            access_ready=ready,
            enabled=bool(app.enable_api and ready),
            api_rpm=app.api_rpm or 0,
            api_rph=app.api_rph or 0,
            api_key_count=count or 0,
        )

    def get_api_access(self, *, tenant_id: str, agent_id: str) -> AgentApiAccess:
        """Return detached access state for an active Agent App in the tenant."""
        with self._session_factory() as session:
            agent, app = self._require_roster_agent_app(session, tenant_id=tenant_id, agent_id=agent_id)
            return self._api_access(session, agent, app)

    def set_api_access(self, *, tenant_id: str, agent_id: str, account_id: str, enabled: bool) -> AgentApiAccessChange:
        """Commit access state in one transaction; an unpublished Agent cannot be enabled."""
        with self._session_factory.begin() as session:
            agent, app = self._require_roster_agent_app(session, tenant_id=tenant_id, agent_id=agent_id)
            access = self._api_access(session, agent, app)
            if enabled and not access.access_ready:
                raise AgentAppAccessNotReadyError
            changed = app.enable_api != enabled
            if changed:
                app.enable_api = enabled
                app.updated_by = account_id
                app.updated_at = naive_utc_now()
            return AgentApiAccessChange(
                access=replace(access, enabled=bool(enabled and access.access_ready)), changed=changed
            )

    def resolve_roster_app_id(self, *, tenant_id: str, agent_id: str, include_disabled: bool = False) -> str:
        """Resolve a tenant's roster Agent configuration owner without materializing inline Apps.

        Authorized deletion preflight may include a quota-disabled Agent. Other callers
        keep the normal restriction, and archived, missing or foreign Agents are excluded.
        """
        with self._session_factory() as session:
            app_id = find_roster_agent_app_id(
                session, tenant_id=tenant_id, agent_id=agent_id, include_disabled=include_disabled
            )
            if app_id is None:
                raise AgentAppNotFoundError
            return app_id

    def resolve_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str:
        """Resolve the Agent runtime App and materialize a missing hidden App when permitted."""
        with self._session_factory() as session:
            target = resolve_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise AgentAppNotFoundError
            _, app = target
            return app.id

    def resolve_existing_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str:
        """Read persisted runtime state without creating a hidden app during a GET."""
        with self._session_factory() as session:
            _, app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            return app.id

    def get_agent_asr(self, *, tenant_id: str, agent_id: str, account_id: str, build: bool) -> tuple[AudioAppRef, bool]:
        """Read the admitted App and effective debug ASR setting without changing any rows."""
        with self._session_factory() as session:
            agent, runtime_app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            ref = AudioAppRef(runtime_app.id, tenant_id, runtime_app.mode.value)
            try:
                if build:
                    draft = find_agent_draft(
                        session,
                        tenant_id=tenant_id,
                        agent_id=agent_id,
                        draft_type=AgentConfigDraftType.DEBUG_BUILD,
                        account_id=account_id,
                    )
                    if draft is None:
                        raise AgentConfigVersionMissingError
                    soul_data = draft.config_snapshot_dict
                else:
                    soul_data = read_composer_state(session, agent=agent).agent_soul
                speech_to_text = AgentSoulConfig.model_validate(soul_data).app_features.speech_to_text
            except AgentComposerSnapshotMissingError as exc:
                raise AgentConfigVersionMissingError from exc
            except ValidationError:
                raise AppModelConfigBrokenError() from None
            if speech_to_text is not None:
                return ref, speech_to_text.enabled
            app_config = load_app_model_config(runtime_app, session=session)
            return ref, app_config is not None and speech_enabled(app_config.speech_to_text_dict)

    def get_agent_tts_source(
        self, *, tenant_id: str, agent_id: str, account_id: str, message_id: str | None
    ) -> SpeechSource:
        """Return the existing App and an eligible answer scoped to the admitted account."""
        with self._session_factory() as session:
            _, app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            return speech_source(session, app=app, actor=MessageAccount(account_id), message_id=message_id)

    @staticmethod
    def _require_existing_runtime_app(session: Session, *, tenant_id: str, agent_id: str) -> tuple[Agent, App]:
        """Require the Agent and its normal runtime App without provisioning a missing App."""
        target = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
        if target is None:
            raise AgentAppNotFoundError
        return target

    def list_calling_apps(
        self, *, tenant_id: str, agent_id: str, accessible_agent_ids: set[str] | None
    ) -> list[AgentAppReference]:
        """List visible direct callers without changing the published Workflow impact list."""
        with self._session_factory() as session:
            return load_calling_apps(
                session, tenant_id=tenant_id, agent_ids=[agent_id], accessible_agent_ids=accessible_agent_ids
            ).get(agent_id, [])

    def list_referencing_workflows(self, *, tenant_id: str, agent_id: str) -> list[AgentReferencingWorkflow]:
        """Require a public Agent App and return its current published Workflow references without writing."""
        with self._session_factory() as session:
            agent, _ = self._require_roster_agent_app(session, tenant_id=tenant_id, agent_id=agent_id)
            references = load_published_workflows_by_agent_id(session, tenant_id=tenant_id, agent_ids=[agent.id])
            return [project_referencing_workflow(reference) for reference in references.get(agent.id, ())]

    def update_features(self, *, tenant_id: str, app_id: str, account_id: str, config: dict[str, Any]) -> None:
        """Commit the feature version, app pointer and dataset joins together."""
        with self._session_factory.begin() as session:
            app = session.scalar(
                select(App).where(
                    App.id == app_id,
                    App.tenant_id == tenant_id,
                    App.mode == AppMode.AGENT,
                    App.status == AppStatus.NORMAL,
                )
            )
            if app is None:
                raise AgentAppNotFoundError
            new_config = AppModelConfig(
                app_id=app.id, created_by=account_id, updated_by=account_id
            ).from_model_config_dict(cast(AppModelConfigDict, config))
            session.add(new_config)
            session.flush()
            app.app_model_config_id = new_config.id
            app.updated_by = account_id
            app.updated_at = naive_utc_now()
            app_model_config_was_updated.send(app, app_model_config=new_config, session=session)
