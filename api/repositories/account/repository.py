"""SQLAlchemy implementation of the account persistence port."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, override
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from core.human_input_v2.shared import AccountId
from enums.account import TenantAccountRole
from libs.datetime_utils import ensure_naive_utc, naive_utc_now, utc_now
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
from models.human_input_v2 import HumanInputContactIdentity
from models.model import UploadFile
from models.oauth import OAuthAccessToken
from repositories.account.avatar import eligible_avatar_file_conditions, owned_avatar_file_conditions
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.inner_query_helpers import chunked_in, chunked_not_in, icontains, order_by
from services.account.contracts import AccountCreation
from services.account.inner_command_service import (
    InnerAccountCreateInput,
    InnerAccountEmailConflictError,
    InnerAccountNotFoundError,
    InnerAccountUpdateInput,
)
from services.account.inner_query_service import (
    AccountSortField,
    InnerAccountRecord,
    InnerAccountSearchParams,
)
from services.account.login_service import ConsoleAuthAccountRepository
from services.account_email import normalize_email
from services.account_errors import AccountNormalizedEmailAlreadyInUseError, AvatarFileNotFoundError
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
from services.inner_query_types import PageResult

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
        """Share account insertion with aggregate repositories without owning their commit."""
        if (
            creation.check_normalized_email
            and session.scalar(
                select(Account.id).where(Account.normalized_email == normalize_email(creation.email)).limit(1)
            )
            is not None
        ):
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
            account = session.get(Account, account_id)
            if account is None or account.status != AccountStatus.PENDING:
                return
            account.status = AccountStatus.ACTIVE
            account.initialized_at = initialized_at

    @override
    def activate_uninitialized(self, account_id: str, *, initialized_at: datetime) -> None:
        """Transition an uninitialized account to active under a row lock.

        Preconditions: ``initialized_at`` is a naive UTC timestamp.
        Concurrency: locks the ``Account`` row with ``SELECT ... FOR UPDATE``.
        Postconditions: if ``account_id`` exists with status ``UNINITIALIZED``, its
        status becomes ``ACTIVE`` and ``initialized_at`` is set; missing accounts
        and all other statuses remain unchanged.
        """
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id, with_for_update=True)
            if account is None or account.status != AccountStatus.UNINITIALIZED:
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
        with self._session_factory.begin() as session:
            account = session.get(Account, completion.account_id)
            if account is None:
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
        """Record login metadata and optionally activate pending or uninitialized accounts.

        Concurrency: locks the ``Account`` row with ``SELECT ... FOR UPDATE`` so
        conditional status transitions cannot race with concurrent account updates.
        Postconditions: returns ``False`` if the account does not exist; otherwise
        updates ``last_login_at`` and ``last_login_ip`` and applies only the
        requested status transitions matching the account's current status.
        """
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id, with_for_update=True)
            if account is None:
                return False
            account.last_login_at = preparation.logged_in_at
            account.last_login_ip = preparation.ip_address
            if preparation.activate_pending_account and account.status == AccountStatus.PENDING:
                account.status = AccountStatus.ACTIVE
            if preparation.activate_uninitialized_account and account.status == AccountStatus.UNINITIALIZED:
                account.status = AccountStatus.ACTIVE
                account.initialized_at = preparation.logged_in_at
            session.flush()
            return True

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
    def initialize(
        self,
        account_id: str,
        initialization: AccountInitialization,
        *,
        invitation_code: str | None,
        workspace_id: str | None,
    ) -> AccountInitializationResult:
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                return AccountInitializationResult(status=AccountInitializationStatus.ACCOUNT_NOT_FOUND)
            if account.status == AccountStatus.ACTIVE:
                return AccountInitializationResult(status=AccountInitializationStatus.ALREADY_INITIALIZED)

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

    def set_email(self, account_id: str, email: str) -> None:
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                from services.account_errors import AccountNotFoundError

                raise AccountNotFoundError()
            account.email = email
            account.normalized_email = normalize_email(email)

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
            account = session.get(Account, account_id)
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

    @staticmethod
    def _to_inner_record(row: Account) -> InnerAccountRecord:
        return InnerAccountRecord(
            id=row.id,
            name=row.name,
            email=row.email,
            normalized_email=row.normalized_email,
            avatar=row.avatar,
            interface_language=row.interface_language,
            interface_theme=row.interface_theme,
            timezone=row.timezone,
            status=str(row.status),
            last_login_at=row.last_login_at,
            last_login_ip=row.last_login_ip,
            last_active_at=row.last_active_at,
            initialized_at=row.initialized_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def search_accounts(self, params: InnerAccountSearchParams) -> PageResult[InnerAccountRecord]:
        """Search accounts matching ``params`` with deterministic ordering."""
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Account.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(Account.id, params.id_not_in))
        if params.email is not None:
            conditions.append(Account.email == params.email)
        if params.email_match is not None:
            normalized = normalize_email(params.email_match)
            conditions.append(
                or_(
                    Account.email == params.email_match,
                    Account.normalized_email == normalized,
                    and_(Account.normalized_email.is_(None), func.lower(Account.email) == normalized),
                )
            )
        if params.email_icontains is not None:
            conditions.append(icontains(Account.email, params.email_icontains))
        if params.name_icontains is not None:
            conditions.append(icontains(Account.name, params.name_icontains))
        if params.keyword is not None:
            conditions.append(
                or_(
                    icontains(Account.name, params.keyword),
                    icontains(Account.email, params.keyword),
                )
            )
        if params.status is not None:
            conditions.append(Account.status == params.status)
        if params.workspace_id is not None:
            conditions.append(
                exists(
                    select(TenantAccountJoin.id).where(
                        TenantAccountJoin.tenant_id == params.workspace_id,
                        TenantAccountJoin.account_id == Account.id,
                    )
                )
            )

        sort_columns: dict[AccountSortField, Any] = {
            AccountSortField.CREATED_AT: Account.created_at,
            AccountSortField.ID: Account.id,
            AccountSortField.NAME: Account.name,
            AccountSortField.EMAIL: Account.email,
        }
        order_exprs = order_by(sort_columns[params.sort_by], Account.id, params.sort_order)
        if params.email_match is not None:
            order_exprs = (
                case((Account.email == params.email_match, 0), else_=1).asc(),
                Account.created_at.asc(),
                Account.id.asc(),
            )

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(Account.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(Account).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(self._to_inner_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get_accounts(self, ids: Sequence[str]) -> tuple[InnerAccountRecord, ...]:
        """Fetch accounts matching ``ids`` using chunked ``IN`` queries."""
        with self._session_factory() as session:
            rows = session.scalars(select(Account).where(chunked_in(Account.id, ids))).all()
            return tuple(self._to_inner_record(row) for row in rows)

    def get_account_record(self, account_id: str) -> InnerAccountRecord | None:
        """Fetch one account by primary key as an ``InnerAccountRecord``."""
        with self._session_factory() as session:
            row = session.get(Account, account_id)
            return None if row is None else self._to_inner_record(row)

    def create_account_record(self, data: InnerAccountCreateInput) -> InnerAccountRecord:
        """Atomically insert ``Account`` and its account-backed contact identity in one transaction."""
        normalized_email = normalize_email(data.email)
        status = AccountStatus(data.status)
        try:
            with self._session_factory.begin() as session:
                if _email_conflict_exists(session, data.email):
                    raise InnerAccountEmailConflictError("account email already exists")

                account = Account(
                    name=data.name,
                    email=data.email,
                    normalized_email=normalized_email,
                    password=data.password,
                    password_salt=data.password_salt,
                    interface_language=data.interface_language,
                    interface_theme=data.interface_theme,
                    timezone=data.timezone,
                    status=status,
                    initialized_at=naive_utc_now() if status == AccountStatus.ACTIVE else None,
                )
                session.add(account)
                session.flush()
                SQLAlchemyContactRepository(session).provision_account_backed_contact(AccountId(account.id))
                session.flush()
                session.refresh(account)
                return self._to_inner_record(account)
        except IntegrityError as exc:
            raise InnerAccountEmailConflictError("account email already exists") from exc

    def update_account_record(self, account_id: str, data: InnerAccountUpdateInput) -> InnerAccountRecord:
        """Update non-None fields of ``Account`` inside one transaction."""
        try:
            with self._session_factory.begin() as session:
                account = session.get(Account, account_id)
                if account is None:
                    raise InnerAccountNotFoundError("account not found")

                if data.email is not None:
                    if _email_conflict_exists(session, data.email, exclude_account_id=account_id):
                        raise InnerAccountEmailConflictError("account email already exists")
                    account.email = data.email
                    account.normalized_email = normalize_email(data.email)
                if data.name is not None:
                    account.name = data.name
                if data.status is not None:
                    new_status = AccountStatus(data.status)
                    account.status = new_status
                    if new_status == AccountStatus.ACTIVE and account.initialized_at is None:
                        account.initialized_at = naive_utc_now()
                if data.password is not None:
                    account.password = data.password
                if data.password_salt is not None:
                    account.password_salt = data.password_salt
                if data.interface_language is not None:
                    account.interface_language = data.interface_language
                if data.timezone is not None:
                    account.timezone = data.timezone

                session.flush()
                session.refresh(account)
                return self._to_inner_record(account)
        except IntegrityError as exc:
            raise InnerAccountEmailConflictError("account email already exists") from exc

    def delete_account_record(self, account_id: str) -> tuple[str, ...]:
        """Delete ``Account``, revoke its OAuth tokens, and remove dependent join/contact/integration rows.

        Returns revoked OAuth token hashes so the service layer can evict them from Redis.
        """
        now = utc_now()
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                raise InnerAccountNotFoundError("account not found")

            token_hashes = tuple(
                h
                for h in session.scalars(
                    select(OAuthAccessToken.token_hash).where(
                        OAuthAccessToken.account_id == account_id,
                        OAuthAccessToken.revoked_at.is_(None),
                        OAuthAccessToken.token_hash.is_not(None),
                    )
                ).all()
                if h
            )
            session.execute(
                update(OAuthAccessToken)
                .where(
                    OAuthAccessToken.account_id == account_id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .values(revoked_at=now, token_hash=None)
            )
            tenant_ids = tuple(
                dict.fromkeys(
                    session.scalars(
                        select(TenantAccountJoin.tenant_id).where(TenantAccountJoin.account_id == account_id)
                    ).all()
                )
            )
            session.execute(delete(HumanInputContactIdentity).where(HumanInputContactIdentity.account_id == account_id))
            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == account_id))
            session.execute(delete(AccountIntegrate).where(AccountIntegrate.account_id == account_id))
            session.flush()

            if tenant_ids:
                from services.knowledge_fs.membership_changes import (
                    KnowledgeFSWorkspaceMembershipChange,
                    apply_workspace_membership_change,
                )

                for tenant_id in tenant_ids:
                    replacement_owner_id = session.scalar(
                        select(TenantAccountJoin.account_id).where(
                            TenantAccountJoin.tenant_id == tenant_id,
                            TenantAccountJoin.role == TenantAccountRole.OWNER,
                        )
                    )
                    if replacement_owner_id is not None and replacement_owner_id != account_id:
                        apply_workspace_membership_change(
                            session=session,
                            tenant_id=tenant_id,
                            actor_account_id=replacement_owner_id,
                            account_ids=(account_id,),
                            change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
                            removed_account_id=account_id,
                            replacement_owner_account_id=replacement_owner_id,
                        )

            session.delete(account)
        return token_hashes


def _email_conflict_exists(session: Session, email: str, *, exclude_account_id: str | None = None) -> bool:
    normalized = normalize_email(email)
    email_predicate = or_(
        Account.email == email,
        Account.normalized_email == normalized,
        and_(Account.normalized_email.is_(None), func.lower(Account.email) == normalized),
    )
    stmt = select(Account.id).where(email_predicate)
    if exclude_account_id is not None:
        stmt = stmt.where(Account.id != exclude_account_id)
    return session.scalar(stmt.limit(1)) is not None


def _email_in_use(session: Session, email: str, *, account_id: str) -> bool:
    """Match the caller's own current address in any letter case, or another account with the exact
    address, the same normalized email or, while its normalized_email is not filled yet, a case variant.

    The caller's row is compared in Python so a case-insensitive database collation cannot change the
    result, and the indexed matches run before the unindexed case-insensitive fallback.
    """
    current_email = session.scalar(select(Account.email).where(Account.id == account_id))
    if current_email is not None and current_email.lower() == email.lower():
        return True
    others = select(Account.id).where(Account.id != account_id)
    indexed_match = or_(Account.email == email, Account.normalized_email == normalize_email(email))
    if session.scalar(others.where(indexed_match).limit(1)) is not None:
        return True
    legacy_case_match = and_(Account.normalized_email.is_(None), func.lower(Account.email) == email.lower())
    return session.scalar(others.where(legacy_case_match).limit(1)) is not None
