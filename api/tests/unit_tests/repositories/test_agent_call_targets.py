"""Real SQL catalog facts and strict release Card projection, without authorization or peer probes."""

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.base import TypeBase
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from models.skill import AgentSkillBindingSnapshot, Skill
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from services.agent_call_targets.contracts import CatalogPage, TargetReadError, TargetState
from services.agent_calls.contracts import Target, TargetKind

_TABLES = (
    Agent,
    AgentConfigSnapshot,
    AgentConfigDraft,
    AgentConfigRevision,
    ExternalAgentHead,
    ExternalAgentConnectionRevision,
    AgentSkillBindingSnapshot,
    Skill,
)


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Catalog:
    sessions: sessionmaker[Session]
    store: SQLAlchemyAgentCallTargetStore
    tenant: str

    def native(
        self,
        name: str,
        *,
        tenant: str | None = None,
        published: bool = True,
        has_model: bool = True,
        source: AgentSource = AgentSource.AGENT_APP,
        status: AgentStatus = AgentStatus.ACTIVE,
    ) -> tuple[Target, str]:
        owner, identifier = tenant or self.tenant, _id()
        with self.sessions.begin() as session:
            agent = Agent(
                id=identifier,
                tenant_id=owner,
                name=name,
                scope=AgentScope.ROSTER,
                source=source,
                status=status,
                active_config_has_model=has_model,
            )
            session.add(agent)
            snapshot = AgentConfigSnapshot(
                tenant_id=owner,
                agent_id=identifier,
                version=1,
                summary="Published summary",
                config_snapshot=AgentSoulConfig(),
            )
            session.add(snapshot)
            session.flush()
            agent.active_config_snapshot_id = snapshot.id
            if published:
                session.add(
                    AgentConfigRevision(
                        tenant_id=owner,
                        agent_id=identifier,
                        current_snapshot_id=snapshot.id,
                        revision=1,
                        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                    )
                )
            return Target(TargetKind.DIFY, identifier), snapshot.id

    def external(
        self,
        name: str,
        *,
        tenant: str | None = None,
        enabled: bool = True,
        connected: bool = True,
        deleted: bool = False,
    ) -> tuple[Target, str]:
        owner, identifier, revision = tenant or self.tenant, _id(), _id()
        with self.sessions.begin() as session:
            session.add(
                Agent(
                    id=identifier,
                    tenant_id=owner,
                    name=name,
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    agent_kind=AgentKind.EXTERNAL_A2A,
                )
            )
            session.add(
                ExternalAgentHead(
                    tenant_id=owner,
                    agent_id=identifier,
                    enabled=enabled,
                    active_connection_revision_id=revision if connected else None,
                    deleted_at=datetime(2026, 12, 3) if deleted else None,
                )
            )
            if connected:
                session.add(
                    ExternalAgentConnectionRevision(
                        id=revision,
                        tenant_id=owner,
                        agent_id=identifier,
                        endpoint="https://private-endpoint.invalid",
                        interface_url="https://private-interface.invalid",
                        auth_type="none",
                        credential_ciphertext="private-ciphertext",
                        agent_card={
                            "name": "Approved peer name",
                            "description": "Approved task summary",
                            "version": "peer-v1",
                            "defaultInputModes": ["text/plain", "image/png"],
                            "defaultOutputModes": ["text/plain"],
                            "skills": [
                                {
                                    "id": "lookup",
                                    "name": "Lookup",
                                    "description": "Find data",
                                    "examples": ["Find a record"],
                                    "inputModes": ["text/plain"],
                                    "outputModes": ["application/json"],
                                    "custom": {"token": "private-nested"},
                                    "securityRequirements": [{"token": "private-scheme"}],
                                }
                            ],
                            "supportedInterfaces": [{"url": "https://private-card-interface.invalid"}],
                            "securitySchemes": {"token": "private-top-level"},
                            "capabilities": {"extensions": [{"params": {"secret": "private-extension"}}]},
                        },
                        capabilities={"secret": "private-capability"},
                        fingerprint="a" * 64,
                        auth_check="not_required",
                        created_by=_id(),
                        verified_at=datetime(2026, 12, 3),
                    )
                )
        return Target(TargetKind.EXTERNAL, identifier), revision

    def page(
        self,
        *,
        parent_agent_id: str | None = None,
        dify_ids: tuple[str, ...] | None = None,
        external_ids: tuple[str, ...] | None = None,
        kind: TargetKind | None = None,
        keyword: str = "",
        page: int = 1,
        limit: int = 10,
    ) -> CatalogPage:
        return self.store.list_candidates(
            tenant_id=self.tenant,
            parent_agent_id=parent_agent_id,
            dify_ids=dify_ids,
            external_ids=external_ids,
            kind=kind,
            keyword=keyword,
            page=page,
            limit=limit,
        )


