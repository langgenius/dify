"""SQLAlchemy implementation of the account persistence port."""

from collections.abc import Sequence
from datetime import datetime
from typing import override
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, delete, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from core.human_input_v2.shared import AccountId
from domain.accounts.account_status import AccountState, StatusTransition, is_disabled, plan_status_transition
from domain.accounts.email_change import EmailChangeKind, classify_email_change
from enums.account import TenantAccountRole
from libs.datetime_utils import ensure_naive_utc, naive_utc_now
from models.account import (
    Account,
    AccountIntegrate,
    AccountStatus,
    InvitationCode,
    InvitationCodeStatus,
    Tenant,
    TenantAccountJoin,
    TenantStatus,
)
from models.model import UploadFile
from repositories.account.avatar import eligible_avatar_file_conditions, owned_avatar_file_conditions
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.workspace.member_resources import hand_off_removed_member_resources, lock_workspace_owner
from services.account.contracts import AccountCreation
from services.account.login_service import ConsoleAuthAccountRepository
from services.account.managed_service import (
    LoginCompletion,
    LoginCompletionStatus,
    ManagedAccountChange,
    ManagedAccountDeletion,
    ManagedAccountRecord,
    ManagedAccountStore,
    ManagedAccountWrite,
)
from services.account_email import normalize_email
from services.account_errors import (
    AccountIsWorkspaceOwnerError,
    AccountNormalizedEmailAlreadyInUseError,
    AccountNotFoundError,
    AvatarFileNotFoundError,
)
from services.account_ports import AccountAvatarQuery, AccountRepository
from services.account_profile_service import AccountProfileStore
from services.entities.account_entities import (
    AccountAuthenticationSnapshot,
    AccountCredentials,
    AccountEmailResetResult,
    AccountEmailResetStatus,
    AccountInitialization,
    AccountInitializationResult,
    AccountInitializationStatus,
    AccountPasswordDigest,
    AccountProfile,
    AccountProfileChanges,
    AccountSnapshot,
)
from services.entities.account_login_entities import (
    AccountSessionPreparation,
    LoginAccountSnapshot,
    PasswordLoginCompletion,
)

_file_access = DatabaseFileAccessController()


def _normalized_uuid(value: str) -> str | None:
    """Return the canonical UUID spelling, or None for an invalid reference."""
    try:
        return str(UUID(value))
    except ValueError:
        return None


