"""Workspace persistence shared by account queries and workspace use cases."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, override

from sqlalchemy import ColumnElement, Select, case, delete, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from libs.pagination import paginate_query
from models.account import (
    Account,
    AccountStatus,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategy,
    TenantPluginAutoUpgradeStrategySetting,
    TenantStatus,
)
from models.dataset import Dataset
from models.model import App
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.inner_query_helpers import chunked_in, icontains, order_by
from services.account.contracts import AccountCreation
from services.account.login_service import ConsoleAuthWorkspaceQuery
from services.account_ports import AccountWorkspaceMembershipQuery, AccountWorkspaceSnapshotQuery
from services.app.query_service import DiscoveryWorkspaces
from services.entities.account_access_entities import AccountWorkspaceSnapshot
from services.errors.base import NoPermissionError, PersistenceCommitOutcomeUnknownError
from services.errors.workspace import (
    MemberNotInTenantError,
    WorkspaceAlreadyHasOwnerError,
    WorkspaceIDConflictError,
    WorkspaceNotFoundError,
    WorkspaceNotLinkedError,
    WorkspaceOwnerNotFoundError,
)
from services.inner_query_types import PageResult
from services.oauth_device_application_service import DeviceWorkspaceQuery
from services.oauth_device_contracts import DeviceWorkspace
from services.workspace.contracts import (
    CreatedWorkspace,
    WorkspaceActivation,
    WorkspaceCreation,
    WorkspaceCustomConfig,
    WorkspaceMemberPage,
    WorkspaceMemberRecord,
    WorkspaceMemberRemoval,
    WorkspaceMemberWrite,
    WorkspacePage,
    WorkspaceRecord,
    WorkspaceSnapshot,
)
from services.workspace.inner_command_service import (
    InnerWorkspaceMemberAddInput,
    InnerWorkspaceMemberBatchDeleteInput,
    InnerWorkspaceMemberConflictError,
    InnerWorkspaceMemberNotFoundError,
    InnerWorkspaceMemberUpdateInput,
    InnerWorkspaceNotFoundError,
    InnerWorkspaceOwnershipTransferInput,
    InnerWorkspaceUpdateInput,
)
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberRecord,
    InnerWorkspaceMemberSearchParams,
    InnerWorkspaceRecord,
    InnerWorkspaceSearchParams,
    WorkspaceMemberSortField,
    WorkspaceSortField,
)
from services.workspace.member_service import WorkspaceMemberQuery, WorkspaceMemberRemovalStore, WorkspaceMemberStore
from services.workspace.service import WorkspaceQuery, WorkspaceStore


def active_member_query(workspace_id: str, account_id: str) -> Select[tuple[TenantAccountRole]]:
    """Select the role only for a live account with a membership in this open workspace."""
    return (
        select(TenantAccountJoin.role)
        .select_from(TenantAccountJoin)
        .join(Account, Account.id == TenantAccountJoin.account_id)
        .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
        .where(
            TenantAccountJoin.tenant_id == workspace_id,
            TenantAccountJoin.account_id == account_id,
            Account.status == AccountStatus.ACTIVE,
            Tenant.status == TenantStatus.NORMAL,
        )
    )


@dataclass(frozen=True, slots=True)
class _ProvisioningOutcome:
    workspace: CreatedWorkspace | None
    should_commit: bool


class WorkspaceRepository(
    WorkspaceStore,
    WorkspaceQuery,
    AccountWorkspaceMembershipQuery,
    AccountWorkspaceSnapshotQuery,
    ConsoleAuthWorkspaceQuery,
    DeviceWorkspaceQuery,
    WorkspaceMemberQuery,
    WorkspaceMemberStore,
    DiscoveryWorkspaces,
):
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def names_by_ids(self, workspace_ids: Sequence[str]) -> dict[str, str]:
        if not workspace_ids:
            return {}
        with self._session_factory() as session:
            rows = session.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_(workspace_ids)))
            return dict(rows.tuples().all())

    @override
    def member_workspace_ids(self, account_id: str) -> list[str]:
        """The workspaces where the membership check admits the account: it is active, it has a role there and the
        workspace is not archived. Oldest first, the order the workspace list uses; the id breaks a tie."""
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(Tenant.id)
                    .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                    .join(Account, Account.id == TenantAccountJoin.account_id)
                    .where(
                        TenantAccountJoin.account_id == account_id,
                        Account.status == AccountStatus.ACTIVE,
                        Tenant.status != TenantStatus.ARCHIVE,
                    )
                    .order_by(Tenant.created_at.asc(), Tenant.id.asc())
                )
            )

    def get_account_role(self, *, account_id: str, tenant_id: str) -> str | None:
        """Read the current membership role without loading or mutating an Account."""
        return self.get_legacy_role(workspace_id=tenant_id, account_id=account_id)

    def get_active_account_role(self, *, account_id: str, tenant_id: str) -> TenantAccountRole | None:
        """Resolve live membership for a queued runtime operation in its original tenant."""
        with self._session_factory() as session:
            return session.scalar(
                select(TenantAccountJoin.role)
                .join(Account, Account.id == TenantAccountJoin.account_id)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    TenantAccountJoin.tenant_id == tenant_id,
                    TenantAccountJoin.account_id == account_id,
                    Account.status == AccountStatus.ACTIVE,
                    Tenant.status != TenantStatus.ARCHIVE,
                )
            )

    def provision(
        self,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None = None,
        only_if_no_active_workspace: bool = False,
        before_commit: Callable[[], None],
        first_workspace_after_joining: str | None = None,
        requested_workspace: tuple[str, str] | None = None,
    ) -> CreatedWorkspace | None:
        """Commit the account, workspace, membership and defaults as one aggregate.

        Initial-workspace creation holds the owner's row lock from the existence
        check through preparation and commit. Preparation deliberately runs inside
        this transaction: private-key writes and RBAC bindings cannot be rolled
        back locally, so a competing sign-in must skip before creating either.
        The application supplies these external actions; this repository only
        controls when they can run. ``before_commit`` verifies any admission
        lease after the aggregate flushes and immediately before commit.
        When ``only_if_no_active_workspace`` skips creation because an active
        membership already exists, an ``UNINITIALIZED`` owner is still activated
        to ``ACTIVE`` (with ``initialized_at`` set) and committed while returning
        ``None`` so no duplicate workspace is created. Notifications run after
        this method commits.
        """
        with self._session_factory() as session:
            try:
                outcome = self._prepare_provisioning(
                    session,
                    prepare,
                    owner_id=owner_id,
                    account=account,
                    only_if_no_active_workspace=only_if_no_active_workspace,
                    before_commit=before_commit,
                    first_workspace_after_joining=first_workspace_after_joining,
                    requested_workspace=requested_workspace,
                )
            except BaseException:
                session.rollback()
                raise
            if not outcome.should_commit:
                session.rollback()
                return None
            try:
                session.commit()
            except DBAPIError as error:
                if error.connection_invalidated:
                    raise PersistenceCommitOutcomeUnknownError from error
                session.rollback()
                raise
            except BaseException as error:
                # SQLAlchemy invokes after_commit listeners inside commit(). A
                # plain RuntimeError here can therefore mean the aggregate is
                # already durable. Only pre-commit failures and database errors
                # with a live connection have a known rollback outcome.
                raise PersistenceCommitOutcomeUnknownError from error
            return outcome.workspace

    @staticmethod
    def _prepare_provisioning(
        session: Session,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None,
        only_if_no_active_workspace: bool,
        first_workspace_after_joining: str | None,
        before_commit: Callable[[], None],
        requested_workspace: tuple[str, str] | None,
    ) -> _ProvisioningOutcome:
        owner = None
        if account is not None:
            owner_id = SQLAlchemyAccountRepository.add(account, session=session).id
        elif owner_id is not None:
            owner = session.get(Account, owner_id, with_for_update=True)
            if owner is None:
                raise WorkspaceOwnerNotFoundError()
        if first_workspace_after_joining is not None and (
            owner is None or owner.status != AccountStatus.ACTIVE or owner.first_workspace_created_at is not None
        ):
            return _ProvisioningOutcome(None, should_commit=False)
        if only_if_no_active_workspace or first_workspace_after_joining is not None:
            active_workspace_ids = session.scalars(
                select(Tenant.id)
                .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                .where(TenantAccountJoin.account_id == owner_id, Tenant.status == TenantStatus.NORMAL)
                .limit(2)
            ).all()
            if only_if_no_active_workspace and active_workspace_ids:
                if owner is not None and owner.status == AccountStatus.UNINITIALIZED:
                    owner.status = AccountStatus.ACTIVE
                    owner.initialized_at = naive_utc_now()
                    session.flush()
                    return _ProvisioningOutcome(None, should_commit=True)
                return _ProvisioningOutcome(None, should_commit=False)
            if first_workspace_after_joining is not None and active_workspace_ids != [first_workspace_after_joining]:
                return _ProvisioningOutcome(None, should_commit=False)
        tenant = None
        if requested_workspace is not None:
            workspace_id, workspace_name = requested_workspace
            tenant = Tenant(name=workspace_name)
            tenant.id = workspace_id
            session.add(tenant)
            try:
                # DIFY-DATA-05: reserve the ID with the primary key before
                # writing external resources, even without a workspace quota.
                session.flush()
            except IntegrityError as error:
                raise WorkspaceIDConflictError() from error

        creation = prepare()
        if tenant is None:
            tenant = Tenant(name=creation.name)
            tenant.id = creation.id
            session.add(tenant)
        tenant.encrypt_public_key = creation.encrypt_public_key
        if owner_id is not None:
            session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=owner_id, role=TenantAccountRole.OWNER))
        for category, setting in creation.plugin_upgrade_settings.items():
            session.add(
                TenantPluginAutoUpgradeStrategy(
                    tenant_id=tenant.id,
                    category=TenantPluginAutoUpgradeCategory(category),
                    strategy_setting=TenantPluginAutoUpgradeStrategySetting(setting),
                    upgrade_time_of_day=creation.plugin_upgrade_time,
                    upgrade_mode=TenantPluginAutoUpgradeMode.EXCLUDE,
                    exclude_plugins=[],
                    include_plugins=[],
                )
            )
        session.flush()
        if owner_id is not None:
            session.execute(
                update(Account)
                .where(Account.id == owner_id, Account.first_workspace_created_at.is_(None))
                .values(first_workspace_created_at=tenant.created_at)
            )
            # The first workspace completes onboarding: a Cloud Account that
            # registration left uninitialized becomes usable in this same commit.
            # Other statuses keep their existing lifecycle owners, and retries
            # (which skip creation) never rewrite an initialized Account.
            session.execute(
                update(Account)
                .where(Account.id == owner_id, Account.status == AccountStatus.UNINITIALIZED)
                .values(status=AccountStatus.ACTIVE, initialized_at=tenant.created_at)
            )
        before_commit()
        return _ProvisioningOutcome(
            CreatedWorkspace(
                tenant.id,
                tenant.name,
                tenant.plan,
                tenant.status.value,
                tenant.created_at,
                tenant.updated_at,
                tenant.encrypt_public_key,
                dict(tenant.custom_config_dict),
            ),
            should_commit=True,
        )

    def get_activation(self, account_id: str) -> WorkspaceActivation:
        """Read only this Account's durable origin and first usable membership."""
        with self._session_factory() as session:
            account = session.get(Account, account_id)
            if account is None:
                raise WorkspaceOwnerNotFoundError()
            workspace_id = session.scalar(
                select(Tenant.id)
                .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                .where(TenantAccountJoin.account_id == account_id, Tenant.status == TenantStatus.NORMAL)
                .order_by(TenantAccountJoin.current.desc(), TenantAccountJoin.id.asc())
                .limit(1)
            )
            return WorkspaceActivation(workspace_id, account.first_workspace_created_at)

    @override
    def list_for_account(self, account_id: str) -> tuple[WorkspaceRecord, ...]:
        stmt = (
            select(
                Tenant.id,
                Tenant.name,
                Tenant.status,
                Tenant.created_at,
                TenantAccountJoin.last_opened_at,
            )
            .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
            .where(
                TenantAccountJoin.account_id == account_id,
                Tenant.status == TenantStatus.NORMAL,
            )
            .order_by(Tenant.created_at.asc())
        )

        with self._session_factory() as session:
            rows = session.execute(stmt).all()
            return tuple(
                WorkspaceRecord(
                    id=workspace_id,
                    name=name,
                    status=status.value,
                    created_at=created_at,
                    last_opened_at=last_opened_at,
                )
                for workspace_id, name, status, created_at, last_opened_at in rows
            )

    @override
    def list_ids_for_account(self, account_id: str) -> tuple[str, ...]:
        stmt = select(TenantAccountJoin.tenant_id).where(TenantAccountJoin.account_id == account_id)
        with self._session_factory() as session:
            return tuple(session.scalars(stmt).all())

    @override
    def list_account_access_workspaces(self, account_id: str) -> tuple[AccountWorkspaceSnapshot, ...]:
        """List every membership for the OpenAPI account identity response.

        Unlike the Console workspace picker, the identity response preserves
        its existing behavior of including archived memberships.
        """
        stmt = (
            select(
                Tenant.id,
                Tenant.name,
                TenantAccountJoin.role,
                TenantAccountJoin.current,
            )
            .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
            .where(TenantAccountJoin.account_id == account_id)
            .order_by(Tenant.created_at.asc(), Tenant.id.asc())
        )
        with self._session_factory() as session:
            return tuple(
                AccountWorkspaceSnapshot(
                    id=workspace_id,
                    name=name,
                    role=role.value,
                    current=current,
                )
                for workspace_id, name, role, current in session.execute(stmt).all()
            )

    @override
    def list_for_device_flow(self, account_id: str) -> tuple[DeviceWorkspace, ...]:
        return tuple(
            DeviceWorkspace(
                id=workspace.id,
                name=workspace.name,
                role=workspace.role,
                current=workspace.current,
            )
            for workspace in self.list_account_access_workspaces(account_id)
        )

    @override
    def has_active_for_account(self, account_id: str) -> bool:
        stmt = (
            select(Tenant.id)
            .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
            .where(
                TenantAccountJoin.account_id == account_id,
                Tenant.status == TenantStatus.NORMAL,
            )
            .limit(1)
        )
        with self._session_factory() as session:
            return session.scalar(stmt) is not None

    @override
    def has_active_membership(self, account_id: str) -> bool:
        return self.has_active_for_account(account_id)

    @override
    def list_all(self, *, page: int, limit: int) -> WorkspacePage:
        with self._session_factory() as session:
            result = paginate_query(
                select(Tenant).order_by(Tenant.created_at.desc()), session=session, page=page, per_page=limit
            )
            return WorkspacePage(
                data=tuple(self._snapshot(tenant) for tenant in result.items),
                total=result.total,
                page=result.page,
                limit=result.per_page,
                has_more=result.has_next,
            )

    @staticmethod
    def _snapshot(
        tenant: Tenant, role: TenantAccountRole | None = None, *, has_privileged_member: bool = False
    ) -> WorkspaceSnapshot:
        config = tenant.custom_config_dict
        return WorkspaceSnapshot(
            id=tenant.id,
            name=tenant.name,
            status=tenant.status.value,
            created_at=tenant.created_at,
            role=role.value if role is not None else None,
            custom_config=WorkspaceCustomConfig(
                remove_webapp_brand=config.get("remove_webapp_brand", False),
                replace_webapp_logo=config.get("replace_webapp_logo"),
            ),
            has_privileged_member=has_privileged_member,
        )

    @classmethod
    def _account_snapshot(cls, session: Session, tenant: Tenant, account_id: str) -> WorkspaceSnapshot:
        role = session.scalar(
            select(TenantAccountJoin.role).where(
                TenantAccountJoin.tenant_id == tenant.id, TenantAccountJoin.account_id == account_id
            )
        )
        if role is None:
            raise WorkspaceNotFoundError()
        return cls._snapshot(
            tenant,
            role,
            has_privileged_member=session.scalar(
                select(TenantAccountJoin.id)
                .where(
                    TenantAccountJoin.tenant_id == tenant.id,
                    TenantAccountJoin.role.in_([TenantAccountRole.OWNER, TenantAccountRole.ADMIN]),
                )
                .limit(1)
            )
            is not None,
        )

    @override
    def get_for_account(self, workspace_id: str, account_id: str) -> WorkspaceSnapshot | None:
        with self._session_factory() as session:
            tenant = session.get(Tenant, workspace_id)
            return self._account_snapshot(session, tenant, account_id) if tenant is not None else None

    @override
    def switch(self, *, account_id: str, workspace_id: str) -> WorkspaceSnapshot:
        with self._session_factory(expire_on_commit=False) as session:
            account = session.get(Account, account_id)
            if account is None:
                raise WorkspaceNotLinkedError()
            membership = session.scalar(
                select(TenantAccountJoin)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    TenantAccountJoin.account_id == account_id,
                    TenantAccountJoin.tenant_id == workspace_id,
                    Tenant.status == TenantStatus.NORMAL,
                )
                .limit(1)
            )
            if membership is None:
                raise WorkspaceNotLinkedError()
            session.execute(
                update(TenantAccountJoin)
                .where(TenantAccountJoin.account_id == account_id, TenantAccountJoin.tenant_id != workspace_id)
                .values(current=False)
            )
            membership.current = True
            membership.last_opened_at = naive_utc_now()
            session.commit()
            tenant = session.get(Tenant, workspace_id)
            if tenant is None:
                raise WorkspaceNotFoundError()
            return replace(self._account_snapshot(session, tenant, account_id), current=True)

    @override
    def get(self, workspace_id: str) -> WorkspaceSnapshot | None:
        with self._session_factory() as session:
            tenant = session.get(Tenant, workspace_id)
            return self._snapshot(tenant) if tenant else None

    def get_model(self, workspace_id: str) -> Tenant | None:
        """Materialize a workspace identity for admission adapters."""
        with self._session_factory() as session:
            return session.get(Tenant, workspace_id)

    def get_many(self, workspace_ids: Sequence[str]) -> tuple[WorkspaceSnapshot, ...]:
        if not workspace_ids:
            return ()
        with self._session_factory() as session:
            return tuple(
                self._snapshot(tenant) for tenant in session.scalars(select(Tenant).where(Tenant.id.in_(workspace_ids)))
            )

    def list_memberships(self, account_id: str) -> tuple[WorkspaceSnapshot, ...]:
        with self._session_factory() as session:
            rows = session.execute(
                select(Tenant, TenantAccountJoin)
                .join(TenantAccountJoin, Tenant.id == TenantAccountJoin.tenant_id)
                .where(TenantAccountJoin.account_id == account_id)
                .order_by(Tenant.created_at.asc())
            )
            return tuple(replace(self._snapshot(tenant, join.role), current=join.current) for tenant, join in rows)

    def find_membership(self, account_id: str, workspace_id: str) -> WorkspaceSnapshot | None:
        with self._session_factory() as session:
            row = session.execute(
                select(Tenant, TenantAccountJoin)
                .join(TenantAccountJoin, Tenant.id == TenantAccountJoin.tenant_id)
                .where(Tenant.id == workspace_id, TenantAccountJoin.account_id == account_id)
            ).first()
            return replace(self._snapshot(row[0], row[1].role), current=row[1].current) if row else None

    @override
    def member_role(self, workspace_id: str, account_id: str | None) -> TenantAccountRole | None:
        if not account_id:
            return None
        with self._session_factory() as session:
            return session.execute(
                select(TenantAccountJoin.role).where(
                    TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id
                )
            ).scalar_one_or_none()

    def active_member_role(self, workspace_id: str, account_id: str) -> TenantAccountRole | None:
        """Return the current role only for an active account in an open workspace."""
        with self._session_factory() as session:
            return session.scalar(active_member_query(workspace_id, account_id))

    def get_legacy_role(self, *, workspace_id: str, account_id: str) -> str | None:
        """Return one member's role without loading the whole workspace roster."""
        role = self.member_role(workspace_id, account_id)
        return role.value if role is not None else None

    @override
    def list_for_workspace(
        self, workspace_id: str, *, role: TenantAccountRole | None = None, account_ids: Sequence[str] | None = None
    ) -> tuple[WorkspaceMemberRecord, ...]:
        """Read membership snapshots without retaining a Session during role resolution."""
        return self._read_members(workspace_id, role=role, account_ids=account_ids).members

    @override
    def member_page(self, workspace_id: str, *, page: int, limit: int, keyword: str) -> WorkspaceMemberPage:
        """Read a one-based page and the matching workspace-wide count before resolving roles."""
        return self._read_members(workspace_id, offset=(page - 1) * limit, limit=limit, keyword=keyword)

    def _read_members(
        self,
        workspace_id: str,
        *,
        role: TenantAccountRole | None = None,
        account_ids: Sequence[str] | None = None,
        offset: int = 0,
        limit: int | None = None,
        keyword: str = "",
    ) -> WorkspaceMemberPage:
        """Fetch scoped records. Apply literal substring search and deterministic ordering for pages."""
        stmt = (
            select(
                Account.id,
                Account.name,
                Account.email,
                Account.avatar,
                Account.last_login_at,
                Account.last_active_at,
                Account.created_at,
                Account.status,
                TenantAccountJoin.role,
            )
            .select_from(Account)
            .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
            .where(TenantAccountJoin.tenant_id == workspace_id)
        )
        if role is not None:
            stmt = stmt.where(TenantAccountJoin.role == role)
        if account_ids is not None:
            if not account_ids:
                return WorkspaceMemberPage((), 0)
            stmt = stmt.where(Account.id.in_(account_ids))

        if keyword:
            stmt = stmt.where(
                or_(
                    Account.name.icontains(keyword, autoescape=True),
                    Account.email.icontains(keyword, autoescape=True),
                )
            )

        with self._session_factory() as session:
            total = None
            pending_total = 0
            if limit is not None:
                matches = stmt.subquery()
                total, pending_total = session.execute(
                    select(func.count(), func.count(case((matches.c.status == AccountStatus.PENDING, 1)))).select_from(
                        matches
                    )
                ).one()
                stmt = stmt.order_by(Account.name, Account.id).offset(offset).limit(limit)
            members = tuple(
                WorkspaceMemberRecord(
                    id=account_id,
                    name=name,
                    email=email,
                    avatar=avatar,
                    last_login_at=last_login_at,
                    last_active_at=last_active_at,
                    created_at=created_at,
                    status=status.value,
                    legacy_role=member_role.value,
                )
                for (
                    account_id,
                    name,
                    email,
                    avatar,
                    last_login_at,
                    last_active_at,
                    created_at,
                    status,
                    member_role,
                ) in session.execute(stmt).all()
            )
            return WorkspaceMemberPage(
                members=members, total=len(members) if total is None else total, pending_total=pending_total
            )

    def nonmember_emails(self, workspace_id: str, account_ids: Sequence[str]) -> dict[str, str]:
        """Read current email addresses for candidate accounts without a membership in this workspace."""
        membership = (
            select(TenantAccountJoin.account_id)
            .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == Account.id)
            .exists()
        )
        with self._session_factory() as session:
            rows = session.execute(select(Account.id, Account.email).where(Account.id.in_(account_ids), ~membership))
            return dict(rows.tuples().all())

    @override
    def owner_id(self, workspace_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(self._owner_id_query(workspace_id))

    def active_owner_id(self, workspace_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(
                self._owner_id_query(workspace_id)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(Tenant.status == TenantStatus.NORMAL)
            )

    @staticmethod
    def _owner_id_query(workspace_id: str) -> Select[tuple[str]]:
        return (
            select(TenantAccountJoin.account_id)
            .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
            .limit(1)
        )

    @override
    def upsert_member(
        self,
        *,
        workspace_id: str,
        account_id: str,
        role: TenantAccountRole,
        actor_account_id: str | None = None,
    ) -> WorkspaceMemberWrite:
        """Create or update a workspace membership and activate uninitialized accounts.

        Preconditions: ``workspace_id`` identifies an existing workspace.
        Concurrency: locks the target ``Account`` row with ``SELECT ... FOR UPDATE``
        so status transitions cannot race with concurrent account updates.
        Postconditions: the ``TenantAccountJoin`` row exists with ``role``; if the
        account was ``UNINITIALIZED``, its status becomes ``ACTIVE`` with
        ``initialized_at`` set in the same commit while other statuses stay
        unchanged; the returned ``WorkspaceMemberWrite`` carries the committed
        account status.
        """
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id, with_for_update=True)
            if account is None:
                raise MemberNotInTenantError("Member not in tenant.")
            membership = session.scalar(
                select(TenantAccountJoin)
                .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id)
                .limit(1)
            )
            created = membership is None
            previous_role = None if membership is None else TenantAccountRole(membership.role)
            if membership is None:
                session.add(TenantAccountJoin(tenant_id=workspace_id, account_id=account_id, role=role))
            else:
                membership.role = role
            if role == TenantAccountRole.OWNER:
                owner_id = session.scalar(
                    select(TenantAccountJoin.account_id)
                    .where(
                        TenantAccountJoin.tenant_id == workspace_id,
                        TenantAccountJoin.role == TenantAccountRole.OWNER,
                        TenantAccountJoin.account_id != account_id,
                    )
                    .limit(1)
                )
                if owner_id is not None:
                    raise WorkspaceAlreadyHasOwnerError("Tenant already has an owner.")
            if account.status == AccountStatus.UNINITIALIZED:
                account.status = AccountStatus.ACTIVE
                account.initialized_at = naive_utc_now()
            if previous_role != role:
                from services.knowledge_fs.membership_changes import (
                    KnowledgeFSWorkspaceMembershipChange,
                    apply_workspace_membership_change,
                )

                apply_workspace_membership_change(
                    session=session,
                    tenant_id=workspace_id,
                    actor_account_id=actor_account_id or account_id,
                    account_ids=(account_id,),
                    change=(
                        KnowledgeFSWorkspaceMembershipChange.MEMBER_ADDED
                        if created
                        else KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED
                    ),
                )
            return WorkspaceMemberWrite(workspace_id, account_id, role.value, account.status.value, created)

    @override
    def update_member_role(
        self,
        *,
        workspace_id: str,
        actor_account_id: str,
        account_id: str,
        role: TenantAccountRole,
        previous_owner_account_ids: Sequence[str] = (),
    ) -> None:
        with self._session_factory.begin() as session:
            workspace = session.scalar(
                select(Tenant)
                .where(Tenant.id == workspace_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if workspace is None:
                raise WorkspaceNotFoundError()

            memberships = tuple(
                session.scalars(
                    select(TenantAccountJoin)
                    .where(
                        TenantAccountJoin.tenant_id == workspace_id,
                        TenantAccountJoin.account_id.in_(tuple(sorted({actor_account_id, account_id}))),
                    )
                    .order_by(TenantAccountJoin.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            membership_by_account = {membership.account_id: membership for membership in memberships}
            membership = membership_by_account.get(account_id)
            if membership is None:
                raise MemberNotInTenantError("Member not in tenant.")
            affected_account_ids = [account_id, *previous_owner_account_ids]
            if role == TenantAccountRole.OWNER:
                actor_membership = membership_by_account.get(actor_account_id)
                if actor_membership is None or actor_membership.role != TenantAccountRole.OWNER:
                    raise NoPermissionError("Only the current workspace owner can transfer ownership.")
                owners = tuple(
                    session.scalars(
                        select(TenantAccountJoin)
                        .where(
                            TenantAccountJoin.tenant_id == workspace_id,
                            TenantAccountJoin.role == TenantAccountRole.OWNER,
                        )
                        .order_by(TenantAccountJoin.id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                )
                if len(owners) != 1 or owners[0].account_id != actor_account_id:
                    raise NoPermissionError("Workspace ownership changed before the transfer completed.")
                actor_membership.role = TenantAccountRole.NORMAL
                affected_account_ids.append(actor_account_id)
            membership.role = role
            from services.knowledge_fs.membership_changes import (
                KnowledgeFSWorkspaceMembershipChange,
                apply_workspace_membership_change,
            )

            apply_workspace_membership_change(
                session=session,
                tenant_id=workspace_id,
                actor_account_id=actor_account_id,
                account_ids=tuple(affected_account_ids),
                change=KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED,
            )

    def list_member_ids(self, workspace_id: str, *, offset: int, limit: int) -> tuple[str, ...]:
        with self._session_factory() as session:
            return tuple(
                session.scalars(
                    select(TenantAccountJoin.account_id)
                    .where(TenantAccountJoin.tenant_id == workspace_id)
                    .order_by(TenantAccountJoin.id)
                    .offset(offset)
                    .limit(limit)
                )
            )

    def count_members(self, workspace_id: str) -> int:
        with self._session_factory() as session:
            return (
                session.scalar(
                    select(func.count(TenantAccountJoin.id)).where(TenantAccountJoin.tenant_id == workspace_id)
                )
                or 0
            )

    @override
    def rename(self, *, workspace_id: str, account_id: str, name: str) -> WorkspaceSnapshot:
        with self._session_factory.begin() as session:
            tenant = session.get(Tenant, workspace_id)
            if tenant is None:
                raise WorkspaceNotFoundError()
            snapshot = self._account_snapshot(session, tenant, account_id)
            tenant.name = name
            return replace(snapshot, name=name)

    @override
    def update_custom_config(
        self, *, workspace_id: str, account_id: str, changes: WorkspaceCustomConfig
    ) -> WorkspaceSnapshot:
        with self._session_factory.begin() as session:
            tenant = session.scalar(select(Tenant).where(Tenant.id == workspace_id).with_for_update())
            if tenant is None:
                raise WorkspaceNotFoundError()
            snapshot = self._account_snapshot(session, tenant, account_id)
            previous_logo_id = snapshot.custom_config.replace_webapp_logo
            if changes.replace_webapp_logo and changes.replace_webapp_logo != previous_logo_id:
                lock_and_validate_owned_upload_files_in_session(
                    session,
                    tenant_id=workspace_id,
                    upload_file_ids=(changes.replace_webapp_logo,),
                )
            tenant.custom_config_dict = {
                "remove_webapp_brand": changes.remove_webapp_brand,
                "replace_webapp_logo": changes.replace_webapp_logo,
            }
            return replace(snapshot, custom_config=changes)

    @staticmethod
    def _to_inner_workspace_record(row: Tenant) -> InnerWorkspaceRecord:
        return InnerWorkspaceRecord(
            id=row.id,
            name=row.name,
            plan=row.plan,
            status=str(row.status),
            custom_config=row.custom_config,
            encrypt_public_key=row.encrypt_public_key,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_inner_member_record(row: TenantAccountJoin) -> InnerWorkspaceMemberRecord:
        return InnerWorkspaceMemberRecord(
            id=row.id,
            tenant_id=row.tenant_id,
            account_id=row.account_id,
            role=str(row.role),
            current=row.current,
            invited_by=row.invited_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def search_workspaces(self, params: InnerWorkspaceSearchParams) -> PageResult[InnerWorkspaceRecord]:
        """Search workspaces matching ``params`` with deterministic ordering."""
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Tenant.id, params.id_in))
        if params.name is not None:
            conditions.append(Tenant.name == params.name)
        if params.name_ieq is not None:
            conditions.append(func.lower(Tenant.name) == params.name_ieq.lower())
        if params.name_icontains is not None:
            conditions.append(icontains(Tenant.name, params.name_icontains))
        if params.status is not None:
            conditions.append(Tenant.status == params.status)
        if params.created_at_gte is not None:
            conditions.append(Tenant.created_at >= params.created_at_gte)

        sort_columns: dict[WorkspaceSortField, Any] = {
            WorkspaceSortField.CREATED_AT: Tenant.created_at,
            WorkspaceSortField.NAME: Tenant.name,
            WorkspaceSortField.ID: Tenant.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], Tenant.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(Tenant.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(Tenant).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(self._to_inner_workspace_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get_workspaces(self, ids: Sequence[str]) -> tuple[InnerWorkspaceRecord, ...]:
        """Fetch workspaces matching ``ids``."""
        with self._session_factory() as session:
            rows = session.scalars(select(Tenant).where(chunked_in(Tenant.id, ids))).all()
            return tuple(self._to_inner_workspace_record(row) for row in rows)

    def get_workspace(self, workspace_id: str) -> InnerWorkspaceRecord | None:
        """Fetch one workspace by primary key."""
        with self._session_factory() as session:
            row = session.get(Tenant, workspace_id)
            return None if row is None else self._to_inner_workspace_record(row)

    def search_members(self, params: InnerWorkspaceMemberSearchParams) -> PageResult[InnerWorkspaceMemberRecord]:
        """Search workspace memberships matching ``params``."""
        conditions: list[ColumnElement[bool]] = []
        if params.workspace_id_in is not None:
            conditions.append(chunked_in(TenantAccountJoin.tenant_id, params.workspace_id_in))
        if params.account_id_in is not None:
            conditions.append(chunked_in(TenantAccountJoin.account_id, params.account_id_in))
        if params.role is not None:
            conditions.append(TenantAccountJoin.role == params.role)
        if params.invited_by is not None:
            conditions.append(TenantAccountJoin.invited_by == params.invited_by)
        if params.current is not None:
            conditions.append(TenantAccountJoin.current.is_(params.current))

        sort_columns: dict[WorkspaceMemberSortField, Any] = {
            WorkspaceMemberSortField.CREATED_AT: TenantAccountJoin.created_at,
            WorkspaceMemberSortField.ID: TenantAccountJoin.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], TenantAccountJoin.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(TenantAccountJoin.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(TenantAccountJoin)
                .where(*conditions)
                .order_by(*order_exprs)
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            items = tuple(self._to_inner_member_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def update_workspace(self, workspace_id: str, data: InnerWorkspaceUpdateInput) -> InnerWorkspaceRecord:
        """Update non-None fields of ``Tenant`` in one transaction."""
        with self._session_factory.begin() as session:
            tenant = session.get(Tenant, workspace_id)
            if tenant is None:
                raise InnerWorkspaceNotFoundError("workspace not found")
            if data.name is not None:
                tenant.name = data.name
            if data.status is not None:
                tenant.status = TenantStatus(data.status)
            session.flush()
            session.refresh(tenant)
            return self._to_inner_workspace_record(tenant)

    def delete_workspace(self, workspace_id: str) -> None:
        """Delete ``Tenant`` and all its ``TenantAccountJoin`` rows atomically."""
        with self._session_factory.begin() as session:
            tenant = session.get(Tenant, workspace_id)
            if tenant is None:
                raise InnerWorkspaceNotFoundError("workspace not found")
            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.tenant_id == workspace_id))
            session.delete(tenant)

    def add_member(self, data: InnerWorkspaceMemberAddInput) -> InnerWorkspaceMemberRecord:
        """Idempotently add an account to a workspace."""
        try:
            with self._session_factory.begin() as session:
                existing = session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == data.workspace_id,
                        TenantAccountJoin.account_id == data.account_id,
                    )
                )
                if existing is not None:
                    if data.current and not existing.current:
                        existing.current = True
                        session.flush()
                        session.refresh(existing)
                    return self._to_inner_member_record(existing)

                join = TenantAccountJoin(
                    tenant_id=data.workspace_id,
                    account_id=data.account_id,
                    role=TenantAccountRole(data.role),
                    current=data.current,
                    invited_by=data.invited_by,
                )
                session.add(join)
                session.flush()
                from services.knowledge_fs.membership_changes import (
                    KnowledgeFSWorkspaceMembershipChange,
                    apply_workspace_membership_change,
                )

                apply_workspace_membership_change(
                    session=session,
                    tenant_id=data.workspace_id,
                    actor_account_id=data.invited_by or data.account_id,
                    account_ids=(data.account_id,),
                    change=KnowledgeFSWorkspaceMembershipChange.MEMBER_ADDED,
                )
                session.refresh(join)
                return self._to_inner_member_record(join)
        except IntegrityError:
            with self._session_factory() as session:
                existing = session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == data.workspace_id,
                        TenantAccountJoin.account_id == data.account_id,
                    )
                )
                if existing is not None:
                    return self._to_inner_member_record(existing)
            raise InnerWorkspaceMemberConflictError("workspace member already exists") from None

    def update_member(self, join_id: str, data: InnerWorkspaceMemberUpdateInput) -> InnerWorkspaceMemberRecord:
        """Update a workspace membership row with optional ``expected_role`` CAS guard."""
        with self._session_factory.begin() as session:
            join = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.id == join_id).with_for_update())
            if join is None:
                raise InnerWorkspaceMemberNotFoundError("workspace member not found")
            if data.expected_role is not None and str(join.role) != data.expected_role:
                raise InnerWorkspaceMemberConflictError("workspace member role changed concurrently")
            previous_role = join.role
            if data.role is not None:
                join.role = TenantAccountRole(data.role)
            if data.current is not None:
                join.current = data.current
            session.flush()
            if data.role is not None and join.role != previous_role:
                from services.knowledge_fs.membership_changes import (
                    KnowledgeFSWorkspaceMembershipChange,
                    apply_workspace_membership_change,
                )

                apply_workspace_membership_change(
                    session=session,
                    tenant_id=join.tenant_id,
                    actor_account_id=join.account_id,
                    account_ids=(join.account_id,),
                    change=KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED,
                )
            session.refresh(join)
            return self._to_inner_member_record(join)

    def delete_member(self, join_id: str) -> None:
        """Delete a single membership row by primary key."""
        with self._session_factory.begin() as session:
            join = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.id == join_id).with_for_update())
            if join is None:
                raise InnerWorkspaceMemberNotFoundError("workspace member not found")
            workspace_id = join.tenant_id
            removed_account_id = join.account_id
            session.delete(join)
            session.flush()
            replacement_owner_id = session.scalar(self._owner_id_query(workspace_id))
            if replacement_owner_id is not None and replacement_owner_id != removed_account_id:
                from services.knowledge_fs.membership_changes import (
                    KnowledgeFSWorkspaceMembershipChange,
                    apply_workspace_membership_change,
                )

                apply_workspace_membership_change(
                    session=session,
                    tenant_id=workspace_id,
                    actor_account_id=replacement_owner_id,
                    account_ids=(removed_account_id,),
                    change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
                    removed_account_id=removed_account_id,
                    replacement_owner_account_id=replacement_owner_id,
                )

    def batch_delete_members(self, data: InnerWorkspaceMemberBatchDeleteInput) -> int:
        """Delete membership rows matching constrained scope predicates."""
        conditions: list[ColumnElement[bool]] = []
        if data.workspace_id is not None:
            conditions.append(TenantAccountJoin.tenant_id == data.workspace_id)
        if data.account_id is not None:
            conditions.append(TenantAccountJoin.account_id == data.account_id)
        if data.join_ids:
            conditions.append(chunked_in(TenantAccountJoin.id, data.join_ids))
        if data.role_neq is not None:
            conditions.append(TenantAccountJoin.role != TenantAccountRole(data.role_neq))

        with self._session_factory.begin() as session:
            targets = list(
                session.execute(
                    select(TenantAccountJoin.id, TenantAccountJoin.tenant_id, TenantAccountJoin.account_id).where(
                        *conditions
                    )
                ).all()
            )
            if not targets:
                return 0
            target_ids = tuple(row.id for row in targets)
            result = session.execute(delete(TenantAccountJoin).where(chunked_in(TenantAccountJoin.id, target_ids)))
            deleted_count = max(int(result.rowcount or 0), 0) if isinstance(result, CursorResult) else 0
            session.flush()

            from services.knowledge_fs.membership_changes import (
                KnowledgeFSWorkspaceMembershipChange,
                apply_workspace_membership_change,
            )

            owners_by_tenant: dict[str, str | None] = {}
            for row in targets:
                if row.tenant_id not in owners_by_tenant:
                    owners_by_tenant[row.tenant_id] = session.scalar(self._owner_id_query(row.tenant_id))
                replacement_owner_id = owners_by_tenant[row.tenant_id]
                if replacement_owner_id is not None and replacement_owner_id != row.account_id:
                    apply_workspace_membership_change(
                        session=session,
                        tenant_id=row.tenant_id,
                        actor_account_id=replacement_owner_id,
                        account_ids=(row.account_id,),
                        change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
                        removed_account_id=row.account_id,
                        replacement_owner_account_id=replacement_owner_id,
                    )
            return deleted_count

    def transfer_ownership(
        self, data: InnerWorkspaceOwnershipTransferInput
    ) -> tuple[InnerWorkspaceMemberRecord, InnerWorkspaceMemberRecord]:
        """Atomically transfer workspace ownership under row locks on the workspace's joins."""
        with self._session_factory.begin() as session:
            joins = list(
                session.scalars(
                    select(TenantAccountJoin)
                    .where(TenantAccountJoin.tenant_id == data.workspace_id)
                    .order_by(TenantAccountJoin.id.asc())
                    .with_for_update()
                ).all()
            )
            owners = [row for row in joins if row.role == TenantAccountRole.OWNER]
            if len(owners) != 1 or owners[0].account_id != data.from_account_id:
                raise InnerWorkspaceMemberConflictError("workspace owner does not match from_account_id")

            target_matches = [row for row in joins if row.account_id == data.to_account_id]
            if not target_matches:
                raise InnerWorkspaceMemberNotFoundError("target account is not a member of the workspace")

            former_owner = owners[0]
            new_owner = target_matches[0]
            former_owner.role = TenantAccountRole(data.from_new_role)
            new_owner.role = TenantAccountRole.OWNER
            session.flush()
            from services.knowledge_fs.membership_changes import (
                KnowledgeFSWorkspaceMembershipChange,
                apply_workspace_membership_change,
            )

            apply_workspace_membership_change(
                session=session,
                tenant_id=data.workspace_id,
                actor_account_id=data.from_account_id,
                account_ids=(data.from_account_id, data.to_account_id),
                change=KnowledgeFSWorkspaceMembershipChange.ROLE_CHANGED,
            )
            session.refresh(former_owner)
            session.refresh(new_owner)
            return (self._to_inner_member_record(former_owner), self._to_inner_member_record(new_owner))


class WorkspaceMemberRemovalRepository(WorkspaceMemberRemovalStore):
    """Membership and resource writes bound to the member-removal transaction."""

    def __init__(self, session: Session, *, before_removal: Callable[[], None] | None = None) -> None:
        """Bind a transaction and an optional callback for validated removals."""
        self._session = session
        self._before_removal = before_removal

    @override
    def remove_member(
        self,
        *,
        workspace_id: str,
        account_id: str,
        actor_account_id: str,
        require_privileged_operator: bool,
    ) -> WorkspaceMemberRemoval:
        """Recheck removal eligibility under workspace and membership locks.

        The caller admits the actor and owns the transaction. When the workspace,
        actor, member and owner pass validation, run the callback before deleting
        the membership and reassigning its resources. The caller commits or rolls
        back the callback and removal writes together.
        """
        session = self._session
        workspace = session.scalar(
            select(Tenant).where(Tenant.id == workspace_id).with_for_update().execution_options(populate_existing=True)
        )
        if workspace is None:
            raise WorkspaceNotFoundError()
        account = session.get(Account, account_id)
        memberships = session.scalars(
            select(TenantAccountJoin)
            .where(
                TenantAccountJoin.tenant_id == workspace_id,
                TenantAccountJoin.account_id.in_(tuple(sorted({actor_account_id, account_id}))),
            )
            .order_by(TenantAccountJoin.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        membership_by_account = {membership.account_id: membership for membership in memberships}
        membership = membership_by_account.get(account_id)
        if account is None or membership is None:
            raise MemberNotInTenantError("Member not in tenant.")
        actor_membership = membership_by_account.get(actor_account_id)
        if actor_membership is None:
            raise NoPermissionError("Operator is no longer a workspace member.")
        if require_privileged_operator and actor_membership.role not in {
            TenantAccountRole.OWNER,
            TenantAccountRole.ADMIN,
        }:
            raise NoPermissionError("Operator no longer has permission to remove members.")
        if membership.role == TenantAccountRole.OWNER:
            raise NoPermissionError("The workspace owner cannot be removed.")
        owner_ids = tuple(
            session.scalars(
                select(TenantAccountJoin.account_id)
                .where(
                    TenantAccountJoin.tenant_id == workspace_id,
                    TenantAccountJoin.role == TenantAccountRole.OWNER,
                )
                .order_by(TenantAccountJoin.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if len(owner_ids) != 1:
            raise ValueError(f"Workspace owner not found for tenant {workspace_id}.")
        owner_id = owner_ids[0]
        if self._before_removal is not None:
            self._before_removal()

        session.execute(
            update(App).where(App.tenant_id == workspace_id, App.maintainer == account_id).values(maintainer=owner_id)
        )
        session.execute(
            update(Dataset)
            .where(Dataset.tenant_id == workspace_id, Dataset.maintainer == account_id)
            .values(maintainer=owner_id)
        )
        from services.knowledge_fs.membership_changes import (
            KnowledgeFSWorkspaceMembershipChange,
            apply_workspace_membership_change,
        )

        apply_workspace_membership_change(
            session=session,
            tenant_id=workspace_id,
            actor_account_id=actor_account_id,
            account_ids=(account_id,),
            change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
            removed_account_id=account_id,
            replacement_owner_account_id=owner_id,
        )
        session.delete(membership)
        return WorkspaceMemberRemoval(account_id, account.email)
