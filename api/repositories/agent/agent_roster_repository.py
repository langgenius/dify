"""Tenant-scoped roster queries and detached Agent directory and package records."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from libs.helper import to_timestamp
from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from models.workflow import Workflow
from repositories.agent.agent_app_queries import find_roster_package_source
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_package_resources import read_agent_package_source
from repositories.agent.agent_roster_queries import (
    build_roster_agents_stmt,
    find_roster_package_draft,
    load_published_workflows_by_agent_id,
    load_reference_counts_by_agent_id,
)
from repositories.agent.agent_skill_bindings import read_package_workspace_skills
from repositories.agent.agent_version_queries import find_visible_agent_snapshot
from repositories.tag_repository import TagRepository
from services.agent.dsl_entities import AgentAppDsl, make_agent_app_dsl, make_portable_agent_package
from services.agent.invite_options_store import (
    AgentInviteOption,
    AgentInviteOptionsPage,
    AgentInviteReference,
    AgentInviteSnapshot,
)
from services.agent.package_export_store import (
    AgentPackageSourceMissingError,
    AgentPackageVersionMissingError,
    RosterAgentPackageSource,
    package_icon_ids,
)
from services.entities.dsl_entities import make_app_dsl
from services.entities.site_dsl import SiteDsl


def _invite_snapshot(version: AgentConfigSnapshot | None) -> AgentInviteSnapshot | None:
    """Project a loaded snapshot into a detached directory value."""
    if version is None:
        return None
    return AgentInviteSnapshot(
        id=version.id,
        agent_id=version.agent_id,
        version=version.version,
        display_version=version.version,
        snapshot_version=version.version,
        summary=version.summary,
        version_note=version.version_note,
        created_by=version.created_by,
        created_at=to_timestamp(version.created_at),
    )


def _invite_option(
    agent: Agent,
    *,
    snapshot: AgentConfigSnapshot | None,
    references: tuple[AgentInviteReference, ...],
    active_config_is_published: bool,
    reference_count: int,
    node_ids: tuple[str, ...],
    tags: list[dict[str, str]],
) -> AgentInviteOption:
    """Detach loaded Agent data, workflow usage and tenant-scoped Agent tags.

    Preconditions: all inputs were loaded within the same tenant scope.
    Postconditions: the result requires no database access for serialization.
    """
    return AgentInviteOption(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        role=agent.role or "",
        icon_type=agent.icon_type.value if agent.icon_type else None,
        icon=agent.icon,
        icon_background=agent.icon_background,
        agent_kind=agent.agent_kind.value,
        scope=agent.scope.value,
        source=agent.source.value,
        app_id=agent.app_id,
        backing_app_id=agent.backing_app_id,
        hidden_app_backed=bool(agent.scope == AgentScope.WORKFLOW_ONLY and agent.backing_app_id),
        workflow_id=agent.workflow_id,
        workflow_node_id=agent.workflow_node_id,
        active_config_snapshot_id=agent.active_config_snapshot_id,
        active_config_snapshot=_invite_snapshot(snapshot),
        active_config_is_published=active_config_is_published,
        status=agent.status.value,
        created_by=agent.created_by,
        updated_by=agent.updated_by,
        archived_by=agent.archived_by,
        archived_at=to_timestamp(agent.archived_at),
        created_at=to_timestamp(agent.created_at),
        updated_at=to_timestamp(agent.updated_at),
        reference_count=reference_count,
        published_reference_count=len(references),
        published_node_reference_count=sum(len(reference.node_ids) for reference in references),
        published_references=references,
        is_in_current_workflow=bool(node_ids),
        in_current_workflow_count=len(node_ids),
        existing_node_ids=node_ids,
        tags=tags,
    )


def load_active_config_is_published_by_agent_id(*, tenant_id: str, agents: list[Agent]) -> dict[str, bool]:
    """Return the stored normal-draft publish state for already tenant-scoped Agents.

    The flag is maintained by write paths against the normal shared draft:
    saves compare the draft content with the active snapshot, while publish
    and version creation paths mark the new active snapshot clean.
    User-scoped debug drafts intentionally do not affect this state.
    """
    agents = [agent for agent in agents if agent.id]
    if not agents:
        return {}

    return {agent.id: bool(agent.active_config_snapshot_id and agent.active_config_is_published) for agent in agents}


def load_published_references_by_agent_id(
    session: Session, *, tenant_id: str, agent_ids: list[str]
) -> dict[str, tuple[AgentInviteReference, ...]]:
    """Detach published workflow references for the supplied tenant's Agents."""
    return {
        agent_id: tuple(
            AgentInviteReference(
                app_id=reference.app.id,
                app_name=reference.app.name,
                app_icon_type=reference.app.icon_type.value if reference.app.icon_type else None,
                app_icon=reference.app.icon,
                app_icon_background=reference.app.icon_background,
                app_mode=str(reference.app.mode),
                app_updated_at=to_timestamp(reference.app.updated_at),
                workflow_id=reference.workflow_id,
                workflow_version=reference.workflow_version,
                node_ids=reference.node_ids,
            )
            for reference in references
        )
        for agent_id, references in load_published_workflows_by_agent_id(
            session, tenant_id=tenant_id, agent_ids=agent_ids
        ).items()
    }