class SQLAlchemyAccountRepository(
    AccountRepository,
    ConsoleAuthAccountRepository,
    AccountProfileStore,
    AccountAvatarQuery,
    ManagedAccountStore,
):
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def get(self, account_id: str) -> AccountSnapshot | None:
        account = self.get_model(account_id)
        return self._to_snapshot(account) if account is not None else None

    def get_model(self, account_id: str) -> Account | None:
        """Load a detached identity for framework adapters that require Account."""
        with self._session_factory() as session:
            return session.get(Account, account_id)

    def get_workspace_identity(self, account_id: str, workspace_id: str) -> Account | None:
        """Materialize an active workspace owner's identity without changing active membership."""
        with self._session_factory() as session:
            account = session.scalar(
                select(Account)
                .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    Account.id == account_id,
                    Tenant.id == workspace_id,
                    Tenant.status == TenantStatus.NORMAL,
                    TenantAccountJoin.role == TenantAccountRole.OWNER,
                )
                .limit(1)
            )
            if account is None:
                return None
            account.set_tenant_id_with_session(workspace_id, session=session)
            if account.current_tenant_id != workspace_id or account.role != TenantAccountRole.OWNER:
                return None
            return account

    @override
    def get_profile(self, account_id: str) -> AccountProfile | None:
        """Scope profile and membership existence to the same Account in one read.

        Archived tenants count as existing associations. Dangling memberships do
        not count, and other accounts' memberships cannot affect either flag.
        """
        memberships = (
            select(TenantAccountJoin.id)
            .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
            .where(TenantAccountJoin.account_id == Account.id)
            .correlate(Account)
        )
        with self._session_factory() as session:
            row = session.execute(
                select(
                    Account,
                    memberships.where(TenantAccountJoin.role == TenantAccountRole.OWNER).exists(),
                    memberships.exists(),
                ).where(Account.id == account_id)
            ).one_or_none()
            if row is None:
                return None
            account, has_owned_tenant, has_tenant = row._tuple()
            return AccountProfile.from_account(
                self._to_snapshot(account), has_owned_tenant=has_owned_tenant, has_tenant=has_tenant
            )

    def names_and_emails(self, account_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        """The name and email of each account that exists, by id."""
        if not account_ids:
            return {}
        with self._session_factory() as session:
            rows = session.execute(
                select(Account.id, Account.name, Account.email).where(Account.id.in_(account_ids))
            ).tuples()
            return {account_id: (name, email) for account_id, name, email in rows}

    def find_identity(self, email: str, *, case_fallback: bool = False) -> Account | None:
        """Prefer an exact email match, then the oldest normalized match when requested.

        SSO identities can retain mixed-case emails while callers supply lowercase
        addresses. Normalized emails are indexed but may have historical duplicates.
        """
        with self._session_factory() as session:
            account = session.execute(select(Account).where(Account.email == email)).scalar_one_or_none()
            if account is None and case_fallback:
                account = session.execute(
                    select(Account)
                    .where(Account.normalized_email == normalize_email(email))
                    .order_by(Account.created_at)
                    .limit(1)
                ).scalar_one_or_none()
            return account

    def load_identity(self, account_id: str, *, now: datetime) -> Account | None:
        """Resolve an active workspace and materialize the Flask identity before closing its Session."""
        with self._session_factory(expire_on_commit=False) as session:
            account = session.get(Account, account_id)
            if account is None or account.status == AccountStatus.BANNED:
                return account
            membership = session.scalar(
                select(TenantAccountJoin)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    TenantAccountJoin.account_id == account_id,
                    TenantAccountJoin.current.is_(True),
                    Tenant.status == TenantStatus.NORMAL,
                )
                .limit(1)
            )
            if membership is None:
                session.execute(
                    update(TenantAccountJoin)
                    .where(TenantAccountJoin.account_id == account_id, TenantAccountJoin.current.is_(True))
                    .values(current=False)
                )
                membership = session.scalar(
                    select(TenantAccountJoin)
                    .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                    .where(
                        TenantAccountJoin.account_id == account_id,
                        Tenant.status == TenantStatus.NORMAL,
                    )
                    .order_by(TenantAccountJoin.id.asc())
                    .limit(1)
                )
                if membership is None:
                    session.commit()
                    return None
                membership.current = True
                membership.last_opened_at = now
                session.commit()
            account.set_tenant_id_with_session(membership.tenant_id, session=session)
            return account

    def touch_activity(self, account_id: str, *, now: datetime, before: datetime, touch_updated_at: bool) -> None:
        with self._session_factory.begin() as session:
            values: dict[str, object] = {"last_active_at": now}
            if touch_updated_at:
                values["updated_at"] = func.current_timestamp()
            session.execute(
                update(Account).where(Account.id == account_id, Account.last_active_at < before).values(**values)
            )

    def record_end_user_handoff(self, account_id: str, *, occurred_at: datetime) -> None:
        """For an admitted Account, persist the minimum event time as naive UTC, even on reordered writes."""
        at = ensure_naive_utc(occurred_at)
        with self._session_factory.begin() as session:
            session.execute(
                update(Account)
                .where(
                    Account.id == account_id,
                    Account.status.in_((AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED)),
                    or_(Account.be_end_user_at.is_(None), Account.be_end_user_at > at),
                )
                .values(be_end_user_at=at)
            )

    @override
    def find_by_email(self, email: str) -> AccountSnapshot | None:
        account = self.find_identity(email, case_fallback=True)
        return self._to_snapshot(account) if account is not None else None

    def find_first_by_email(self, email: str) -> AccountSnapshot | None:
        """Preserve internal provisioning's exact, first-match email lookup.

        Accounts may still have duplicate email addresses during normalization;
        unlike authentication, this endpoint historically selects one match.
        """
        with self._session_factory() as session:
            account = session.scalar(select(Account).where(Account.email == email).limit(1))
            return self._to_snapshot(account) if account is not None else None

    def normalized_email_exists(self, email: str) -> bool:
        with self._session_factory() as session:
            return (
                session.scalar(select(Account.id).where(Account.normalized_email == normalize_email(email)).limit(1))
                is not None
            )

    def create(self, creation: AccountCreation) -> AccountSnapshot:
        with self._session_factory.begin() as session:
            return self._to_snapshot(self.add(creation, session=session))

    @staticmethod
    def add(creation: AccountCreation, *, session: Session) -> Account:
        """Share account insertion with aggregate repositories without owning their commit.

        Raises ``AccountNormalizedEmailAlreadyInUseError`` when any
        account already holds the email identity.
        """
        if _email_held_by_other(session, creation.email, account_id=None):
            raise AccountNormalizedEmailAlreadyInUseError("An account with an equivalent email already exists.")
        account = Account(
            name=creation.name,
            email=creation.email,
            normalized_email=normalize_email(creation.email),
            password=creation.password.password_hash if creation.password else None,
            password_salt=creation.password.password_salt if creation.password else None,
            interface_language=creation.interface_language,
            interface_theme=creation.interface_theme,
            timezone=creation.timezone,
            last_login_ip=creation.ip_address,
            status=AccountStatus(creation.status),
            initialized_at=creation.initialized_at,
        )
        account.id = creation.id
        session.add(account)
        session.flush()
        # Keep the stable Contact identity in the caller's account transaction.
        SQLAlchemyContactRepository(session).provision_account_backed_contact(AccountId(account.id))
        return account

    @override
    def activate_pending(self, account_id: str, *, initialized_at: datetime) -> None:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None or account.status != AccountStatus.PENDING:
                return
            account.status = AccountStatus.ACTIVE
            account.initialized_at = initialized_at

    @override
    def get_credentials(self, account_id: str) -> AccountCredentials | None:
        with self._session_factory() as session:
            account = session.get(Account, account_id)
            if account is None:
                return None
            return AccountCredentials(password_hash=account.password, password_salt=account.password_salt)

    @override
    def find_for_authentication(self, email: str) -> AccountAuthenticationSnapshot | None:
        """Find an exact email match, falling back to the oldest normalized match."""
        with self._session_factory() as session:
            account = session.execute(select(Account).where(Account.email == email)).scalar_one_or_none()
            if account is None:
                account = session.execute(
                    select(Account)
                    .where(Account.normalized_email == normalize_email(email))
                    .order_by(Account.created_at)
                    .limit(1)
                ).scalar_one_or_none()
            if account is None:
                return None
            return AccountAuthenticationSnapshot(
                id=account.id,
                email=account.email,
                status=account.status.value,
                password_hash=account.password,
                password_salt=account.password_salt,
            )

    @override
    def list_for_login(self, email: str) -> tuple[LoginAccountSnapshot, ...]:
        normalized_email = email.lower()
        candidate_emails = (email,) if email == normalized_email else (email, normalized_email)
        email_priority = case((Account.email == email, 0), else_=1)
        with self._session_factory() as session:
            accounts = session.scalars(
                select(Account)
                .where(Account.email.in_(candidate_emails))
                .order_by(email_priority.asc(), Account.id.asc())
            ).all()
            return tuple(self._to_login_snapshot(account) for account in accounts)

    @override
    def complete_password_login(self, completion: PasswordLoginCompletion) -> bool:
        """Refuse without writing when the account is missing or banned, or its stored password changed
        after the login verified it."""
        with self._session_factory.begin() as session:
            account = _lock_account(session, completion.account_id)
            if (
                account is None
                or account.status == AccountStatus.BANNED
                or account.password != completion.verified_password_hash
            ):
                return False
            if completion.password is not None:
                account.password = completion.password.password_hash
                account.password_salt = completion.password.password_salt
            if completion.activate_pending_account and account.status == AccountStatus.PENDING:
                account.status = AccountStatus.ACTIVE
                account.initialized_at = completion.initialized_at
            session.flush()
            return True

    @override
    def prepare_session(self, account_id: str, preparation: AccountSessionPreparation) -> bool:
        """Record a sign-in; refuse a missing, banned or closed account without writing."""
        with self._session_factory.begin() as session:
            status, _ = _record_login(
                session,
                account_id,
                logged_in_at=preparation.logged_in_at,
                ip_address=preparation.ip_address,
                activate_pending=preparation.activate_pending_account,
            )
            return status == LoginCompletionStatus.COMPLETED

    @override
    def update_profile(self, account_id: str, changes: AccountProfileChanges) -> AccountSnapshot | None:
        with self._session_factory.begin() as session:
            account = session.scalar(select(Account).where(Account.id == account_id).with_for_update())
            if account is None:
                return None

            avatar = changes.avatar
            if avatar and not avatar.startswith(("http://", "https://")):
                try:
                    avatar = str(UUID(avatar))
                except ValueError as error:
                    raise AvatarFileNotFoundError from error
                owned_avatar_id = session.scalar(
                    select(UploadFile.id)
                    .where(*owned_avatar_file_conditions(account_id=account_id, file_id=avatar, allow_legacy=False))
                    .with_for_update(read=True)
                    .limit(1)
                )
                if owned_avatar_id is None:
                    raise AvatarFileNotFoundError

            if changes.name is not None:
                account.name = changes.name
            if changes.avatar is not None:
                account.avatar = avatar
            if changes.interface_language is not None:
                account.interface_language = changes.interface_language
            if changes.interface_theme is not None:
                account.interface_theme = changes.interface_theme
            if changes.timezone is not None:
                account.timezone = changes.timezone

            session.flush()
            return self._to_snapshot(account)

    @override
    def get_owned_avatar_file_id(self, *, account_id: str, upload_file_id: str) -> str | None:
        """Return the canonical ID of the account's raster upload, or None if ineligible."""
        owner_id = _normalized_uuid(account_id)
        file_id = _normalized_uuid(upload_file_id)
        if owner_id is None or file_id is None:
            return None

        with self._session_factory() as session:
            return session.scalar(
                select(UploadFile.id)
                .where(*owned_avatar_file_conditions(account_id=owner_id, file_id=file_id, allow_legacy=True))
                .limit(1)
            )

    @override
    def get_current_avatar_references(self, *, account_ids: Sequence[str]) -> dict[str, str]:
        """Return current external URLs or canonical owned raster IDs keyed by the original inputs.

        Omit invalid, missing, or out-of-scope references. Apply the active file scope in the
        upload query and use at most two queries for the whole batch.
        """
        canonical_by_input = {
            account_id: canonical_id
            for account_id in dict.fromkeys(account_ids)
            if (canonical_id := _normalized_uuid(account_id)) is not None
        }
        if not canonical_by_input:
            return {}

        references: dict[str, str] = {}
        upload_ids: dict[str, str] = {}
        with self._session_factory() as session:
            profiles = session.execute(
                select(Account.id, Account.avatar).where(Account.id.in_(set(canonical_by_input.values())))
            ).all()
            for account_id, avatar in profiles:
                if avatar:
                    if avatar.startswith(("http://", "https://")):
                        references[account_id] = avatar
                    elif (file_id := _normalized_uuid(avatar)) is not None:
                        upload_ids[account_id] = file_id

            if upload_ids:
                scoped_uploads = _file_access.apply_upload_file_filters(
                    select(UploadFile).where(
                        UploadFile.id.in_(set(upload_ids.values())),
                        UploadFile.created_by.in_(set(upload_ids)),
                        *eligible_avatar_file_conditions(allow_legacy=True),
                    )
                )
                owned_uploads = session.execute(
                    scoped_uploads.with_only_columns(UploadFile.id, UploadFile.created_by)
                ).all()
                for file_id, owner_id in owned_uploads:
                    if upload_ids.get(owner_id) == file_id:
                        references[owner_id] = file_id

        return {
            input_id: references[canonical_id]
            for input_id, canonical_id in canonical_by_input.items()
            if canonical_id in references
        }

    @override
    def update_password(self, account_id: str, password: AccountPasswordDigest) -> AccountSnapshot | None:
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                return None

            account.password = password.password_hash
            account.password_salt = password.password_salt
            session.flush()
            return self._to_snapshot(account)

    @override
    def reset_forgotten_password(
        self, account_id: str, password: AccountPasswordDigest, *, expected_email: str
    ) -> AccountSnapshot | None:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None or account.email.lower() != expected_email.lower():
                return None
            account.password = password.password_hash
            account.password_salt = password.password_salt
            session.flush()
            return self._to_snapshot(account)

    @override
    def initialize(
        self,
        account_id: str,
        initialization: AccountInitialization,
        *,
        invitation_code: str | None,
        workspace_id: str | None,
    ) -> AccountInitializationResult:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None:
                return AccountInitializationResult(status=AccountInitializationStatus.ACCOUNT_NOT_FOUND)
            if account.status == AccountStatus.ACTIVE:
                return AccountInitializationResult(status=AccountInitializationStatus.ALREADY_INITIALIZED)
            if is_disabled(AccountState(account.status.value)):
                return AccountInitializationResult(status=AccountInitializationStatus.ACCOUNT_DISABLED)

            if invitation_code is not None:
                invitation = session.scalar(
                    select(InvitationCode)
                    .where(
                        InvitationCode.code == invitation_code,
                        InvitationCode.status == InvitationCodeStatus.UNUSED,
                    )
                    .limit(1)
                )
                if invitation is None or workspace_id is None:
                    return AccountInitializationResult(status=AccountInitializationStatus.INVALID_INVITATION)
                invitation.status = InvitationCodeStatus.USED
                invitation.used_at = initialization.initialized_at
                invitation.used_by_tenant_id = workspace_id
                invitation.used_by_account_id = account_id

            account.interface_language = initialization.interface_language
            account.interface_theme = initialization.interface_theme
            account.timezone = initialization.timezone
            account.status = AccountStatus.ACTIVE
            account.initialized_at = initialization.initialized_at
            session.flush()
            return AccountInitializationResult(
                status=AccountInitializationStatus.INITIALIZED,
                account=self._to_snapshot(account),
            )

    @override
    def email_in_use(self, email: str, *, account_id: str) -> bool:
        with self._session_factory() as session:
            return _email_in_use(session, email, account_id=account_id)

    @override
    def has_active_email(self, email: str) -> bool:
        normalized = email.strip().lower()
        if not normalized:
            return False
        stmt = (
            select(Account.id)
            .where(
                func.lower(Account.email) == normalized,
                Account.status == AccountStatus.ACTIVE,
            )
            .limit(1)
        )
        with self._session_factory() as session:
            return session.scalar(stmt) is not None

    @override
    def reset_email(
        self,
        account_id: str,
        *,
        expected_old_email: str,
        new_email: str,
    ) -> AccountEmailResetResult:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None:
                return AccountEmailResetResult(status=AccountEmailResetStatus.ACCOUNT_NOT_FOUND)
            if account.email.lower() != expected_old_email.lower():
                return AccountEmailResetResult(status=AccountEmailResetStatus.EMAIL_CHANGED)
            if _email_in_use(session, new_email, account_id=account_id):
                return AccountEmailResetResult(status=AccountEmailResetStatus.EMAIL_IN_USE)

            account.email = new_email
            account.normalized_email = normalize_email(new_email)
            session.execute(delete(AccountIntegrate).where(AccountIntegrate.account_id == account_id))
            session.flush()
            return AccountEmailResetResult(
                status=AccountEmailResetStatus.UPDATED,
                account=self._to_snapshot(account),
            )

    @override
    def provision(self, creation: AccountCreation) -> ManagedAccountRecord:
        with self._session_factory.begin() as session:
            return _to_managed_record(self.add(creation, session=session))

    @override
    def apply_changes(self, account_id: str, write: ManagedAccountWrite) -> ManagedAccountChange:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None:
                raise AccountNotFoundError()
            previous_email = account.email
            if write.email is not None:
                kind = classify_email_change(account.email, write.email)
                if kind != EmailChangeKind.UNCHANGED and _email_held_by_other(
                    session, write.email, account_id=account_id
                ):
                    raise AccountNormalizedEmailAlreadyInUseError("An account with an equivalent email already exists.")
                if kind != EmailChangeKind.UNCHANGED:
                    account.email = write.email
                    account.normalized_email = normalize_email(write.email)
                if kind == EmailChangeKind.ADDRESS:
                    session.execute(delete(AccountIntegrate).where(AccountIntegrate.account_id == account_id))
            if write.status is not None:
                transition = plan_status_transition(AccountState(account.status.value), write.status)
                if transition in {StatusTransition.ACTIVATE, StatusTransition.RESTORE}:
                    account.status = AccountStatus.ACTIVE
                if transition == StatusTransition.ACTIVATE and account.initialized_at is None:
                    account.initialized_at = naive_utc_now()
                if transition == StatusTransition.BAN:
                    account.status = AccountStatus.BANNED
            if write.name is not None:
                account.name = write.name
            if write.interface_language is not None:
                account.interface_language = write.interface_language
            if write.timezone is not None:
                account.timezone = write.timezone
            if write.password is not None:
                account.password = write.password.password_hash
                account.password_salt = write.password.password_salt
            session.flush()
            session.refresh(account)
            return ManagedAccountChange(account=_to_managed_record(account), previous_email=previous_email)

    @override
    def complete_login(self, account_id: str, *, logged_in_at: datetime, ip_address: str) -> LoginCompletion:
        with self._session_factory.begin() as session:
            status, account = _record_login(
                session, account_id, logged_in_at=logged_in_at, ip_address=ip_address, activate_pending=True
            )
            if account is None or status != LoginCompletionStatus.COMPLETED:
                return LoginCompletion(status=status, account=None)
            if account.initialized_at is None:
                account.initialized_at = logged_in_at
            session.flush()
            session.refresh(account)
            return LoginCompletion(status=status, account=_to_managed_record(account))

    @override
    def delete(self, account_id: str) -> ManagedAccountDeletion:
        with self._session_factory.begin() as session:
            account = _lock_account(session, account_id)
            if account is None:
                raise AccountNotFoundError()
            # Lock order matches member removal (workspace, then memberships). The account lock already
            # keeps new memberships out, because membership writers lock the account first. The first
            # read only picks the workspaces to lock; memberships removed meanwhile drop out of the reload.
            candidate_workspace_ids = session.scalars(
                select(TenantAccountJoin.tenant_id).where(TenantAccountJoin.account_id == account_id)
            ).all()
            session.execute(
                select(Tenant.id).where(Tenant.id.in_(candidate_workspace_ids)).order_by(Tenant.id).with_for_update()
            )
            memberships = session.execute(
                select(TenantAccountJoin.tenant_id, TenantAccountJoin.role)
                .where(TenantAccountJoin.account_id == account_id)
                .order_by(TenantAccountJoin.tenant_id)
                .with_for_update()
            ).all()
            if any(role == TenantAccountRole.OWNER for _, role in memberships):
                raise AccountIsWorkspaceOwnerError()
            workspace_ids = tuple(workspace_id for workspace_id, _ in memberships)
            record = _to_managed_record(account)
            for workspace_id in workspace_ids:
                owner_id = lock_workspace_owner(session, workspace_id)
                # An ownerless workspace has no one to receive the member's resources; they stay as they are.
                if owner_id is not None:
                    hand_off_removed_member_resources(
                        session,
                        workspace_id=workspace_id,
                        account_id=account_id,
                        owner_id=owner_id,
                        actor_account_id=None,
                    )
            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == account_id))
            session.execute(delete(AccountIntegrate).where(AccountIntegrate.account_id == account_id))
            session.delete(account)
            return ManagedAccountDeletion(account=record, workspace_ids=workspace_ids)

    @override
    def resolve(self, email: str) -> ManagedAccountRecord | None:
        oldest_first = (Account.created_at.asc(), Account.id.asc())
        with self._session_factory() as session:
            account = next(
                (
                    found
                    for match in (
                        Account.email == email,
                        Account.normalized_email == normalize_email(email),
                        func.lower(Account.email) == email.lower(),
                    )
                    if (found := session.scalar(select(Account).where(match).order_by(*oldest_first).limit(1)))
                    is not None
                ),
                None,
            )
            return _to_managed_record(account) if account is not None else None

    @override
    def find_matching_ids(self, email: str) -> Sequence[str]:
        with self._session_factory() as session:
            rows = {
                row
                for match in _same_email_matches(email)
                for row in session.execute(select(Account.created_at, Account.id).where(match)).tuples()
            }
            return tuple(account_id for _, account_id in sorted(rows))

    @staticmethod
    def _to_snapshot(account: Account) -> AccountSnapshot:
        return AccountSnapshot(
            id=account.id,
            name=account.name,
            email=account.email,
            avatar=account.avatar,
            is_password_set=account.is_password_set,
            interface_language=account.interface_language,
            interface_theme=account.interface_theme,
            timezone=account.timezone,
            last_login_at=account.last_login_at,
            last_login_ip=account.last_login_ip,
            status=account.status.value,
            initialized_at=account.initialized_at,
            first_workspace_created_at=account.first_workspace_created_at,
            created_at=account.created_at,
        )

    @staticmethod
    def _to_login_snapshot(account: Account) -> LoginAccountSnapshot:
        return LoginAccountSnapshot(
            id=account.id,
            email=account.email,
            status=account.status.value,
            password_hash=account.password,
            password_salt=account.password_salt,
        )


