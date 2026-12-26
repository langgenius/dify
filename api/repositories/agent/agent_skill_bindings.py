"""Read and stage Agent skill bindings in a caller-owned transaction."""

from collections.abc import Mapping, Sequence
from types import MappingProxyType

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from models.agent import Agent, AgentConfigSnapshot
from models.agent_config_entities import AgentSoulConfig
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill, SkillVersion
from models.tools import ToolFile
from services.agent.config_assets_store import SkillIdentity, WorkspaceSkillSelection, WorkspaceSkillSource
from services.agent.dsl_entities import AgentPackageWorkspaceSkill
from services.entities.file_grant_entities import FileContentRecord


def read_workspace_skill_sources(
    session: Session, selection: WorkspaceSkillSelection
) -> tuple[WorkspaceSkillSource, ...]:
    """Select membership and the latest published content together in the caller's transaction.

    Draft bindings ignore the snapshot. Published bindings use the requested snapshot,
    falling back to the active one only if no ID was supplied. Skip incomplete owner
    chains. Return plain metadata in Skill name order without opening any archives.
    """
    tenant_id = selection.tenant_id
    binding = AgentSkillBinding if selection.include_draft else AgentSkillBindingSnapshot
    statement = (
        select(Skill, SkillVersion, ToolFile, binding.priority)
        .options(
            load_only(Skill.name, Skill.display_name, Skill.description),
            load_only(SkillVersion.manifest, SkillVersion.archive_size, SkillVersion.hash_code),
            load_only(ToolFile.name, ToolFile.size, ToolFile.mimetype, ToolFile.file_key),
        )
        .select_from(binding)
        .join(Agent, Agent.id == binding.agent_id)
        .join(Skill, Skill.id == binding.skill_id)
        .join(
            SkillVersion, (SkillVersion.id == Skill.latest_published_version_id) & (SkillVersion.skill_id == Skill.id)
        )
        .join(ToolFile, ToolFile.id == SkillVersion.archive_tool_file_id)
        .where(
            binding.tenant_id == tenant_id,
            binding.agent_id == selection.agent_id,
            Agent.tenant_id == tenant_id,
            Skill.tenant_id == tenant_id,
            ToolFile.tenant_id == tenant_id,
        )
        .order_by(Skill.name)
    )
    if not selection.include_draft:
        snapshot = selection.config_snapshot_id
        if snapshot is None:
            snapshot = Agent.active_config_snapshot_id
        statement = statement.where(AgentSkillBindingSnapshot.config_snapshot_id == snapshot)
    return tuple(
        WorkspaceSkillSource(
            skill_id=skill.id,
            version_id=version.id,
            tool_file_id=file.id,
            archive=FileContentRecord(
                name=file.name or "", size=file.size, mime_type=file.mimetype, storage_key=file.file_key
            ),
            priority=priority,
            archive_size=version.archive_size,
            hash=version.hash_code,
            published=SkillIdentity.from_manifest(
                name=version.manifest.name,
                display_name=version.manifest.display_name,
                description=version.manifest.description,
            ),
            current=SkillIdentity(skill.name, skill.display_name, skill.description),
        )
        for skill, version, file, priority in session.execute(statement)
    )


def exported_shared_skills(session: Session, *, agent: Agent, snapshot: AgentConfigSnapshot) -> dict[str, str]:
    """The id of each shared skill an export of ``snapshot`` shows, by the name it shows, in order.

    These are the published ones, by published name, without those that share a name with a skill of the Agent's own.
    """
    selection = WorkspaceSkillSelection(
        tenant_id=agent.tenant_id, agent_id=agent.id, include_draft=False, config_snapshot_id=snapshot.id
    )
    soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
    own = {skill.name for skill in soul.config_skills if not skill.is_missing}
    sources = sorted(read_workspace_skill_sources(session, selection), key=lambda source: source.priority)
    shown = {(source.published or source.current).name: source.skill_id for source in sources}
    return {name: skill_id for name, skill_id in shown.items() if name not in own}


