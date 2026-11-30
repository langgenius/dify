"""Workspace persistence shared by account queries and workspace use cases."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import override

from sqlalchemy import Row, Select, and_, case, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from core.human_input_v2.shared import AccountId
from libs.datetime_utils import naive_utc_now
from libs.helper import escape_like_pattern
from libs.pagination import clamp_pagination, paginate_query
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
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from services.account.contracts import AccountCreation
from services.account.login_service import ConsoleAuthWorkspaceQuery
from services.account_ports import AccountWorkspaceMembershipQuery, AccountWorkspaceSnapshotQuery
from services.app.query_service import DiscoveryWorkspaces
from services.entities.account_access_entities import AccountWorkspaceSnapshot
from services.errors.workspace import (
    MemberNotInTenantError,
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
from services.workspace.member_service import WorkspaceMemberQuery
from services.workspace.service import WorkspaceQuery, WorkspaceStore


class WorkspaceRepository(
    WorkspaceStore,
    WorkspaceQuery,
    AccountWorkspaceMembershipQuery,
    AccountWorkspaceSnapshotQuery,
    ConsoleAuthWorkspaceQuery,
    DeviceWorkspaceQuery,
    WorkspaceMemberQuery,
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

    def get_account_role(self, *, account_id: str, tenant_id: str) -> str | None:
        """Read the current membership role without loading or mutating an Account."""
        return self.get_legacy_role(workspace_id=tenant_id, account_id=account_id)

    def provision(
        self,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None = None,
        only_if_no_active_workspace: bool = False,
        first_workspace_after_joining: str | None = None,
    ) -> CreatedWorkspace | None:
        """Commit the account, workspace, membership and defaults as one aggregate.

        Initial-workspace creation holds the owner's row lock from the existence
        check through preparation and commit. Preparation deliberately runs inside
        this transaction: private-key writes and RBAC bindings cannot be rolled
        back locally, so a competing sign-in must skip before creating either.
        The application supplies these external actions; this repository only
        controls when they can run. Notifications run after this method commits.

        A recorded Builder origin is immutable. Migrations backfill historical
        origins; runtime assigns an origin only when committing a first creation.
        After invitation acceptance, the same lock guards the first creation and
        the account must still be active and belong only to the invited active
        workspace. The new owner membership does not become current.
        """
        with self._session_factory.begin() as session:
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
            if only_if_no_active_workspace or first_workspace_after_joining is not None:
                active_workspace_ids = session.scalars(
                    select(Tenant.id)
                    .join(TenantAccountJoin, TenantAccountJoin.tenant_id == Tenant.id)
                    .where(TenantAccountJoin.account_id == owner_id, Tenant.status == TenantStatus.NORMAL)
                    .limit(2)
                ).all()
                if only_if_no_active_workspace and active_workspace_ids:
                    return None
                if first_workspace_after_joining is not None and active_workspace_ids != [
                    first_workspace_after_joining
                ]:
                    return None
            creation = prepare()
            tenant = Tenant(name=creation.name, encrypt_public_key=creation.encrypt_public_key)
            tenant.id = creation.id
            session.add(tenant)
            if owner_id is not None:
                session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=owner_id, role=TenantAccountRole.OWNER))
                if account is None:
                    SQLAlchemyContactRepository(session).provision_account_backed_contact(AccountId(owner_id))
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

    def member_role(self, workspace_id: str, account_id: str | None) -> TenantAccountRole | None:
        if not account_id:
            return None
        with self._session_factory() as session:
            return session.execute(
                select(TenantAccountJoin.role).where(
                    TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id
                )
            ).scalar_one_or_none()

    def get_legacy_role(self, *, workspace_id: str, account_id: str) -> str | None:
        """Return one member's role without loading the whole workspace roster."""
        role = self.member_role(workspace_id, account_id)
        return role.value if role is not None else None

    @staticmethod
    def _member_record_stmt(
        workspace_id: str,
    ) -> Select[
        tuple[
            str,
            str,
            str,
            str | None,
            datetime | None,
            datetime,
            datetime,
            AccountStatus,
            TenantAccountRole,
        ]
    ]:
        """Build the base 9-column membership projection query for a workspace.

        Preconditions:
            ``workspace_id`` identifies the target tenant.

        Postconditions:
            Returns an unexecuted SQLAlchemy ``Select`` joining ``Account`` and
            ``TenantAccountJoin`` filtered to ``workspace_id``.

        Invariants:
            Column order matches ``_to_member_records`` unpacking order.
        """
        return (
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

    @staticmethod
    def _to_member_records(
        rows: Sequence[
            Row[
                tuple[
                    str,
                    str,
                    str,
                    str | None,
                    datetime | None,
                    datetime,
                    datetime,
                    AccountStatus,
                    TenantAccountRole,
                ]
            ]
        ],
    ) -> tuple[WorkspaceMemberRecord, ...]:
        """Convert projected SQLAlchemy membership rows into immutable ``WorkspaceMemberRecord`` tuples.

        Preconditions:
            ``rows`` were produced by executing a query built from ``_member_record_stmt``.

        Postconditions:
            Returns a tuple of ``WorkspaceMemberRecord`` in the same order as ``rows`` with
            enum values converted to their string representations.

        Invariants:
            Returned records hold plain values only and retain no ORM session references.
        """
        return tuple(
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
            ) in rows
        )

    @override
    def list_for_workspace(
        self, workspace_id: str, *, role: TenantAccountRole | None = None, account_ids: Sequence[str] | None = None
    ) -> tuple[WorkspaceMemberRecord, ...]:
        """Read membership snapshots without retaining a Session during role resolution.

        Preconditions:
            ``workspace_id`` identifies the target tenant; optional ``role`` and
            ``account_ids`` restrict matching memberships.

        Postconditions:
            Returns all matching ``WorkspaceMemberRecord`` snapshots; returns an empty
            tuple immediately when ``account_ids`` is an empty sequence.

        Invariants:
            The SQLAlchemy session is closed before returning.
        """
        if account_ids is not None and not account_ids:
            return ()

        stmt = self._member_record_stmt(workspace_id)
        if role is not None:
            stmt = stmt.where(TenantAccountJoin.role == role)
        if account_ids is not None:
            stmt = stmt.where(Account.id.in_(account_ids))

        with self._session_factory() as session:
            return self._to_member_records(session.execute(stmt).all())

    @override
    def list_page_for_workspace(
        self,
        workspace_id: str,
        *,
        page: int,
        limit: int,
        keyword: str | None = None,
        role: TenantAccountRole | None = None,
    ) -> WorkspaceMemberPage:
        """Read one deterministic page of workspace members using SQL pagination.

        Preconditions:
            ``workspace_id`` identifies the target tenant; ``page`` and ``limit`` are
            clamped via ``clamp_pagination``; optional ``keyword`` and ``role`` filter
            the result set.

        Postconditions:
            Returns a ``WorkspaceMemberPage`` with up to ``limit`` members ordered by
            ``(TenantAccountJoin.created_at ASC, Account.id ASC)``, filtered ``total``,
            and unfiltered ``workspace_total`` / ``workspace_pending`` counts. Skips the
            page query when ``(page - 1) * limit >= total``.

        Invariants:
            The SQLAlchemy session is closed before returning; LIKE metacharacters in
            ``keyword`` are escaped before querying.
        """
        page, limit = clamp_pagination(page, limit)
        workspace_filter = TenantAccountJoin.tenant_id == workspace_id
        filters = []
        if role is not None:
            filters.append(TenantAccountJoin.role == role)
        normalized_keyword = keyword.strip() if keyword else ""
        if normalized_keyword:
            pattern = f"%{escape_like_pattern(normalized_keyword)}%"
            filters.append(
                or_(
                    Account.name.ilike(pattern, escape="\\"),
                    Account.email.ilike(pattern, escape="\\"),
                )
            )

        matching_count = func.count(case((and_(*filters), 1))) if filters else func.count()
        count_stmt = (
            select(
                matching_count,
                func.count(),
                func.count(case((Account.status == AccountStatus.PENDING, 1))),
            )
            .select_from(Account)
            .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
            .where(workspace_filter)
        )
        page_stmt = (
            self._member_record_stmt(workspace_id)
            .where(*filters)
            .order_by(TenantAccountJoin.created_at.asc(), Account.id.asc())
            .limit(limit)
            .offset((page - 1) * limit)
        )

        with self._session_factory() as session:
            total, workspace_total, workspace_pending = session.execute(count_stmt).one()
            rows = session.execute(page_stmt).all() if (page - 1) * limit < total else []
            return WorkspaceMemberPage(
                members=self._to_member_records(rows),
                total=total,
                workspace_total=workspace_total,
                workspace_pending=workspace_pending,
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

    def owner_id(self, workspace_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(
                select(TenantAccountJoin.account_id)
                .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
                .limit(1)
            )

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
            # Membership writes repair missing Contact identities for existing accounts.
            SQLAlchemyContactRepository(session).provision_account_backed_contact(AccountId(account_id))
            if previous_role is not role:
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

    def remove_member(
        self,
        *,
        workspace_id: str,
        account_id: str,
        owner_id: str,
        actor_account_id: str,
    ) -> WorkspaceMemberRemoval:
        """Remove one membership and hand the member's resources to ``owner_id``; the account itself is kept."""
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            membership = session.scalar(
                select(TenantAccountJoin)
                .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id)
                .limit(1)
            )
            if account is None or membership is None:
                raise MemberNotInTenantError("Member not in tenant.")
            session.execute(
                update(App)
                .where(App.tenant_id == workspace_id, App.maintainer == account_id)
                .values(maintainer=owner_id)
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

    def update_member_role(
        self,
        *,
        workspace_id: str,
        account_id: str,
        role: TenantAccountRole,
        actor_account_id: str,
        previous_owner_account_ids: Sequence[str] = (),
    ) -> None:
        with self._session_factory.begin() as session:
            membership = session.scalar(
                select(TenantAccountJoin)
                .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.account_id == account_id)
                .limit(1)
            )
            if membership is None:
                raise MemberNotInTenantError("Member not in tenant.")
            affected_account_ids = [account_id, *previous_owner_account_ids]
            if role == TenantAccountRole.OWNER:
                owner = session.scalar(
                    select(TenantAccountJoin)
                    .where(
                        TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.role == TenantAccountRole.OWNER
                    )
                    .limit(1)
                )
                if owner:
                    affected_account_ids.append(str(owner.account_id))
                    owner.role = TenantAccountRole.NORMAL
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
            tenant = session.get(Tenant, workspace_id)
            if tenant is None:
                raise WorkspaceNotFoundError()
            snapshot = self._account_snapshot(session, tenant, account_id)
            tenant.custom_config_dict = {
                "remove_webapp_brand": changes.remove_webapp_brand,
                "replace_webapp_logo": changes.replace_webapp_logo,
            }
            return replace(snapshot, custom_config=changes)