@pytest.fixture
def catalog() -> Iterator[_Catalog]:
    engine = sa.create_engine("sqlite://")
    TypeBase.metadata.create_all(engine, tables=[TypeBase.metadata.tables[model.__tablename__] for model in _TABLES])
    sessions = sessionmaker(engine, expire_on_commit=False)
    try:
        yield _Catalog(sessions, SQLAlchemyAgentCallTargetStore(session_factory=sessions), _id())
    finally:
        engine.dispose()


def test_candidates_filter_available_cohorts_and_self_before_mixed_pagination(catalog: _Catalog) -> None:
    native, native_version = catalog.native("Alpha")
    external, external_version = catalog.external("Beta")
    parent, _ = catalog.native("A parent")
    catalog.native("Unpublished", published=False)
    catalog.native("No model", has_model=False)
    catalog.native("Foreign", tenant=_id())
    catalog.external("Disabled", enabled=False)
    catalog.external("No connection", connected=False)
    first = catalog.page(parent_agent_id=parent.id, limit=1)
    second = catalog.page(parent_agent_id=parent.id, limit=1, page=2)
    assert [item.target for item in first.items] == [native]
    assert first.has_more
    assert [item.target for item in second.items] == [external]
    assert not second.has_more
    assert first.items[0].version_id == native_version
    assert second.items[0].version_id == external_version
    assert first.items[0].card is None
    only_native = catalog.page(dify_ids=(native.id,), external_ids=())
    assert [item.target for item in only_native.items] == [native]
    assert catalog.page(dify_ids=(), external_ids=()).items == ()
    assert catalog.page(kind=TargetKind.TEMPORARY).items == ()
    special, _ = catalog.native("Literal_%")
    catalog.native("LiteralXYZ")
    assert [item.target for item in catalog.page(keyword="Literal_%").items] == [special]


def test_saved_identity_status_is_independent_of_candidate_membership(catalog: _Catalog) -> None:
    archived, _ = catalog.native("Archived label", status=AgentStatus.ARCHIVED)
    disabled, _ = catalog.external("Disabled label", enabled=False)
    disconnected, _ = catalog.external("Disconnected label", connected=False)
    unpublished, _ = catalog.native("Unpublished label", published=False)
    no_model, _ = catalog.native("No model label", has_model=False)
    soft_deleted, _ = catalog.external("Deleted label", deleted=True)
    foreign, _ = catalog.native("Must not leak", tenant=_id())
    missing = Target(TargetKind.DIFY, _id())
    targets = (disabled, missing, unpublished, archived, disconnected, soft_deleted, no_model, foreign)
    facts = catalog.store.get_targets(tenant_id=catalog.tenant, targets=targets)
    assert tuple(item.target for item in facts) == targets
    assert [item.state for item in facts] == [
        TargetState.DISABLED,
        TargetState.DELETED,
        TargetState.UNPUBLISHED,
        TargetState.DELETED,
        TargetState.NOT_CONNECTED,
        TargetState.DELETED,
        TargetState.UNPUBLISHED,
        TargetState.DELETED,
    ]
    assert [item.name for item in facts] == [
        "Disabled label",
        None,
        "Unpublished label",
        "Archived label",
        "Disconnected label",
        "Deleted label",
        "No model label",
        None,
    ]
    assert all(item.card is None for item in facts)


