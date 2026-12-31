"""Persist backing Agents and resolve their runtime Apps in a caller-owned session."""

from datetime import datetime

from psycopg2.errors import StringDataRightTruncation
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from constants.model_template import default_app_templates
from libs.emoji_normalization import normalize_icon_for_storage
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    WORKFLOW_ONLY_AGENT_SOURCES,
    Agent,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.agent_soul_state import agent_soul_has_model
from models.enums import AppStatus
from models.model import App, AppMode, AppModelConfig, IconType
from repositories.agent.agent_debug_conversations import get_or_create_agent_debug_conversation
from repositories.agent.agent_drafts import create_composer_snapshot
from repositories.file.upload_file_repository import (
    lock_added_upload_file_references,
    lock_and_validate_owned_upload_files_in_session,
)
from services.errors.app import AgentAppMetadataTooLongError


def raise_for_agent_identity_truncation(error: DataError) -> None:
    """Translate a rejected Agent identity write only for a narrower deployed column.

    Leave other data errors for the caller to re-raise. The driver does not
    identify the offending field and its exception includes submitted values.
    """
    if isinstance(error.orig, StringDataRightTruncation):
        raise AgentAppMetadataTooLongError(
            "An Agent field is too long. Shorten the name, role, icon or icon background."
        ) from None


def flush_agent_identity(session: Session) -> None:
    """Flush a staged identity in the caller's transaction, translating only truncation.

    The caller retains commit and rollback ownership, including after a failed flush.
    """
    try:
        session.flush()
    except DataError as exc:
        raise_for_agent_identity_truncation(exc)
        raise


def create_hidden_backing_app(
    session: Session,
    *,
    tenant_id: str,
    account_id: str | None,
    name: str,
    description: str = "",
    icon_type: str | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
) -> App:
    """Create an internal Agent App used only to back a workflow-only Agent.

    This deliberately bypasses AppService.create_app because that public
    creation path also creates a roster Agent. Inline Agents need App runtime
    infrastructure for chat/logs/monitoring, but must stay hidden from the
    workspace Agent Roster until explicitly saved to roster. Flushes the App
    and its model config in the caller's transaction.
    """

    app_template = dict(default_app_templates[AppMode.AGENT]["app"])
    app = App(**app_template)
    app.name = name
    app.description = description or ""
    app.mode = AppMode.AGENT
    app.icon_type = IconType(icon_type) if icon_type else IconType.EMOJI
    app.icon = normalize_icon_for_storage(app.icon_type, icon)
    app.icon_background = icon_background
    app.tenant_id = tenant_id
    app.enable_site = False
    app.enable_api = False
    app.api_rph = 0
    app.api_rpm = 0
    app.max_active_requests = None
    app.created_by = account_id
    app.maintainer = account_id
    app.updated_by = account_id
    session.add(app)
    session.flush()

    if app.icon_type == IconType.IMAGE and app.icon:
        lock_and_validate_owned_upload_files_in_session(session, tenant_id=tenant_id, upload_file_ids=(app.icon,))

    app_model_config = AppModelConfig(app_id=app.id, created_by=account_id, updated_by=account_id)
    session.add(app_model_config)
    session.flush()
    app.app_model_config_id = app_model_config.id
    session.flush()
    return app


def create_workflow_only_agent(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    workflow_id: str,
    node_id: str,
    account_id: str,
    agent_soul: AgentSoulConfig,
    name: str | None = None,
    description: str = "",
    role: str = "",
    icon_type: AgentIconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
) -> tuple[Agent, AgentConfigSnapshot]:
    """Stage an inline Agent, its hidden App, and its initial published version.

    The caller supplies a tenant-owned workflow node and retains commit or
    rollback ownership. Return the Agent and its flushed active snapshot, with
    the new file references locked in this transaction.
    """
    agent_name = name or f"Workflow Agent {node_id}"
    normalized_icon = normalize_icon_for_storage(icon_type, icon)
    backing_app = create_hidden_backing_app(
        session,
        tenant_id=tenant_id,
        account_id=account_id,
        name=agent_name,
        description=description,
        icon_type=icon_type,
        icon=normalized_icon,
        icon_background=icon_background,
    )
    agent = Agent(
        tenant_id=tenant_id,
        name=agent_name,
        description=description,
        role=role,
        icon_type=icon_type,
        icon=normalized_icon,
        icon_background=icon_background,
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        app_id=app_id,
        backing_app_id=backing_app.id,
        workflow_id=workflow_id,
        workflow_node_id=node_id,
        status=AgentStatus.ACTIVE,
        created_by=account_id,
        updated_by=account_id,
    )
    session.add(agent)
    flush_agent_identity(session)
    lock_added_upload_file_references(
        session=session,
        tenant_id=tenant_id,
        image_icon_id=icon if icon_type == AgentIconType.IMAGE and icon else None,
    )
    version = create_composer_snapshot(
        session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        account_id=account_id,
        agent_soul=agent_soul,
        operation=AgentConfigRevisionOperation.CREATE_VERSION,
        version_note=None,
        home_snapshot_id=None,
    )
    agent.active_config_snapshot_id = version.id
    agent.active_config_has_model = agent_soul_has_model(agent_soul)
    agent.active_config_is_published = True
    return agent, version