def agent_bindings_are_published(session: Session, *, agent: Agent, snapshot_id: str) -> bool:
    """Whether the draft uses the same shared skills, in the same order, as the published version ``snapshot_id``."""
    draft = select(AgentSkillBinding.skill_id, AgentSkillBinding.priority).where(
        AgentSkillBinding.tenant_id == agent.tenant_id, AgentSkillBinding.agent_id == agent.id
    )
    published = select(AgentSkillBindingSnapshot.skill_id, AgentSkillBindingSnapshot.priority).where(
        AgentSkillBindingSnapshot.tenant_id == agent.tenant_id,
        AgentSkillBindingSnapshot.agent_id == agent.id,
        AgentSkillBindingSnapshot.config_snapshot_id == snapshot_id,
    )
    return {tuple(row) for row in session.execute(draft)} == {tuple(row) for row in session.execute(published)}


def publish_agent_bindings(session: Session, *, tenant_id: str, agent_id: str, snapshot_id: str, user_id: str) -> None:
    """Stage the tenant-scoped skill bindings; the caller owns commit and rollback."""
    draft_bindings = list(
        session.scalars(
            select(AgentSkillBinding)
            .where(
                AgentSkillBinding.tenant_id == tenant_id,
                AgentSkillBinding.agent_id == agent_id,
            )
            .order_by(AgentSkillBinding.priority, AgentSkillBinding.created_at, AgentSkillBinding.id)
        )
    )
    session.query(AgentSkillBindingSnapshot).filter(
        AgentSkillBindingSnapshot.tenant_id == tenant_id,
        AgentSkillBindingSnapshot.agent_id == agent_id,
        AgentSkillBindingSnapshot.config_snapshot_id == snapshot_id,
    ).delete(synchronize_session=False)
    for binding in draft_bindings:
        session.add(
            AgentSkillBindingSnapshot(
                tenant_id=tenant_id,
                agent_id=agent_id,
                config_snapshot_id=snapshot_id,
                skill_id=binding.skill_id,
                priority=binding.priority,
                created_by=user_id,
            )
        )
    session.flush()


def copy_agent_bindings(
    session: Session,
    *,
    tenant_id: str,
    source_agent_id: str,
    source_snapshot_id: str,
    target_agent_id: str,
    user_id: str,
    target_snapshot_id: str | None = None,
    source_include_draft: bool = False,
) -> None:
    """Stage the tenant-scoped skill bindings; the caller owns commit and rollback."""
    if source_include_draft:
        source_bindings = list(
            session.scalars(
                select(AgentSkillBinding)
                .where(
                    AgentSkillBinding.tenant_id == tenant_id,
                    AgentSkillBinding.agent_id == source_agent_id,
                )
                .order_by(AgentSkillBinding.priority, AgentSkillBinding.created_at)
            )
        )
    else:
        source_bindings = list(
            session.scalars(
                select(AgentSkillBindingSnapshot)
                .where(
                    AgentSkillBindingSnapshot.tenant_id == tenant_id,
                    AgentSkillBindingSnapshot.agent_id == source_agent_id,
                    AgentSkillBindingSnapshot.config_snapshot_id == source_snapshot_id,
                )
                .order_by(AgentSkillBindingSnapshot.priority, AgentSkillBindingSnapshot.created_at)
            )
        )
        # Older installations may have published Agents without the
        # binding snapshot table populated yet. Preserve their current
        # binding set until the migration/backfill has run.
        if not source_bindings:
            source_bindings = list(
                session.scalars(
                    select(AgentSkillBinding)
                    .where(
                        AgentSkillBinding.tenant_id == tenant_id,
                        AgentSkillBinding.agent_id == source_agent_id,
                    )
                    .order_by(AgentSkillBinding.priority, AgentSkillBinding.created_at)
                )
            )
    session.query(AgentSkillBinding).filter(
        AgentSkillBinding.tenant_id == tenant_id,
        AgentSkillBinding.agent_id == target_agent_id,
    ).delete(synchronize_session=False)
    if target_snapshot_id is not None:
        session.query(AgentSkillBindingSnapshot).filter(
            AgentSkillBindingSnapshot.tenant_id == tenant_id,
            AgentSkillBindingSnapshot.agent_id == target_agent_id,
            AgentSkillBindingSnapshot.config_snapshot_id == target_snapshot_id,
        ).delete(synchronize_session=False)

    for priority, binding in enumerate(source_bindings):
        session.add(
            AgentSkillBinding(
                tenant_id=tenant_id,
                agent_id=target_agent_id,
                skill_id=binding.skill_id,
                priority=priority,
                created_by=user_id,
            )
        )
        if target_snapshot_id is not None:
            session.add(
                AgentSkillBindingSnapshot(
                    tenant_id=tenant_id,
                    agent_id=target_agent_id,
                    config_snapshot_id=target_snapshot_id,
                    skill_id=binding.skill_id,
                    priority=priority,
                    created_by=user_id,
                )
            )
    session.flush()


