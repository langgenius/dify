"""Detached, tenant-scoped release facts for the Agent Call catalog.

The consumer supplies separately authorized cohorts. These reads never grant
permission, contact a peer, read a draft, or return raw configuration/credentials.
Native names are current display metadata; capability fields come from the
identified immutable configuration. External Cards keep the workspace name
and take provider metadata from approved revisions.
"""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import sqlalchemy as sa
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    OnErrorOmit,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import (
    PUBLISH_VISIBLE_APP_BACKED_REVISION_OPERATIONS,
    workflow_callable_active_snapshot_filter,
)
from libs.helper import escape_like_pattern
from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from models.skill import AgentSkillBindingSnapshot
from services.agent_call_targets.contracts import (
    CallAgentCard,
    CallAgentInput,
    CallAgentSkill,
    CatalogPage,
    CatalogTarget,
    TargetReadError,
    TargetState,
)
from services.agent_calls.contracts import Target, TargetKind


@dataclass(frozen=True, slots=True)
class _NativeVersion:
    id: str
    agent_id: str
    version: int
    summary: str | None
    payload: str | None


def _uuid(value: str) -> str | None:
    try:
        return str(UUID(value))
    except ValueError:
        return None


def _optional_card_value(value: object, handler: ValidatorFunctionWrapHandler) -> object:
    """Retain valid legacy fields independently. A malformed optional field supplies no display value."""
    try:
        return handler(value)
    except ValidationError:
        return None


type _CardValue[T] = Annotated[T | None, WrapValidator(_optional_card_value)]


class _StoredSkill(BaseModel):
    """Only skills with a valid identity are eligible for the public catalog."""

    model_config = ConfigDict(strict=True, extra="ignore")

    id: str
    name: str
    description: _CardValue[str] = None
    examples: _CardValue[list[str]] = None
    input_modes: _CardValue[list[str]] = Field(None, alias="inputModes")
    output_modes: _CardValue[list[str]] = Field(None, alias="outputModes")


class _StoredCard(BaseModel):
    """Read the approved revision's display fields without requiring modern wire-only fields."""

    model_config = ConfigDict(strict=True, extra="ignore")

    name: _CardValue[str] = None
    description: _CardValue[str] = None
    version: _CardValue[str] = None
    input_modes: _CardValue[list[str]] = Field(None, alias="defaultInputModes")
    output_modes: _CardValue[list[str]] = Field(None, alias="defaultOutputModes")
    skills: _CardValue[list[OnErrorOmit[_StoredSkill]]] = None


@dataclass(frozen=True, slots=True)
class _ExternalVersion:
    id: str
    agent_id: str
    card: _StoredCard | None
    secret_cleared: bool
    auth_type: str
    has_credential: bool


def _read_card(value: object) -> _StoredCard | None:
    """Validate untrusted revision JSON once before handing it to the catalog."""
    try:
        return _StoredCard.model_validate(value)
    except ValidationError:
        return None


def _strings(value: list[str] | None) -> tuple[str, ...]:
    """Deduplicate a validated flat list in provider order, treating an omitted field as empty."""
    return tuple(dict.fromkeys(value or ()))


def _external_card(name: str, version: _ExternalVersion) -> CallAgentCard | None:
    """Project the scoped stored Card. Invalid envelopes are unavailable and cannot expose raw fields."""
    card = version.card
    if card is None:
        return None
    provider_name = (card.name or "").strip()
    description = card.description or ""
    if provider_name:
        description = "\n".join(filter(None, (description, f"Provider name: {provider_name}")))
    return CallAgentCard(
        name=name,
        description=description,
        version_id=version.id,
        version=card.version or None,
        input_modes=_strings(card.input_modes),
        output_modes=_strings(card.output_modes),
        skills=tuple(
            CallAgentSkill(
                id=skill.id,
                name=skill.name,
                description=skill.description or "",
                examples=_strings(skill.examples),
                input_modes=_strings(skill.input_modes),
                output_modes=_strings(skill.output_modes),
            )
            for skill in card.skills or ()
        ),
    )