def ensure_workflow_agent_backing_app(session: Session, *, agent: Agent, account_id: str | None) -> str | None:
    """Return the Agent's runtime App id, staging a hidden App for workflow-only Agents as needed."""
    if agent.scope != AgentScope.WORKFLOW_ONLY or agent.backing_app_id:
        return agent.backing_app_id or agent.app_id
    backing_app = create_hidden_backing_app(
        session,
        tenant_id=agent.tenant_id,
        account_id=account_id or agent.updated_by or agent.created_by,
        name=agent.name,
        description=agent.description,
        icon_type=agent.icon_type,
        icon=agent.icon,
        icon_background=agent.icon_background,
    )
    agent.backing_app_id = backing_app.id
    session.flush()
    return backing_app.id


def get_or_create_agent_build_conversation(
    session: Session, *, tenant_id: str, agent_id: str, account_id: str
) -> str | None:
    """Resolve the active tenant Agent's Build conversation in the caller's transaction.

    Reuse the editor's valid conversation or stage its replacement and any
    missing inline backing App. Return None if the Agent or backing App id
    is unavailable. The caller owns commit and rollback.
    """
    agent = session.scalar(
        select(Agent).where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
            Agent.status == AgentStatus.ACTIVE,
        )
    )
    if agent is None:
        return None
    backing_app_id = ensure_workflow_agent_backing_app(session, agent=agent, account_id=account_id)
    if not backing_app_id:
        return None
    return get_or_create_agent_debug_conversation(
        session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        backing_app_id=backing_app_id,
        account_id=account_id,
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
    )


def _runtime_agent_statement(*, tenant_id: str, agent_id: str) -> Select[tuple[Agent]]:
    """Limit runtime and authorization lookups to active, addressable Agents in this workspace."""
    return select(Agent).where(
        Agent.tenant_id == tenant_id,
        Agent.id == agent_id,
        Agent.status == AgentStatus.ACTIVE,
        or_(
            and_(Agent.scope == AgentScope.ROSTER, Agent.source.in_(APP_BACKED_AGENT_SOURCES)),
            and_(
                Agent.scope == AgentScope.WORKFLOW_ONLY,
                Agent.source.in_(WORKFLOW_ONLY_AGENT_SOURCES),
                Agent.workflow_id.is_not(None),
                Agent.workflow_node_id.is_not(None),
            ),
        ),
    )


def find_runtime_resolvable_agent(session: Session, *, tenant_id: str, agent_id: str) -> Agent | None:
    """Read an eligible Agent for authorization without loading or creating its runtime App."""
    return session.scalar(_runtime_agent_statement(tenant_id=tenant_id, agent_id=agent_id))


def _runtime_agent_and_app(session: Session, *, tenant_id: str, agent_id: str) -> tuple[Agent, App | None] | None:
    """Load both owners together, retaining eligible inline Agents that still need a hidden App."""
    # An inline Agent's app_id belongs to the parent workflow. Only roster
    # Agents may fall back to their public App when backing_app_id is absent.
    runtime_app_id = func.coalesce(Agent.backing_app_id, case((Agent.scope == AgentScope.ROSTER, Agent.app_id)))
    stmt = (
        _runtime_agent_statement(tenant_id=tenant_id, agent_id=agent_id)
        .add_columns(App)
        .outerjoin(
            App,
            and_(
                App.id == runtime_app_id,
                App.tenant_id == Agent.tenant_id,
                App.mode == AppMode.AGENT,
                App.status == AppStatus.NORMAL,
            ),
        )
    )
    row = session.execute(stmt).one_or_none()
    return (row[0], row[1]) if row is not None else None