def _lock_account(session: Session, account_id: str) -> Account | None:
    """Load the account under a row lock so status and email checks hold until the commit."""
    return session.scalar(select(Account).where(Account.id == account_id).with_for_update())


def _same_email_matches(email: str) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """The two ways an account holds ``email``'s identity, indexed match first.

    The first matches the exact address or the same normalized email. The second matches a
    letter-case variant on an account whose normalized_email is not filled yet; it has no index, so
    callers run it only after the first.
    """
    return (
        or_(Account.email == email, Account.normalized_email == normalize_email(email)),
        and_(Account.normalized_email.is_(None), func.lower(Account.email) == email.lower()),
    )


def _email_held_by_other(session: Session, email: str, *, account_id: str | None) -> bool:
    """Whether an account other than ``account_id`` holds the email identity; None checks every account."""
    candidates = select(Account.id)
    if account_id is not None:
        candidates = candidates.where(Account.id != account_id)
    return any(session.scalar(candidates.where(match).limit(1)) is not None for match in _same_email_matches(email))


def _email_in_use(session: Session, email: str, *, account_id: str) -> bool:
    """Self-service rule: the caller's own current address in any letter case is in use, and so is any
    address another account holds.

    The caller's row is compared in Python so a case-insensitive database collation cannot change the
    result.
    """
    current_email = session.scalar(select(Account.email).where(Account.id == account_id))
    if current_email is not None and current_email.lower() == email.lower():
        return True
    return _email_held_by_other(session, email, account_id=account_id)