def _native_card(name: str, version: _NativeVersion, binding_ids: tuple[str, ...]) -> CallAgentCard | None:
    """Read safe declarations from this exact release, with no draft or mutable Skill fallback."""
    try:
        soul = AgentSoulConfig.model_validate_json(version.payload or "{}")
    except (ValidationError, ValueError):
        return None
    skills = tuple(
        CallAgentSkill(id=f"config:{ref.name}", name=ref.name, description=ref.description)
        for ref in soul.config_skills
        if not ref.is_missing
    )
    # Published bindings freeze identity, not the current workspace Skill label.
    skills += tuple(CallAgentSkill(id=identifier, name=identifier) for identifier in binding_ids)
    inputs = tuple(CallAgentInput(item.name, item.type, item.required, item.name) for item in soul.app_variables)
    file_input = any(item.type in {"file", "file-list", "files"} for item in soul.app_variables)
    return CallAgentCard(
        name=name,
        description=version.summary or "",
        version_id=version.id,
        version=str(version.version),
        input_modes=("text/plain", "application/octet-stream") if file_input else ("text/plain",),
        output_modes=("text/plain",),
        skills=skills,
        inputs=inputs,
    )


class SQLAlchemyAgentCallTargetStore:
    """Own bounded read sessions and detach only safe target facts for an admitted tenant."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    def list_candidates(
        self,
        *,
        tenant_id: str,
        parent_agent_id: str | None,
        dify_ids: tuple[str, ...] | None,
        external_ids: tuple[str, ...] | None,
        kind: TargetKind | None,
        keyword: str,
        page: int,
        limit: int,
    ) -> CatalogPage:
        """Filter both authorized cohorts before one stable SQL pagination and lookahead."""
        if kind == TargetKind.TEMPORARY:
            return CatalogPage((), False)
        common = (
            Agent.tenant_id == tenant_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.status == AgentStatus.ACTIVE,
        )
        native = (
            sa.select(
                Agent.id.label("id"),
                sa.literal(TargetKind.DIFY.value).label("kind"),
                Agent.name.label("name"),
                AgentConfigSnapshot.id.label("version_id"),
            )
            .join(
                AgentConfigSnapshot,
                sa.and_(
                    AgentConfigSnapshot.id == Agent.active_config_snapshot_id,
                    AgentConfigSnapshot.agent_id == Agent.id,
                    AgentConfigSnapshot.tenant_id == Agent.tenant_id,
                ),
            )
            .where(
                *common,
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.active_config_has_model.is_(True),
                workflow_callable_active_snapshot_filter(),
            )
        )
        external = (
            sa.select(
                Agent.id.label("id"),
                sa.literal(TargetKind.EXTERNAL.value).label("kind"),
                Agent.name.label("name"),
                ExternalAgentConnectionRevision.id.label("version_id"),
            )
            .join(
                ExternalAgentHead,
                sa.and_(ExternalAgentHead.agent_id == Agent.id, ExternalAgentHead.tenant_id == Agent.tenant_id),
            )
            .join(
                ExternalAgentConnectionRevision,
                sa.and_(
                    ExternalAgentConnectionRevision.id == ExternalAgentHead.active_connection_revision_id,
                    ExternalAgentConnectionRevision.agent_id == Agent.id,
                    ExternalAgentConnectionRevision.tenant_id == Agent.tenant_id,
                ),
            )
            .where(
                *common,
                Agent.agent_kind == AgentKind.EXTERNAL_A2A,
                ExternalAgentHead.enabled.is_(True),
                ExternalAgentHead.deleted_at.is_(None),
                ExternalAgentConnectionRevision.secret_cleared_at.is_(None),
                sa.or_(
                    ExternalAgentConnectionRevision.auth_type == "none",
                    ExternalAgentConnectionRevision.credential_ciphertext.is_not(None),
                ),
            )
        )
        if parent_agent_id is not None:
            native, external = native.where(Agent.id != parent_agent_id), external.where(Agent.id != parent_agent_id)
        if keyword:
            search = Agent.name.ilike(f"%{escape_like_pattern(keyword)}%", escape="\\")
            native, external = native.where(search), external.where(search)
        if dify_ids is not None:
            native = native.where(Agent.id.in_(tuple(value for value in dify_ids if _uuid(value) is not None)))
        if external_ids is not None:
            external = external.where(Agent.id.in_(tuple(value for value in external_ids if _uuid(value) is not None)))
        query = (
            native
            if kind == TargetKind.DIFY
            else external
            if kind == TargetKind.EXTERNAL
            else native.union_all(external)
        ).subquery()
        statement = (
            sa.select(query.c.id, query.c.kind, query.c.name, query.c.version_id)
            .order_by(sa.func.lower(query.c.name), query.c.id, query.c.kind)
            .offset((page - 1) * limit)
            .limit(limit + 1)
        )
        try:
            with self._sessions() as session:
                rows = session.execute(statement).all()
                items = tuple(
                    CatalogTarget(Target(TargetKind(row.kind), row.id), TargetState.AVAILABLE, row.name, row.version_id)
                    for row in rows[:limit]
                )
                return CatalogPage(items, len(rows) > limit)
        except (SQLAlchemyError, ValueError) as exc:
            raise TargetReadError from exc

    def get_targets(
        self,
        *,
        tenant_id: str,
        targets: tuple[Target, ...],
        with_card: bool = False,
        pinned_version: str | None = None,
    ) -> tuple[CatalogTarget, ...]:
        """Resolve exact identities independently of listing filters; only a successful scoped read proves deletion."""
        with self._sessions() as session:
            return self.read_targets_in_session(
                session, tenant_id=tenant_id, targets=targets, with_card=with_card, pinned_version=pinned_version
            )

    @classmethod
    def read_targets_in_session(
        cls,
        session: Session,
        *,
        tenant_id: str,
        targets: tuple[Target, ...],
        with_card: bool = False,
        pinned_version: str | None = None,
    ) -> tuple[CatalogTarget, ...]:
        """Detach exact target facts using the caller's current read or write transaction."""
        if not targets:
            return ()
        if pinned_version is not None and len(targets) != 1:
            raise TargetReadError("A pinned version requires exactly one target.")
        identifiers = tuple(dict.fromkeys(value for target in targets if (value := _uuid(target.id)) is not None))
        try:
            agents = {
                agent.id: agent
                for agent in session.scalars(
                    sa.select(Agent).where(Agent.tenant_id == tenant_id, Agent.id.in_(identifiers))
                )
            }
            native_ids = tuple(agent.id for agent in agents.values() if agent.agent_kind == AgentKind.DIFY_AGENT)
            version_ids = tuple(
                dict.fromkeys(
                    [agent.active_config_snapshot_id for agent in agents.values() if agent.active_config_snapshot_id]
                    + (
                        [_uuid(pinned_version)]
                        if pinned_version is not None and _uuid(pinned_version) is not None
                        else []
                    )
                )
            )
            versions = {
                (agent_id, identifier): _NativeVersion(identifier, agent_id, version, summary, payload)
                for identifier, agent_id, version, summary, payload in session.execute(
                    sa.select(
                        AgentConfigSnapshot.id,
                        AgentConfigSnapshot.agent_id,
                        AgentConfigSnapshot.version,
                        AgentConfigSnapshot.summary,
                        sa.cast(AgentConfigSnapshot.config_snapshot, sa.Text),
                    ).where(
                        AgentConfigSnapshot.tenant_id == tenant_id,
                        AgentConfigSnapshot.agent_id.in_(native_ids),
                        AgentConfigSnapshot.id.in_(version_ids),
                    )
                )
            }
            published = set(
                session.execute(
                    sa.select(AgentConfigRevision.agent_id, AgentConfigRevision.current_snapshot_id).where(
                        AgentConfigRevision.tenant_id == tenant_id,
                        AgentConfigRevision.agent_id.in_(native_ids),
                        AgentConfigRevision.current_snapshot_id.in_(version_ids),
                        AgentConfigRevision.operation.in_(PUBLISH_VISIBLE_APP_BACKED_REVISION_OPERATIONS),
                    )
                ).tuples()
            )
            bindings: dict[tuple[str, str], list[str]] = {}
            if with_card:
                for agent_id, version_id, skill_id in session.execute(
                    sa.select(
                        AgentSkillBindingSnapshot.agent_id,
                        AgentSkillBindingSnapshot.config_snapshot_id,
                        AgentSkillBindingSnapshot.skill_id,
                    )
                    .where(
                        AgentSkillBindingSnapshot.tenant_id == tenant_id,
                        AgentSkillBindingSnapshot.agent_id.in_(native_ids),
                        AgentSkillBindingSnapshot.config_snapshot_id.in_(version_ids),
                    )
                    .order_by(AgentSkillBindingSnapshot.priority, AgentSkillBindingSnapshot.id)
                ):
                    bindings.setdefault((agent_id, version_id), []).append(skill_id)
            heads: dict[str, ExternalAgentHead] = {}
            revisions: dict[str, _ExternalVersion] = {}
            # One statement keeps enabled/deleted/current-epoch facts and
            # their approved Card coherent under READ COMMITTED.
            for head, identifier, card, cleared, auth_type, credential in session.execute(
                sa.select(
                    ExternalAgentHead,
                    ExternalAgentConnectionRevision.id,
                    ExternalAgentConnectionRevision.agent_card,
                    ExternalAgentConnectionRevision.secret_cleared_at,
                    ExternalAgentConnectionRevision.auth_type,
                    ExternalAgentConnectionRevision.credential_ciphertext.is_not(None),
                )
                .outerjoin(
                    ExternalAgentConnectionRevision,
                    sa.and_(
                        ExternalAgentHead.active_connection_revision_id == ExternalAgentConnectionRevision.id,
                        ExternalAgentHead.agent_id == ExternalAgentConnectionRevision.agent_id,
                        ExternalAgentHead.tenant_id == ExternalAgentConnectionRevision.tenant_id,
                    ),
                )
                .where(
                    ExternalAgentHead.tenant_id == tenant_id,
                    ExternalAgentHead.agent_id.in_(identifiers),
                )
            ):
                heads[head.agent_id] = head
                if identifier is not None:
                    revisions[head.agent_id] = _ExternalVersion(
                        identifier, head.agent_id, _read_card(card), cleared is not None, auth_type, credential
                    )
            return tuple(
                cls._target(
                    target,
                    agents.get(_uuid(target.id) or ""),
                    versions,
                    published,
                    bindings,
                    heads,
                    revisions,
                    with_card,
                    pinned_version,
                )
                for target in targets
            )
        except (SQLAlchemyError, ValueError) as exc:
            raise TargetReadError from exc

    @staticmethod
    def _target(
        target: Target,
        agent: Agent | None,
        versions: dict[tuple[str, str], _NativeVersion],
        published: set[tuple[str, str | None]],
        bindings: dict[tuple[str, str], list[str]],
        heads: dict[str, ExternalAgentHead],
        revisions: dict[str, _ExternalVersion],
        with_card: bool,
        pinned_version: str | None,
    ) -> CatalogTarget:
        """Classify local lifecycle facts without consulting or inferring user permissions."""
        if _uuid(target.id) is None or target.kind == TargetKind.TEMPORARY:
            return CatalogTarget(target, TargetState.UNAVAILABLE)
        if agent is None:
            return CatalogTarget(target, TargetState.DELETED)
        expected = AgentKind.DIFY_AGENT if target.kind == TargetKind.DIFY else AgentKind.EXTERNAL_A2A
        if agent.agent_kind != expected or agent.scope != AgentScope.ROSTER:
            return CatalogTarget(target, TargetState.UNAVAILABLE)
        if agent.status != AgentStatus.ACTIVE:
            return CatalogTarget(target, TargetState.DELETED, agent.name)
        if target.kind == TargetKind.EXTERNAL:
            head = heads.get(agent.id)
            if head is not None and head.deleted_at is not None:
                return CatalogTarget(target, TargetState.DELETED, agent.name)
            if head is not None and not head.enabled:
                return CatalogTarget(target, TargetState.DISABLED, agent.name)
            revision = revisions.get(agent.id)
            if (
                revision is None
                or revision.secret_cleared
                or (revision.auth_type != "none" and not revision.has_credential)
            ):
                return CatalogTarget(target, TargetState.NOT_CONNECTED, agent.name)
            if pinned_version is not None and pinned_version != revision.id:
                return CatalogTarget(target, TargetState.VERSION_UNAVAILABLE, agent.name)
            card = _external_card(agent.name, revision)
            state = TargetState.UNAVAILABLE if card is None else TargetState.AVAILABLE
            return CatalogTarget(target, state, agent.name, revision.id, card if with_card else None)
        if pinned_version is None and not agent.active_config_has_model:
            return CatalogTarget(target, TargetState.UNPUBLISHED, agent.name)
        version_id = pinned_version or agent.active_config_snapshot_id
        version = versions.get((agent.id, version_id)) if version_id is not None else None
        app_backed = agent.source == AgentSource.AGENT_APP or (
            agent.source == AgentSource.IMPORTED and agent.app_id is not None
        )
        if version is None or (app_backed and (agent.id, version.id) not in published):
            return CatalogTarget(
                target,
                TargetState.VERSION_UNAVAILABLE if pinned_version is not None else TargetState.UNPUBLISHED,
                agent.name,
            )
        card = _native_card(agent.name, version, tuple(bindings.get((agent.id, version.id), ())))
        state = TargetState.UNAVAILABLE if card is None else TargetState.AVAILABLE
        return CatalogTarget(target, state, agent.name, version.id, card if with_card else None)