def test_native_card_reads_exact_published_snapshot_not_draft_or_mutable_skill_metadata(catalog: _Catalog) -> None:
    target, old_version = catalog.native("Current display name")
    skill_id = _id()
    with catalog.sessions.begin() as session:
        old = session.get_one(AgentConfigSnapshot, old_version)
        old.summary = "Version one summary"
        old.config_snapshot = AgentSoulConfig.model_validate(
            {
                "prompt": {"system_prompt": "private-system-prompt"},
                "config_skills": [
                    {"name": "published-skill", "description": "Version one skill", "file_id": "private-file-id"}
                ],
                "app_variables": [
                    {"name": "question", "type": "text-input", "required": True, "default": "private-default"}
                ],
            }
        )
        session.add(
            Skill(
                id=skill_id,
                tenant_id=catalog.tenant,
                name="mutable-skill",
                display_name="private-current-label",
                description="private-current-description",
            )
        )
        session.add(
            AgentSkillBindingSnapshot(
                tenant_id=catalog.tenant,
                agent_id=target.id,
                config_snapshot_id=old_version,
                skill_id=skill_id,
                priority=0,
            )
        )
        new = AgentConfigSnapshot(
            tenant_id=catalog.tenant,
            agent_id=target.id,
            version=2,
            summary="Version two summary",
            config_snapshot=AgentSoulConfig.model_validate({"app_variables": [{"name": "document", "type": "file"}]}),
        )
        session.add(new)
        session.flush()
        agent = session.get_one(Agent, target.id)
        agent.active_config_snapshot_id = new.id
        agent.description = "private-current-agent-description"
        agent.active_config_is_published = False
        session.add(
            AgentConfigRevision(
                tenant_id=catalog.tenant,
                agent_id=target.id,
                current_snapshot_id=new.id,
                revision=2,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            )
        )
        session.add(
            AgentConfigDraft(
                tenant_id=catalog.tenant,
                agent_id=target.id,
                draft_type=AgentConfigDraftType.DRAFT,
                base_snapshot_id=new.id,
                config_snapshot=AgentSoulConfig.model_validate({"config_note": "private-unpublished-draft"}),
            )
        )
        new_version = new.id
    current = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), with_card=True)[0]
    pinned = catalog.store.get_targets(
        tenant_id=catalog.tenant, targets=(target,), with_card=True, pinned_version=old_version
    )[0]
    assert current.state == pinned.state == TargetState.AVAILABLE
    assert current.card is not None
    assert pinned.card is not None
    assert current.version_id == new_version
    assert current.card.description == "Version two summary"
    assert "application/octet-stream" in current.card.input_modes
    assert pinned.card.version_id == old_version
    assert pinned.card.version == "1"
    assert pinned.card.description == "Version one summary"
    assert pinned.card.name == "Current display name"
    assert [(item.name, item.required) for item in pinned.card.inputs] == [("question", True)]
    assert pinned.card.skills[0].description == "Version one skill"
    assert pinned.card.skills[1].id == pinned.card.skills[1].name == skill_id
    assert "private" not in json.dumps(asdict(pinned.card))


def test_native_versions_require_exact_tenant_agent_and_publish_visibility(catalog: _Catalog) -> None:
    target, published_version = catalog.native("Published")
    unpublished, unavailable_version = catalog.native("Unpublished", published=False)
    direct, _ = catalog.native("Direct roster", published=False, source=AgentSource.ROSTER)
    assert catalog.store.get_targets(tenant_id=catalog.tenant, targets=(direct,))[0].state == TargetState.AVAILABLE
    for pin in (unavailable_version, _id(), "malformed"):
        fact = catalog.store.get_targets(
            tenant_id=catalog.tenant, targets=(target,), with_card=True, pinned_version=pin
        )[0]
        assert fact.state == TargetState.VERSION_UNAVAILABLE
        assert fact.card is None
    assert (
        catalog.store.get_targets(tenant_id=catalog.tenant, targets=(unpublished,), pinned_version=unavailable_version)[
            0
        ].state
        == TargetState.VERSION_UNAVAILABLE
    )
    assert (
        catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), pinned_version=published_version)[
            0
        ].state
        == TargetState.AVAILABLE
    )