def load_versions_by_id(session: Session, version_ids: list[str]) -> dict[str, AgentConfigSnapshot]:
    """Load the requested snapshots in the caller's session and index them by id."""
    if not version_ids:
        return {}
    versions = session.scalars(select(AgentConfigSnapshot).where(AgentConfigSnapshot.id.in_(version_ids))).all()
    return {version.id: version for version in versions}


def list_invite_options_in_session(
    session: Session,
    *,
    tenant_id: str,
    page: int,
    limit: int,
    keyword: str | None,
    app_id: str | None,
    accessible_agent_ids: set[str] | None,
    tag_ids: tuple[str, ...] = (),
) -> AgentInviteOptionsPage:
    """Read a callable Agent page with all requested Agent tags before pagination.

    Preconditions: the caller owns the session and validated pagination/IDs.
    Postconditions: count, page and detached tags share the same tenant scope;
    absent tags retain the original candidate range. This function never commits.
    """
    stmt = (
        build_roster_agents_stmt(tenant_id=tenant_id, keyword=keyword)
        .where(Agent.active_config_has_model.is_(True), workflow_callable_active_snapshot_filter())
        .order_by(Agent.id)
    )
    if accessible_agent_ids is not None:
        stmt = stmt.where(Agent.id.in_(accessible_agent_ids))
    if tag_ids:
        target_ids = TagRepository.get_target_ids_by_tag_ids("agent", tenant_id, list(tag_ids), session, match_all=True)
        stmt = stmt.where(Agent.agent_kind == AgentKind.DIFY_AGENT, Agent.id.in_(target_ids))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    agents = list(session.scalars(stmt.offset((page - 1) * limit).limit(limit)).all())
    agent_ids = [agent.id for agent in agents]
    tags = TagRepository.load_tags_for_targets(session, tenant_id=tenant_id, tag_type="agent", target_ids=agent_ids)
    versions = load_versions_by_id(
        session, [agent.active_config_snapshot_id for agent in agents if agent.active_config_snapshot_id]
    )
    references = load_published_references_by_agent_id(session, tenant_id=tenant_id, agent_ids=agent_ids)
    counts = load_reference_counts_by_agent_id(session, tenant_id=tenant_id, agent_ids=agent_ids)
    published = load_active_config_is_published_by_agent_id(tenant_id=tenant_id, agents=agents)
    usage_by_agent_id: dict[str, list[str]] = {}
    if app_id and agent_ids:
        draft_workflow = session.scalar(
            select(Workflow)
            .where(
                Workflow.tenant_id == tenant_id, Workflow.app_id == app_id, Workflow.version == Workflow.VERSION_DRAFT
            )
            .limit(1)
        )
        if draft_workflow is not None:
            bindings = session.scalars(
                select(WorkflowAgentNodeBinding).where(
                    WorkflowAgentNodeBinding.tenant_id == tenant_id,
                    WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                    WorkflowAgentNodeBinding.agent_id.in_(agent_ids),
                )
            ).all()
            for binding in bindings:
                if binding.agent_id:
                    usage_by_agent_id.setdefault(binding.agent_id, []).append(binding.node_id)
    data = tuple(
        _invite_option(
            agent,
            snapshot=versions.get(agent.active_config_snapshot_id) if agent.active_config_snapshot_id else None,
            references=references.get(agent.id, ()),
            active_config_is_published=published.get(agent.id, False),
            reference_count=counts.get(agent.id, 0),
            node_ids=tuple(usage_by_agent_id.get(agent.id, ())),
            tags=tags.get(agent.id, []),
        )
        for agent in agents
    )
    return AgentInviteOptionsPage(data=data, page=page, limit=limit, total=total, has_more=page * limit < total)


