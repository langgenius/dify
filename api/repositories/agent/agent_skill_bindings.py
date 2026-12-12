"""Read and stage Agent skill bindings in a caller-owned transaction."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill
from services.agent.dsl_entities import AgentPackageWorkspaceSkill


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
) -> tuple[str, ...]:
    """Stage tenant-scoped draft and snapshot skill bindings for an imported Agent.

    Preconditions: ``session`` is an open caller-owned transaction and ``agent_id`` /
    ``snapshot_id`` have already been flushed in ``tenant_id``.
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
        skill_id = skill_ids_by_name.get(workspace_skill.name)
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