# spec: agent-v2-conversation-runtime/distinguish-external-targets-by-their-configured-names
def test_external_card_deep_allowlist_and_current_revision_fence(catalog: _Catalog) -> None:
    target, revision = catalog.external("Local override")
    fact = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), with_card=True)[0]
    assert fact.state == TargetState.AVAILABLE
    assert fact.card is not None
    assert fact.name == "Local override"
    assert fact.card.name == fact.name
    assert fact.card.description == "Approved task summary\nProvider name: Approved peer name"
    assert fact.card.version_id == revision
    assert fact.card.skills[0].examples == ("Find a record",)
    assert fact.card.skills[0].output_modes == ("application/json",)
    assert "private" not in json.dumps(asdict(fact))
    assert fact.card.input_modes == ("text/plain", "image/png")
    assert (
        catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), pinned_version=_id())[0].state
        == TargetState.VERSION_UNAVAILABLE
    )
    assert (
        catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), pinned_version=revision)[0].state
        == TargetState.AVAILABLE
    )


def test_external_revision_cannot_borrow_another_asset_or_revoked_secret(catalog: _Catalog) -> None:
    target, _ = catalog.external("Wrong owner")
    other, other_revision = catalog.external("Correct owner")
    revoked, revoked_revision = catalog.external("Revoked")
    with catalog.sessions.begin() as session:
        session.get_one(ExternalAgentHead, target.id).active_connection_revision_id = other_revision
        session.get_one(ExternalAgentConnectionRevision, revoked_revision).secret_cleared_at = datetime(2026, 12, 3)
    facts = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target, other, revoked), with_card=True)
    assert [fact.state for fact in facts] == [
        TargetState.NOT_CONNECTED,
        TargetState.AVAILABLE,
        TargetState.NOT_CONNECTED,
    ]
    assert [fact.target for fact in catalog.page(kind=TargetKind.EXTERNAL).items] == [other]


def test_bad_saved_configuration_is_unavailable_not_deleted(catalog: _Catalog) -> None:
    target, version = catalog.native("Malformed release")
    with catalog.sessions.begin() as session:
        session.execute(
            sa.text("UPDATE agent_config_snapshots SET config_snapshot=:value WHERE id=:id"),
            {"value": "invalid-json", "id": version},
        )
    fact = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), with_card=True)[0]
    assert fact.state == TargetState.UNAVAILABLE
    assert fact.name == "Malformed release"
    assert fact.card is None
    malformed = Target(TargetKind.DIFY, "bad-id")
    assert catalog.store.get_targets(tenant_id=catalog.tenant, targets=(malformed,))[0].state == TargetState.UNAVAILABLE


def test_database_read_failure_never_becomes_confirmed_deletion() -> None:
    engine = sa.create_engine("sqlite://")
    store = SQLAlchemyAgentCallTargetStore(session_factory=sessionmaker(engine))
    try:
        with pytest.raises(TargetReadError):
            store.get_targets(tenant_id=_id(), targets=(Target(TargetKind.DIFY, _id()),))
        with pytest.raises(TargetReadError):
            store.list_candidates(
                tenant_id=_id(),
                parent_agent_id=None,
                dify_ids=None,
                external_ids=None,
                kind=None,
                keyword="",
                page=1,
                limit=10,
            )
    finally:
        engine.dispose()