class SQLAlchemyAgentRosterRepository:
    """Load tenant-owned Agent directory and export records within bounded reads."""

    def __init__(self, *, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def list_invite_options(
        self,
        context: RequestContext,
        *,
        page: int,
        limit: int,
        keyword: str | None,
        app_id: str | None,
        accessible_agent_ids: set[str] | None,
        tag_ids: tuple[str, ...] = (),
    ) -> AgentInviteOptionsPage:
        """Return the admitted tenant's tagged, visible callable Agents.

        Preconditions: all filters are validated; empty tags preserve existing
        candidates. Postconditions: detached records include independent Agent
        tags, all selected IDs match, and the read session has closed.
        """
        with self._session_factory() as session:
            return list_invite_options_in_session(
                session,
                tenant_id=context.active_workspace_id,
                page=page,
                limit=limit,
                keyword=keyword,
                app_id=app_id,
                accessible_agent_ids=accessible_agent_ids,
                tag_ids=tag_ids,
            )

    def load_package_source(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None
    ) -> RosterAgentPackageSource:
        """Read an admitted Agent's configuration, App, Site and resource metadata together.

        An explicit version must be visible in roster history. With no version,
        read the shared draft or fall back to the active snapshot. Missing or
        differently owned sources and versions fail before any storage access.
        Return only detached data after closing the read session.
        """
        with self._session_factory() as session:
            agent, app = self._require_package_source(session, tenant_id=tenant_id, agent_id=agent_id)
            draft = None
            snapshot_id = agent.active_config_snapshot_id
            if version_id is not None:
                snapshot = self._require_visible_snapshot(
                    session, tenant_id=tenant_id, agent=agent, version_id=version_id
                )
                snapshot_id = snapshot.id
                soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
            else:
                draft = find_roster_package_draft(session, tenant_id=tenant_id, agent_id=agent.id)
                if draft is not None:
                    soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
                else:
                    active_snapshot = find_agent_snapshot(
                        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=snapshot_id
                    )
                    if active_snapshot is None:
                        raise AgentPackageVersionMissingError()
                    soul = AgentSoulConfig.model_validate(active_snapshot.config_snapshot_dict)

            app_data = make_app_dsl(app)
            site = app.site_with_session(session=session)
            site_data = SiteDsl.from_site(site) if site is not None else None
            metadata = [app_data["app"]]
            if site_data is not None:
                metadata.append(site_data.model_dump(mode="json"))
            agent_source = read_agent_package_source(
                session,
                agent=agent,
                soul=soul,
                snapshot_id=snapshot_id,
                include_draft=draft is not None,
                additional_icon_ids=package_icon_ids(metadata),
            )
            return RosterAgentPackageSource(app_data=app_data, site=site_data, agent=agent_source)

    def load_yaml_source(self, *, tenant_id: str, agent_id: str, version_id: UUID) -> AgentAppDsl:
        """Read a published roster version for YAML, omitting its file payloads.

        Return portable App, Site, Soul and workspace Skill metadata from one
        bounded session. Missing sources and invisible versions fail before
        plugin discovery, and no storage stream needs to be opened.
        """
        with self._session_factory() as session:
            agent, app = self._require_package_source(session, tenant_id=tenant_id, agent_id=agent_id)
            # The former Agent App DSL path resolved visible versions only for native Agents.
            if agent.agent_kind != AgentKind.DIFY_AGENT:
                raise AgentPackageSourceMissingError()
            snapshot = self._require_visible_snapshot(session, tenant_id=tenant_id, agent=agent, version_id=version_id)
            workspace_skills = read_package_workspace_skills(
                session, tenant_id=tenant_id, agent_id=agent.id, snapshot_id=snapshot.id, include_draft=False
            )
            package_ref = "agent_1"
            package = make_portable_agent_package(
                agent, AgentSoulConfig.model_validate(snapshot.config_snapshot_dict), workspace_skills=workspace_skills
            )
            app_dsl = make_agent_app_dsl(app, package_ref=package_ref, packages={package_ref: package}, dependencies=[])
            if (site := app.site_with_session(session=session)) is not None:
                app_dsl.site = SiteDsl.from_site(site)
            return app_dsl

    @staticmethod
    def _require_package_source(session: Session, *, tenant_id: str, agent_id: str) -> tuple[Agent, App]:
        """Resolve an active Roster Agent and App in a caller-owned read, or fail."""
        source = find_roster_package_source(session, tenant_id=tenant_id, agent_id=agent_id)
        if source is None:
            raise AgentPackageSourceMissingError()
        return source

    @staticmethod
    def _require_visible_snapshot(
        session: Session, *, tenant_id: str, agent: Agent, version_id: UUID
    ) -> AgentConfigSnapshot:
        """Require a visible snapshot of the already admitted Agent in the same session."""
        snapshot = find_visible_agent_snapshot(session, tenant_id=tenant_id, agent=agent, version_id=str(version_id))
        if snapshot is None:
            raise AgentPackageVersionMissingError()
        return snapshot
