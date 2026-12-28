"""Exercise Agent Knowledge authoring with real tenant-scoped SQLite reads."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import override
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from models.dataset import Dataset
from models.knowledge_fs import (
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpacePermissionStatus,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
)
from repositories.agent.agent_knowledge_repository import AgentKnowledgeRepository
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from services.agent.build_config_gateway import AgentBuildConfigGateway
from services.agent.build_session_store import AgentBuildInvalidConfigError
from services.agent.errors import InvalidComposerConfigError
from services.agent.knowledge_spaces import AgentKnowledgeAuthorization
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort

_TENANT = "tenant-1"
_ACCOUNT = "account-1"
_ACCESS_ERROR = (
    "knowledge_fs_space_unavailable: one or more selected Agent Knowledge Bases are unavailable or unauthorized"
)


@dataclass
class _RecordingRBAC(DifyKnowledgeFSProductRBACPort):
    """Record enterprise lookups and assert they happen after actual SQL reads close."""

    read_sessions: list[Session]
    permissions: frozenset[KnowledgeFSProductPermission] = frozenset(KnowledgeFSProductPermission)
    calls: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)

    @override
    def permission_keys_by_control_space(
        self, *, tenant_id: str, account_id: str, control_space_ids: Sequence[str]
    ) -> dict[str, frozenset[KnowledgeFSProductPermission]]:
        assert self.read_sessions
        assert not any(session.in_transaction() for session in self.read_sessions)
        self.calls.append((tenant_id, account_id, tuple(control_space_ids)))
        return dict.fromkeys(control_space_ids, self.permissions)


@dataclass
class _RecordingBindingAuthorization:
    read_sessions: list[Session]
    calls: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)

    def __call__(self, *, tenant_id: str, actor_account_id: str, control_space_ids: list[str]) -> None:
        assert not any(session.in_transaction() for session in self.read_sessions)
        self.calls.append((tenant_id, actor_account_id, tuple(control_space_ids)))


@pytest.fixture
def read_sessions(sqlite_session_factory: sessionmaker[Session]) -> Iterator[list[Session]]:
    read_sessions: list[Session] = []

    def record_query(state: ORMExecuteState) -> None:
        if state.is_select:
            read_sessions.append(state.session)

    event.listen(sqlite_session_factory, "do_orm_execute", record_query)
    try:
        yield read_sessions
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", record_query)


@pytest.fixture
def authorizer(
    sqlite_session_factory: sessionmaker[Session], read_sessions: list[Session]
) -> tuple[AgentKnowledgeAuthorization, _RecordingRBAC, _RecordingBindingAuthorization]:
    rbac = _RecordingRBAC(read_sessions)
    bindings = _RecordingBindingAuthorization(read_sessions)
    authorization = AgentKnowledgeAuthorization(
        store=AgentKnowledgeRepository(session_factory=sqlite_session_factory), rbac=rbac, authorize_bindings=bindings
    )
    return authorization, rbac, bindings


def _create_space(
    sessions: sessionmaker[Session],
    *,
    tenant_id: str = _TENANT,
    owner: str = _ACCOUNT,
    state: KnowledgeFSControlSpaceState = KnowledgeFSControlSpaceState.ACTIVE,
    visibility: KnowledgeFSControlSpaceVisibility = KnowledgeFSControlSpaceVisibility.ONLY_ME,
    role: KnowledgeFSControlSpacePermissionRole | None = None,
) -> str:
    with sessions.begin() as session:
        space = KnowledgeFSControlSpace(
            tenant_id=tenant_id,
            owner_account_id=owner,
            provisioning_key=str(uuid4()),
            knowledge_space_id=str(uuid4()),
            state=state,
            visibility=visibility,
        )
        session.add(space)
        session.flush()
        if role is not None:
            session.add(
                KnowledgeFSControlSpacePermission(
                    tenant_id=tenant_id,
                    control_space_id=space.id,
                    account_id=_ACCOUNT,
                    role=role,
                    status=KnowledgeFSControlSpacePermissionStatus.ACTIVE,
                )
            )
        return space.id


def _soul(space_id: str, dataset_ids: Sequence[str] = ()) -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "spaces": [{"id": "space", "name": "Documents", "control_space_id": space_id}],
                "sets": (
                    [
                        {
                            "id": "classic",
                            "name": "Classic",
                            "datasets": [{"id": dataset_id} for dataset_id in dataset_ids],
                            "query": {"mode": "generated_query"},
                            "retrieval": {"mode": "multiple", "top_k": 3, "reranking_enable": False},
                        }
                    ]
                    if dataset_ids
                    else []
                ),
            }
        }
    )


@pytest.mark.parametrize(
    "policy", ["owner", "shared", "member", "foreign", "inactive", "private", "missing", "rbac_denied"]
)
def test_authorize_scopes_spaces_and_intersects_local_and_enterprise_roles(
    policy: str,
    sqlite_session_factory: sessionmaker[Session],
    authorizer: tuple[AgentKnowledgeAuthorization, _RecordingRBAC, _RecordingBindingAuthorization],
) -> None:
    authorization, rbac, _ = authorizer
    space_id = _create_space(
        sqlite_session_factory,
        tenant_id="tenant-2" if policy == "foreign" else _TENANT,
        owner="other-account" if policy in {"private", "shared", "member"} else _ACCOUNT,
        state=KnowledgeFSControlSpaceState.DELETING if policy == "inactive" else KnowledgeFSControlSpaceState.ACTIVE,
        visibility=(
            KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
            if policy == "shared"
            else KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS
            if policy == "member"
            else KnowledgeFSControlSpaceVisibility.ONLY_ME
        ),
        role=KnowledgeFSControlSpacePermissionRole.EDITOR if policy == "member" else None,
    )
    if policy == "missing":
        space_id = str(uuid4())
    if policy == "rbac_denied":
        rbac.permissions = frozenset({KnowledgeFSProductPermission.READ})
    soul = _soul(space_id)

    if policy in {"owner", "shared", "member"}:
        authorization.authorize(tenant_id=_TENANT, account_id=_ACCOUNT, soul=soul)
    else:
        with pytest.raises(InvalidComposerConfigError) as error:
            authorization.authorize(tenant_id=_TENANT, account_id=_ACCOUNT, soul=soul)
        assert error.value.description == _ACCESS_ERROR

    assert rbac.calls == [(_TENANT, _ACCOUNT, (space_id,))]


def test_build_apply_checks_missing_datasets_before_enterprise_permissions(
    sqlite_session_factory: sessionmaker[Session],
    authorizer: tuple[AgentKnowledgeAuthorization, _RecordingRBAC, _RecordingBindingAuthorization],
) -> None:
    authorization, rbac, _ = authorizer
    space_id = _create_space(sqlite_session_factory)
    foreign_id = str(uuid4())
    valid_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                Dataset(id=valid_id, tenant_id=_TENANT, name="Valid", created_by=_ACCOUNT),
                Dataset(id=foreign_id, tenant_id="tenant-2", name="Foreign", created_by=_ACCOUNT),
            ]
        )
    soul = _soul(space_id, [valid_id, foreign_id, "malformed"])
    gateway = AgentBuildConfigGateway(
        knowledge=authorization, tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(sqlite_session_factory))
    )
    context = RequestContext(request_id="request", trace_id=None, account_id=_ACCOUNT, active_workspace_id=_TENANT)

    # Build Draft saves may keep incomplete dataset references; Apply may not.
    saved = gateway.prepare_save(
        context,
        ComposerSavePayload(
            variant=ComposerVariant.AGENT_APP,
            agent_soul=soul,
            save_strategy=ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
        ),
    )
    assert AgentSoulConfig.model_validate(saved).knowledge.dataset_ids() == [valid_id, foreign_id, "malformed"]
    assert rbac.calls == [(_TENANT, _ACCOUNT, (space_id,))]
    rbac.calls.clear()

    with pytest.raises(AgentBuildInvalidConfigError) as error:
        gateway.validate_apply(context, saved)
    assert str(error.value) == (
        "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
        f"{foreign_id}, malformed"
    )
    assert not rbac.calls
    # With only the visible dataset, Apply also checks the local/enterprise permissions.
    gateway.validate_apply(context, _soul(space_id, [valid_id]).model_dump(mode="json"))
    assert rbac.calls == [(_TENANT, _ACCOUNT, (space_id,))]


def test_authoring_repository_returns_immutable_facts(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Detach missing IDs and roles as immutable values before authorization."""
    space_id = _create_space(sqlite_session_factory)
    store = AgentKnowledgeRepository(session_factory=sqlite_session_factory)

    facts = store.read_authoring_facts(tenant_id=_TENANT, account_id=_ACCOUNT, space_ids=[space_id], dataset_ids=[])
    assert facts.missing_dataset_ids == ()
    assert isinstance(facts.roles, MappingProxyType)
    assert facts.roles == {space_id: KnowledgeFSControlSpacePermissionRole.OWNER}

    missing = store.read_authoring_facts(
        tenant_id=_TENANT, account_id=_ACCOUNT, space_ids=[space_id], dataset_ids=["missing-first", "missing-second"]
    )
    assert missing.missing_dataset_ids == ("missing-first", "missing-second")
    assert not missing.roles


def test_publication_preserves_binding_authorization_for_missing_references(
    sqlite_session_factory: sessionmaker[Session],
    authorizer: tuple[AgentKnowledgeAuthorization, _RecordingRBAC, _RecordingBindingAuthorization],
) -> None:
    authorization, rbac, bindings = authorizer
    space_id = _create_space(sqlite_session_factory)
    missing_id = str(uuid4())
    soul = _soul(space_id)
    soul.knowledge.spaces.append(
        soul.knowledge.spaces[0].model_copy(
            update={"id": "missing", "name": "Removed", "control_space_id": missing_id, "is_missing": True}
        )
    )

    authorization.authorize_publication(tenant_id=_TENANT, account_id=_ACCOUNT, soul=soul)
    assert rbac.calls == [(_TENANT, _ACCOUNT, (space_id,))]
    assert bindings.calls == [(_TENANT, _ACCOUNT, (space_id, missing_id))]