def find_existing_agent_runtime_app(session: Session, *, tenant_id: str, agent_id: str) -> tuple[Agent, App] | None:
    """Read an eligible Agent and its normal runtime App without provisioning a missing App."""
    target = _runtime_agent_and_app(session, tenant_id=tenant_id, agent_id=agent_id)
    if target is None or target[1] is None:
        return None
    return target[0], target[1]


def resolve_agent_runtime_app(session: Session, *, tenant_id: str, agent_id: str) -> tuple[Agent, App] | None:
    """Return the eligible Agent and its runtime App, provisioning a missing inline App if needed.

    The caller supplies a session with no unrelated writes. Only newly created
    hidden Apps are committed here. Recheck both owners across that commit.
    """
    target = _runtime_agent_and_app(session, tenant_id=tenant_id, agent_id=agent_id)
    if target is None:
        return None
    agent, app = target
    if app is not None:
        return agent, app
    if agent.scope != AgentScope.WORKFLOW_ONLY or agent.backing_app_id:
        return None
    ensure_workflow_agent_backing_app(session, agent=agent, account_id=agent.updated_by or agent.created_by)
    session.commit()
    return find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)


def sync_backing_agent_identity(
    agent: Agent | None,
    *,
    account_id: str,
    updated_at: datetime,
    name: str | None = None,
    description: str | None = None,
    role: str | None = None,
    icon_type: IconType | str | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
) -> None:
    """Mirror supplied App identity fields on the resolved roster Agent in the caller's transaction.

    An unbound App has no identity to sync. Omitted fields preserve their values,
    including the role, which an explicit empty string clears. The Soul is unchanged.
    """
    if agent is None:
        return
    if name is not None:
        agent.name = name
    if description is not None:
        agent.description = description
    if role is not None:
        agent.role = role
    if icon_type is not None:
        agent.icon_type = AgentIconType(icon_type)
    if icon is not None:
        agent.icon = normalize_icon_for_storage(agent.icon_type, icon)
    if icon_background is not None:
        agent.icon_background = icon_background
    agent.updated_by = account_id
    agent.updated_at = updated_at


def create_backing_agent_for_app(
    session: Session,
    *,
    tenant_id: str,
    account_id: str,
    app_id: str,
    name: str,
    description: str = "",
    role: str = "",
    icon_type: AgentIconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
    source: AgentSource = AgentSource.AGENT_APP,
    initial_soul: AgentSoulConfig | None = None,
    revision_operation: AgentConfigRevisionOperation = AgentConfigRevisionOperation.CREATE_VERSION,
) -> Agent:
    """Stage the backing Agent, initial snapshot, revision and Build conversation for a resolved App.

    Importers may supply a Soul and source. An absent Soul seeds an empty
    configuration. The caller commits or rolls back all rows with the App.
    """
    soul = initial_soul or AgentSoulConfig()
    normalized_icon = normalize_icon_for_storage(icon_type, icon)
    agent = Agent(
        tenant_id=tenant_id,
        name=name,
        description=description,
        role=role,
        icon_type=icon_type,
        icon=normalized_icon,
        icon_background=icon_background,
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=source,
        status=AgentStatus.ACTIVE,
        app_id=app_id,
        backing_app_id=app_id,
        created_by=account_id,
        updated_by=account_id,
    )
    session.add(agent)
    flush_agent_identity(session)

    lock_added_upload_file_references(
        session=session,
        tenant_id=tenant_id,
        image_icon_id=icon if icon_type == AgentIconType.IMAGE else None,
        current=soul.model_dump(mode="json"),
    )

    version = AgentConfigSnapshot(
        tenant_id=tenant_id,
        agent_id=agent.id,
        version=1,
        config_snapshot=soul,
        home_snapshot_id=None,
        summary=agent.description or None,
        created_by=account_id,
    )
    session.add(version)
    session.flush()

    revision = AgentConfigRevision(
        tenant_id=tenant_id,
        agent_id=agent.id,
        current_snapshot_id=version.id,
        revision=1,
        operation=revision_operation,
        created_by=account_id,
    )
    session.add(revision)
    agent.active_config_snapshot_id = version.id
    agent.active_config_has_model = agent_soul_has_model(soul)
    agent.active_config_is_published = False
    session.flush()
    get_or_create_agent_debug_conversation(
        session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        backing_app_id=app_id,
        account_id=account_id,
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
    )
    return agent