def test_old_published_native_version_survives_current_model_change_but_not_archival(catalog: _Catalog) -> None:
    target, version = catalog.native("Retained release")
    with catalog.sessions.begin() as session:
        session.get_one(Agent, target.id).active_config_has_model = False
    current = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,))[0]
    pinned = catalog.store.get_targets(
        tenant_id=catalog.tenant, targets=(target,), pinned_version=version, with_card=True
    )[0]
    assert current.state == TargetState.UNPUBLISHED
    assert pinned.state == TargetState.AVAILABLE
    assert pinned.card is not None
    assert pinned.card.version_id == version
    with catalog.sessions.begin() as session:
        session.get_one(Agent, target.id).status = AgentStatus.ARCHIVED
    archived = catalog.store.get_targets(
        tenant_id=catalog.tenant, targets=(target,), pinned_version=version, with_card=True
    )[0]
    wrong_kind = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(Target(TargetKind.EXTERNAL, target.id),))[
        0
    ]
    assert archived.state == TargetState.DELETED
    assert archived.name == "Retained release"
    assert wrong_kind.state == TargetState.UNAVAILABLE
    assert wrong_kind.name is None


def test_exact_target_batch_rejects_ambiguous_pin_and_handles_empty_or_temporary_ids(catalog: _Catalog) -> None:
    target, version = catalog.native("One target")
    assert catalog.store.get_targets(tenant_id=catalog.tenant, targets=()) == ()
    with pytest.raises(TargetReadError):
        catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target, target), pinned_version=version)
    temporary = Target(TargetKind.TEMPORARY, _id())
    assert catalog.store.get_targets(tenant_id=catalog.tenant, targets=(temporary,))[0].state == TargetState.UNAVAILABLE


def test_external_missing_auth_material_and_malformed_saved_card_fail_without_leaking(catalog: _Catalog) -> None:
    auth_target, auth_revision = catalog.external("Missing credential")
    bad_target, bad_revision = catalog.external("Bad saved Card")
    with catalog.sessions.begin() as session:
        revision = session.get_one(ExternalAgentConnectionRevision, auth_revision)
        revision.auth_type = "bearer"
        revision.credential_ciphertext = None
        session.execute(
            sa.text("UPDATE external_agent_connection_revisions SET agent_card=:card WHERE id=:id"),
            {"card": json.dumps([{"secret": "private-unrecognized-card"}]), "id": bad_revision},
        )
    facts = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(auth_target, bad_target), with_card=True)
    assert [fact.state for fact in facts] == [TargetState.NOT_CONNECTED, TargetState.UNAVAILABLE]
    assert all(fact.card is None for fact in facts)
    assert "private" not in json.dumps([asdict(fact) for fact in facts])


def test_external_nested_custom_values_cannot_replace_flat_model_contract_fields(catalog: _Catalog) -> None:
    target, version = catalog.external("Strict projection")
    with catalog.sessions.begin() as session:
        session.get_one(ExternalAgentConnectionRevision, version).agent_card = {
            "description": {"secret": "private-object"},
            "version": ["private-version"],
            "defaultInputModes": [{"secret": "private-mode"}],
            "skills": [
                "private-nonobject",
                {"id": 7, "name": "private-invalid-id"},
                {
                    "id": "safe",
                    "name": "Safe",
                    "description": {"secret": "private-description"},
                    "examples": ["safe", {"secret": "private-example"}],
                    "outputModes": ["text/plain"],
                },
            ],
        }
    fact = catalog.store.get_targets(tenant_id=catalog.tenant, targets=(target,), with_card=True)[0]
    assert fact.state == TargetState.AVAILABLE
    assert fact.card is not None
    assert fact.card.name == "Strict projection"
    assert fact.card.description == ""
    assert fact.card.version is None
    assert fact.card.input_modes == ()
    assert len(fact.card.skills) == 1
    assert fact.card.skills[0].id == "safe"
    assert fact.card.skills[0].examples == ()
    assert "private" not in json.dumps(asdict(fact))
