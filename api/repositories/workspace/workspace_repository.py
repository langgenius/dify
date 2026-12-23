"""Workspace persistence shared by account queries and workspace use cases."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import override

from sqlalchemy import Select, case, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from enums.account import TenantAccountJoinStatus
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
    WorkspaceMemberDisabledError,
    WorkSpaceNotAllowedCreateError,
    WorkspaceNotFoundError,
    WorkspaceNotLinkedError,
    WorkspaceOwnerNotFoundError,
)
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
from services.workspace.member_service import WorkspaceMemberQuery, WorkspaceMemberRemovalStore, WorkspaceMemberStore
from services.workspace.service import WorkspaceQuery, WorkspaceStore


def _lock_workspace_row(session: Session, *, workspace_id: str) -> Tenant | None:
    """Lock the workspace row before reading or mutating memberships.

    Serializes member removal and seat backfill with Billing plan reconciliation
    and invitation acceptance until commit.
    """
    if session.get_bind().dialect.name == "sqlite":
        # SQLite ignores SELECT ... FOR UPDATE; a no-op write acquires its write lock
        # before reading memberships so concurrent writers serialize instead of deadlocking.
        session.execute(
            update(Tenant).where(Tenant.id == workspace_id).values(id=Tenant.id, updated_at=Tenant.updated_at)
        )
        return session.scalar(select(Tenant).where(Tenant.id == workspace_id).execution_options(populate_existing=True))
    return session.scalar(
        select(Tenant).where(Tenant.id == workspace_id).with_for_update().execution_options(populate_existing=True)
    )


def _backfill_removed_member_seat(session: Session, *, workspace_id: str) -> None:
    """After staging one valid-seat removal under the workspace lock, restore at most one disabled member.

    Transferring an existing valid seat cannot increase availability. Plan reconciliation
    owns limit changes; a lost status transition must roll back the removal too.
    """
    session.flush()
    candidate_id = session.scalar(
        select(TenantAccountJoin.id)
        .join(Account, Account.id == TenantAccountJoin.account_id)
        .where(
            TenantAccountJoin.tenant_id == workspace_id,
            TenantAccountJoin.role != TenantAccountRole.OWNER,
            TenantAccountJoin.status == TenantAccountJoinStatus.DISABLED,
            Account.status == AccountStatus.ACTIVE,
        )
        .order_by(
            Account.last_active_at.is_(None),
            Account.last_active_at.desc(),
            TenantAccountJoin.account_id,
        )
        .limit(1)
    )
    if candidate_id is None:
        return
    result = session.execute(
        update(TenantAccountJoin)
        .where(
            TenantAccountJoin.tenant_id == workspace_id,
            TenantAccountJoin.id == candidate_id,
            TenantAccountJoin.status == TenantAccountJoinStatus.DISABLED,
        )
        .values(
            status=TenantAccountJoinStatus.ACTIVE,
            updated_at=TenantAccountJoin.updated_at,
        )
    )
    if not (isinstance(result, CursorResult) and result.rowcount == 1):
        raise StaleDataError("The disabled membership changed during member seat backfill")


def active_member_query(workspace_id: str, account_id: str) -> Select[tuple[TenantAccountRole]]:
    """Return a role only for a live account with an active seat in this open workspace."""
    return (
        select(TenantAccountJoin.role)
        .select_from(TenantAccountJoin)
        .join(Account, Account.id == TenantAccountJoin.account_id)
        .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
        .where(
            TenantAccountJoin.tenant_id == workspace_id,
            TenantAccountJoin.account_id == account_id,
            TenantAccountJoin.status == TenantAccountJoinStatus.ACTIVE,
            Account.status == AccountStatus.ACTIVE,
            Tenant.status == TenantStatus.NORMAL,
        )
    )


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
        """List an active account's open workspaces with active seats, oldest first, breaking ties by id."""
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(Tenant.id)
                    .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                    .join(Account, Account.id == TenantAccountJoin.account_id)
                    .where(
                        TenantAccountJoin.account_id == account_id,
                        TenantAccountJoin.status == TenantAccountJoinStatus.ACTIVE,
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
        """Return a queued operation's current role only while its original workspace seat remains active."""
        return self.active_member_role(tenant_id, account_id)

    def provision(
        self,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None = None,
        only_if_no_active_workspace: bool = False,
        only_if_no_usable_workspace: bool = False,
        set_as_current: bool = False,
        before_commit: Callable[[], None],
        first_workspace_after_joining: str | None = None,
        requested_workspace: tuple[str, str] | None = None,
    ) -> CreatedWorkspace | None:
        """Commit the account, workspace, membership and defaults as one aggregate.

        Initial-workspace and self-service recovery creations hold the owner's row lock
        from the eligibility check through preparation and commit. Preparation deliberately
        runs inside this transaction: private-key writes and RBAC bindings cannot be rolled
        back locally, so a competing sign-in or duplicate recovery request must skip before
        creating either. The application supplies these external actions; this repository
        only controls when they can run. ``before_commit`` verifies any admission lease
        after the aggregate flushes and immediately before commit. Notifications run after
        this method commits.
        """
        with self._session_factory() as session:
            try:
                result = self._prepare_provisioning(
                    session,
                    prepare,
                    owner_id=owner_id,
                    account=account,
                    only_if_no_active_workspace=only_if_no_active_workspace,
                    only_if_no_usable_workspace=only_if_no_usable_workspace,
                    set_as_current=set_as_current,
                    before_commit=before_commit,
                    first_workspace_after_joining=first_workspace_after_joining,
                    requested_workspace=requested_workspace,
                )
            except BaseException:
                session.rollback()
                raise
            if result is None:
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
            return result

    @staticmethod
    def _prepare_provisioning(
        session: Session,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None,
        only_if_no_active_workspace: bool,
        only_if_no_usable_workspace: bool,
        set_as_current: bool,
        first_workspace_after_joining: str | None,
        before_commit: Callable[[], None],
        requested_workspace: tuple[str, str] | None,
    ) -> CreatedWorkspace | None:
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
            return None
        if only_if_no_usable_workspace:
            if owner is None or owner.status != AccountStatus.ACTIVE:
                raise WorkSpaceNotAllowedCreateError()
            has_usable_workspace = (
                session.scalar(
                    select(Tenant.id)
                    .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                    .where(
                        TenantAccountJoin.account_id == owner_id,
                        Tenant.status == TenantStatus.NORMAL,
                        TenantAccountJoin.status == TenantAccountJoinStatus.ACTIVE,
                    )
                    .limit(1)
                )
                is not None
            )
            if has_usable_workspace:
                return None
        if only_if_no_active_workspace or first_workspace_after_joining is not None:
            active_workspace_ids = session.scalars(
                select(Tenant.id)
                .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                .where(TenantAccountJoin.account_id == owner_id, Tenant.status == TenantStatus.NORMAL)
                .limit(2)
            ).all()
            if only_if_no_active_workspace and active_workspace_ids:
                return None
            if first_workspace_after_joining is not None and active_workspace_ids != [first_workspace_after_joining]:
                return None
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
            if set_as_current:
                session.execute(
                    update(TenantAccountJoin)
                    .where(TenantAccountJoin.account_id == owner_id, TenantAccountJoin.current.is_(True))
                    .values(current=False)
                )
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=owner_id,
                    role=TenantAccountRole.OWNER,
                    status=TenantAccountJoinStatus.ACTIVE,
                    current=set_as_current,
                    last_opened_at=naive_utc_now() if set_as_current else None,
                )
            )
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
        return CreatedWorkspace(
            tenant.id,
            tenant.name,
            tenant.plan,
            tenant.status.value,
            tenant.created_at,
            tenant.updated_at,
            tenant.encrypt_public_key,
            dict(tenant.custom_config_dict),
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
                TenantAccountJoin.status,
                TenantAccountJoin.current,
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
                    member_status=TenantAccountJoinStatus(member_status),
                    current=bool(is_current),
                )
                for workspace_id, name, status, created_at, last_opened_at, member_status, is_current in rows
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
        """Return whether the account belongs to any non-archived workspace (including disabled seats).

        Login paths rely on this check so disabled-only members still receive a Console account
        session and enter the workspace recovery flow without failing or auto-creating a workspace.
        """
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
        """Switch the account's current workspace to an active membership in ``workspace_id``.

        Preconditions: ``account_id`` and ``workspace_id`` identify the caller and target workspace.
        Postconditions: switches ``current`` only when the target workspace is normal and the
        target ``TenantAccountJoin.status`` is ``active``; raises ``WorkspaceNotLinkedError`` if
        unlinked or archived, and ``WorkspaceMemberDisabledError`` if the target seat is disabled,
        leaving existing ``current`` flags unchanged on failure.
        """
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
            if membership.status != TenantAccountJoinStatus.ACTIVE:
                raise WorkspaceMemberDisabledError()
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
            return replace(
                self._account_snapshot(session, tenant, account_id),
                current=True,
                member_status=TenantAccountJoinStatus(membership.status),
            )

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
            return tuple(
                replace(
                    self._snapshot(tenant, join.role),
                    current=join.current,
                    member_status=TenantAccountJoinStatus(join.status),
                )
                for tenant, join in rows
            )

    def find_membership(self, account_id: str, workspace_id: str) -> WorkspaceSnapshot | None:
        with self._session_factory() as session:
            row = session.execute(
                select(Tenant, TenantAccountJoin)
                .join(TenantAccountJoin, Tenant.id == TenantAccountJoin.tenant_id)
                .where(Tenant.id == workspace_id, TenantAccountJoin.account_id == account_id)
            ).first()
            return (
                replace(
                    self._snapshot(row[0], row[1].role),
                    current=row[1].current,
                    member_status=TenantAccountJoinStatus(row[1].status),
                )
                if row
                else None
            )

    def member_status(self, workspace_id: str, account_id: str) -> TenantAccountJoinStatus | None:
        """Read the seat status for this workspace/account pair, or None if it has no membership."""
        with self._session_factory() as session:
            return session.scalar(
                select(TenantAccountJoin.status).where(
                    TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id
                )
            )

    def member_access(
        self, workspace_id: str, account_id: str | None
    ) -> tuple[TenantAccountRole, TenantAccountJoinStatus] | None:
        """Read role and seat status for one workspace membership without querying Billing.

        Preconditions: ``workspace_id`` is a workspace identifier; ``account_id`` may be ``None``.
        Postconditions: returns ``(role, status)`` if a membership row exists, or ``None`` otherwise.
        """
        if not account_id:
            return None
        with self._session_factory() as session:
            row = session.execute(
                select(TenantAccountJoin.role, TenantAccountJoin.status).where(
                    TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id
                )
            ).one_or_none()
            if row is None:
                return None
            role, status = row._tuple()
            return TenantAccountRole(role), TenantAccountJoinStatus(status)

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
        """Return the current role only for an active account with an active seat in an open workspace."""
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
        """Read one workspace's seats independently of account status, which alone determines pending counts.

        Apply literal substring search and deterministic ordering for pages."""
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
                TenantAccountJoin.status.label("member_status"),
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
                    member_status=member_status,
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
                    member_status,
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
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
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
        """Count all retained membership rows for the workspace, including disabled seats, as Billing does."""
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
        backfill: bool = False,
    ) -> WorkspaceMemberRemoval:
        """Recheck removal eligibility under workspace and membership locks.

        The caller admits the actor and owns the transaction. When the workspace,
        actor, member and owner pass validation, run the callback before deleting
        the membership and reassigning its resources. When Cloud seat backfill is
        enabled, transfer a freed active seat in the same transaction. The caller
        commits or rolls back the callback and removal writes together.
        """
        session = self._session
        workspace = _lock_workspace_row(session, workspace_id=workspace_id)
        if workspace is None:
            raise WorkspaceNotFoundError()
        account = session.scalar(
            select(Account).where(Account.id == account_id).with_for_update().execution_options(populate_existing=True)
        )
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
        releases_valid_seat = (
            workspace.status == TenantStatus.NORMAL
            and membership.status == TenantAccountJoinStatus.ACTIVE
            and account.status == AccountStatus.ACTIVE
        )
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
        if backfill and releases_valid_seat:
            _backfill_removed_member_seat(session, workspace_id=workspace_id)
        return WorkspaceMemberRemoval(account_id, account.email)