def read_package_workspace_skills(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    snapshot_id: str | None,
    include_draft: bool,
) -> list[AgentPackageWorkspaceSkill]:
    """Read detached workspace skill metadata for the tenant's selected package version.

    The caller owns the session and has resolved an admitted Agent source.
    An empty draft binding set falls back to its selected published snapshot
    when one exists; otherwise the result is empty. No rows are mutated.
    """
    if include_draft:
        rows = list(
            session.execute(
                select(AgentSkillBinding, Skill)
                .join(Skill, Skill.id == AgentSkillBinding.skill_id)
                .where(AgentSkillBinding.tenant_id == tenant_id, AgentSkillBinding.agent_id == agent_id)
                .order_by(AgentSkillBinding.priority)
            )
        )
        if rows or not snapshot_id:
            return [
                AgentPackageWorkspaceSkill(
                    name=skill.name,
                    display_name=skill.display_name,
                    description=skill.description,
                    priority=binding.priority,
                )
                for binding, skill in rows
            ]
    if snapshot_id:
        rows = list(
            session.execute(
                select(AgentSkillBindingSnapshot, Skill)
                .join(Skill, Skill.id == AgentSkillBindingSnapshot.skill_id)
                .where(
                    AgentSkillBindingSnapshot.tenant_id == tenant_id,
                    AgentSkillBindingSnapshot.agent_id == agent_id,
                    AgentSkillBindingSnapshot.config_snapshot_id == snapshot_id,
                )
                .order_by(AgentSkillBindingSnapshot.priority)
            )
        )
    else:
        return []
    return [
        AgentPackageWorkspaceSkill(
            name=skill.name,
            display_name=skill.display_name,
            description=skill.description,
            priority=binding.priority,
        )
        for binding, skill in rows
    ]


def restore_package_workspace_skill_bindings(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    snapshot_id: str,
    workspace_skills: Sequence[AgentPackageWorkspaceSkill],
    account_id: str,
    kept: Mapping[str, str] = MappingProxyType({}),
) -> tuple[str, ...]:
    """Stage tenant-scoped draft and snapshot skill bindings for an imported Agent.

    Preconditions: ``session`` is an open caller-owned transaction and ``agent_id`` /
    ``snapshot_id`` have already been flushed in ``tenant_id``. ``kept`` has the ids of skills the Agent already uses,
    by the name its export shows; they stay bound whatever they are called now.
    Postconditions: stages ``AgentSkillBinding`` and ``AgentSkillBindingSnapshot`` rows
    for each matching tenant Skill in priority order using database equality collation
    semantics, and returns missing Skill names in that same order. Does not commit the
    caller's transaction.
    """
    ordered_skills = sorted(workspace_skills, key=lambda item: item.priority)
    if not ordered_skills:
        return ()
    requested_names = list({item.name for item in ordered_skills})
    matched_rows = session.scalars(
        select(Skill).where(Skill.tenant_id == tenant_id, Skill.name.in_(requested_names))
    ).all()
    skill_ids_by_name: dict[str, str] = {}
    for skill in matched_rows:
        skill_ids_by_name.setdefault(skill.name, skill.id)

    missing_names: list[str] = []
    for workspace_skill in ordered_skills:
        skill_id = kept.get(workspace_skill.name) or skill_ids_by_name.get(workspace_skill.name)
        if skill_id is None and matched_rows:
            skill_id = session.scalar(
                select(Skill.id).where(Skill.tenant_id == tenant_id, Skill.name == workspace_skill.name).limit(1)
            )
        if skill_id is None:
            missing_names.append(workspace_skill.name)
        else:
            session.add(
                AgentSkillBinding(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    skill_id=skill_id,
                    priority=workspace_skill.priority,
                    created_by=account_id,
                )
            )
            session.add(
                AgentSkillBindingSnapshot(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    config_snapshot_id=snapshot_id,
                    skill_id=skill_id,
                    priority=workspace_skill.priority,
                    created_by=account_id,
                )
            )
    return tuple(missing_names)