def _record_login(
    session: Session, account_id: str, *, logged_in_at: datetime, ip_address: str, activate_pending: bool
) -> tuple[LoginCompletionStatus, Account | None]:
    """Record a sign-in under the account's row lock.

    A banned or closed account is refused without writing, so a ban that commits first always wins.
    """
    account = _lock_account(session, account_id)
    if account is None:
        return LoginCompletionStatus.NOT_FOUND, None
    if account.status == AccountStatus.BANNED:
        return LoginCompletionStatus.BANNED, account
    if account.status == AccountStatus.CLOSED:
        return LoginCompletionStatus.CLOSED, account
    account.last_login_at = logged_in_at
    account.last_login_ip = ip_address
    if activate_pending and account.status == AccountStatus.PENDING:
        account.status = AccountStatus.ACTIVE
    session.flush()
    return LoginCompletionStatus.COMPLETED, account


def _to_managed_record(account: Account) -> ManagedAccountRecord:
    return ManagedAccountRecord(
        id=account.id,
        name=account.name,
        email=account.email,
        status=account.status.value,
        interface_language=account.interface_language,
        timezone=account.timezone,
        created_at=account.created_at,
        updated_at=account.updated_at,
        last_active_at=account.last_active_at,
        initialized_at=account.initialized_at,
        last_login_at=account.last_login_at,
        last_login_ip=account.last_login_ip,
    )
