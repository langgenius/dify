"""Enterprise account administration through Dify's account rules.

Dify Enterprise applies its own admission before calling these endpoints and sends intent only;
Dify derives every stored value. Failures carry a stable machine-readable ``code``; a 404 without a
code means the route does not exist on this Dify version.
"""

from datetime import datetime
from enum import StrEnum
from ipaddress import IPv6Address, ip_address
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import (
    register_response_schema_model,
    register_response_schema_models,
    register_schema_model,
    register_schema_models,
)
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import enterprise_inner_api_only
from domain.accounts.account_status import ManagedStatusTarget
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from services.account.managed_service import (
    MAX_ACCOUNT_EMAIL_LENGTH,
    GeneratedPassword,
    InitialPassword,
    ManagedAccountChanges,
    ManagedAccountProvision,
    ManagedAccountRecord,
    ManagedInitialStatus,
    NoPassword,
    ReplacementPassword,
    SuppliedPassword,
)
from services.account_errors import (
    AccountBannedError,
    AccountClosedError,
    AccountEmailAlreadyInUseError,
    AccountIsWorkspaceOwnerError,
    AccountNotFoundError,
    AccountStatusTransitionError,
    InvalidAccountPasswordError,
    InvalidManagedAccountFieldError,
)


class AccountPasswordResetPayload(BaseModel):
    new_password: str = Field(repr=False)


register_schema_model(inner_api_ns, AccountPasswordResetPayload)
register_response_schema_model(inner_api_ns, SimpleMessageResponse)


@inner_api_ns.route("/enterprise/accounts/<uuid:account_id>:resetPassword")
class EnterpriseAccountPasswordReset(Resource):
    @inner_api_ns.doc("enterprise_reset_account_password")
    @inner_api_ns.expect(inner_api_ns.models[AccountPasswordResetPayload.__name__])
    @inner_api_ns.response(200, "Password reset", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(400, "Invalid password", inner_api_ns.models[SimpleMessageResponse.__name__])
    @inner_api_ns.response(404, "Account not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(AccountPasswordResetPayload)
    def post(self, args: AccountPasswordResetPayload, account_id: UUID):
        """Reset an existing account's password after inner API authentication and setup.

        Dify validates and hashes the password, then clears login failures using
        the stored email. Missing accounts and invalid passwords leave credentials
        unchanged. Redis cleanup retains the service's best-effort policy.
        """
        lifecycle = application_services().accounts.lifecycle
        try:
            account = lifecycle.get_account_by_id(str(account_id))
            if account is None:
                raise AccountNotFoundError()
            lifecycle.reset_password(account.id, args.new_password, email=account.email.lower())
        except AccountNotFoundError:
            return SimpleMessageResponse(message="account not found").model_dump(mode="json"), 404
        except InvalidAccountPasswordError as error:
            return SimpleMessageResponse(message=str(error)).model_dump(mode="json"), 400

        return SimpleMessageResponse(message="success").model_dump(mode="json"), 200


MANAGED_ACCOUNTS_CONTRACT_VERSION = 1
MAX_LOGIN_IP_LENGTH = 255


class ManagedAccountErrorCode(StrEnum):
    INVALID_EMAIL = "INVALID_EMAIL"
    INVALID_NAME = "INVALID_NAME"
    INVALID_PASSWORD = "INVALID_PASSWORD"
    INVALID_INTERFACE_LANGUAGE = "INVALID_INTERFACE_LANGUAGE"
    INVALID_TIMEZONE = "INVALID_TIMEZONE"
    INVALID_STATUS_TRANSITION = "INVALID_STATUS_TRANSITION"
    EMAIL_ALREADY_IN_USE = "EMAIL_ALREADY_IN_USE"
    ACCOUNT_NOT_FOUND = "ACCOUNT_NOT_FOUND"
    ACCOUNT_BANNED = "ACCOUNT_BANNED"
    ACCOUNT_CLOSED = "ACCOUNT_CLOSED"
    ACCOUNT_IS_WORKSPACE_OWNER = "ACCOUNT_IS_WORKSPACE_OWNER"

    @classmethod
    def invalid(cls, field: str) -> "ManagedAccountErrorCode":
        """The code for an invalid request field; an unknown field raises ``ValueError``."""
        return cls(f"INVALID_{field.upper()}")


class PasswordMode(StrEnum):
    SUPPLIED = "supplied"
    GENERATE_RETURNED = "generate_returned"
    GENERATE_HIDDEN = "generate_hidden"
    NONE = "none"


class _ManagedAccountPayload(BaseModel):
    """Unknown fields are refused so a misspelled field cannot be silently ignored."""

    model_config = ConfigDict(extra="forbid")


class PasswordIntentPayload(_ManagedAccountPayload):
    """``value`` is required for ``supplied`` and forbidden otherwise."""

    mode: PasswordMode
    value: str | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def _value_matches_mode(self) -> "PasswordIntentPayload":
        if (self.mode == PasswordMode.SUPPLIED) != (self.value is not None):
            raise ValueError("A password value is required for supplied mode and forbidden otherwise.")
        return self

    def initial(self) -> InitialPassword:
        return NoPassword() if self.mode == PasswordMode.NONE else self.replacement()

    def replacement(self) -> ReplacementPassword:
        """Precondition: ``mode`` is not ``none``; payload validators guarantee it."""
        match self.mode:
            case PasswordMode.SUPPLIED:
                return SuppliedPassword(value=self.value or "")
            case PasswordMode.GENERATE_RETURNED:
                return GeneratedPassword(reveal=True)
            case PasswordMode.GENERATE_HIDDEN:
                return GeneratedPassword(reveal=False)
            case PasswordMode.NONE:
                raise ValueError("No replacement password was requested.")


class ManagedAccountCreatePayload(_ManagedAccountPayload):
    email: str
    name: str
    password: PasswordIntentPayload
    status: ManagedInitialStatus
    interface_language: str | None = None
    timezone: str | None = None


class ManagedAccountUpdatePayload(_ManagedAccountPayload):
    """Only the non-null fields change, and at least one is required. A replacement password is
    supplied or generated; ``generate_returned`` sends the generated password back once."""

    name: str | None = None
    email: str | None = None
    status: ManagedStatusTarget | None = None
    interface_language: str | None = None
    timezone: str | None = None
    password: PasswordIntentPayload | None = None

    @model_validator(mode="after")
    def _requested_changes(self) -> "ManagedAccountUpdatePayload":
        changes = (self.name, self.email, self.status, self.interface_language, self.timezone, self.password)
        if all(change is None for change in changes):
            raise ValueError("Provide at least one change.")
        if self.password is not None and self.password.mode == PasswordMode.NONE:
            raise ValueError("An existing password can be replaced but not removed.")
        return self


class ManagedAccountEmailPayload(_ManagedAccountPayload):
    email: str = Field(min_length=1, max_length=MAX_ACCOUNT_EMAIL_LENGTH)


class ManagedAccountLoginPayload(_ManagedAccountPayload):
    """An IPv4 or unscoped IPv6 address, stored in its canonical form."""

    ip_address: str = Field(min_length=1, max_length=MAX_LOGIN_IP_LENGTH)

    @field_validator("ip_address")
    @classmethod
    def _canonical_address(cls, value: str) -> str:
        address = ip_address(value)
        if isinstance(address, IPv6Address) and address.scope_id is not None:
            raise ValueError("A scoped IPv6 address is not accepted.")
        return str(address)


register_schema_models(
    inner_api_ns,
    PasswordIntentPayload,
    ManagedAccountCreatePayload,
    ManagedAccountUpdatePayload,
    ManagedAccountEmailPayload,
    ManagedAccountLoginPayload,
)


class ManagedAccountResponse(ResponseModel):
    """Timestamps are RFC 3339 in UTC. Nullable fields stay null until the account reaches that state."""

    id: str
    name: str
    email: str
    status: str
    interface_language: str | None
    timezone: str | None
    created_at: str
    updated_at: str
    last_active_at: str
    initialized_at: str | None
    last_login_at: str | None
    last_login_ip: str | None


class ManagedAccountEnvelopeResponse(ResponseModel):
    account: ManagedAccountResponse


class ManagedAccountCredentialResponse(ResponseModel):
    """``generated_password`` is null unless the caller asked to see the generated password.

    Calls that generate a password must not be retried automatically: a retry generates another one.
    """

    account: ManagedAccountResponse
    generated_password: str | None = None


class ManagedAccountMatchesResponse(ResponseModel):
    account_ids: list[str]


class ManagedAccountDeletionResponse(ResponseModel):
    account: ManagedAccountResponse
    workspace_ids: list[str]


class ManagedAccountCapabilitiesResponse(ResponseModel):
    managed_accounts_version: int


class ManagedAccountErrorResponse(ResponseModel):
    code: ManagedAccountErrorCode
    message: str
    field: str | None = None


register_response_schema_models(
    inner_api_ns,
    ManagedAccountResponse,
    ManagedAccountEnvelopeResponse,
    ManagedAccountCredentialResponse,
    ManagedAccountMatchesResponse,
    ManagedAccountDeletionResponse,
    ManagedAccountCapabilitiesResponse,
    ManagedAccountErrorResponse,
)

type _JsonResponse = tuple[dict[str, object], int]


def _iso_utc(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value is not None else None


def _account(record: ManagedAccountRecord) -> ManagedAccountResponse:
    return ManagedAccountResponse(
        id=record.id,
        name=record.name,
        email=record.email,
        status=record.status,
        interface_language=record.interface_language,
        timezone=record.timezone,
        created_at=record.created_at.isoformat() + "Z",
        updated_at=record.updated_at.isoformat() + "Z",
        last_active_at=record.last_active_at.isoformat() + "Z",
        initialized_at=_iso_utc(record.initialized_at),
        last_login_at=_iso_utc(record.last_login_at),
        last_login_ip=record.last_login_ip,
    )


def _error(status: int, code: ManagedAccountErrorCode, message: str, field: str | None = None) -> _JsonResponse:
    return ManagedAccountErrorResponse(code=code, message=message, field=field).model_dump(mode="json"), status


def _translate(error: Exception) -> _JsonResponse:
    """Map an account application error to its stable code; unknown errors propagate as server errors."""
    match error:
        case InvalidManagedAccountFieldError(field=field):
            return _error(400, ManagedAccountErrorCode.invalid(field), error.description, field)
        case InvalidAccountPasswordError():
            return _error(400, ManagedAccountErrorCode.INVALID_PASSWORD, str(error), "password")
        case AccountEmailAlreadyInUseError():
            return _error(409, ManagedAccountErrorCode.EMAIL_ALREADY_IN_USE, "The email is already in use.", "email")
        case AccountStatusTransitionError():
            return _error(409, ManagedAccountErrorCode.INVALID_STATUS_TRANSITION, str(error), "status")
        case AccountIsWorkspaceOwnerError():
            return _error(409, ManagedAccountErrorCode.ACCOUNT_IS_WORKSPACE_OWNER, "The account owns a workspace.")
        case AccountBannedError():
            return _error(403, ManagedAccountErrorCode.ACCOUNT_BANNED, "The account is banned.")
        case AccountClosedError():
            return _error(403, ManagedAccountErrorCode.ACCOUNT_CLOSED, "The account is closed.")
        case AccountNotFoundError():
            return _error(404, ManagedAccountErrorCode.ACCOUNT_NOT_FOUND, "The account does not exist.")
        case _:
            raise error


_MANAGED_ERRORS = (
    InvalidManagedAccountFieldError,
    InvalidAccountPasswordError,
    AccountEmailAlreadyInUseError,
    AccountStatusTransitionError,
    AccountIsWorkspaceOwnerError,
    AccountBannedError,
    AccountClosedError,
    AccountNotFoundError,
)


@inner_api_ns.route("/enterprise/accounts:capabilities")
class EnterpriseManagedAccountCapabilities(Resource):
    @inner_api_ns.doc("enterprise_managed_account_capabilities")
    @inner_api_ns.response(200, "Contract version", inner_api_ns.models[ManagedAccountCapabilitiesResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    def get(self):
        """Report the managed-account contract version so callers can refuse an older Dify."""
        return ManagedAccountCapabilitiesResponse(
            managed_accounts_version=MANAGED_ACCOUNTS_CONTRACT_VERSION
        ).model_dump(mode="json")


@inner_api_ns.route("/enterprise/accounts")
class EnterpriseManagedAccounts(Resource):
    @inner_api_ns.doc("enterprise_provision_account")
    @inner_api_ns.expect(inner_api_ns.models[ManagedAccountCreatePayload.__name__])
    @inner_api_ns.response(201, "Account created", inner_api_ns.models[ManagedAccountCredentialResponse.__name__])
    @inner_api_ns.response(400, "Invalid field", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @inner_api_ns.response(409, "Email in use", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(ManagedAccountCreatePayload)
    def post(self, args: ManagedAccountCreatePayload):
        """Create an initialized account after the caller applied its own admission."""
        try:
            result = application_services().accounts.managed.provision(
                ManagedAccountProvision(
                    email=args.email,
                    name=args.name,
                    password=args.password.initial(),
                    status=args.status,
                    interface_language=args.interface_language,
                    timezone=args.timezone,
                )
            )
        except _MANAGED_ERRORS as error:
            return _translate(error)
        return ManagedAccountCredentialResponse(
            account=_account(result.account), generated_password=result.generated_password
        ).model_dump(mode="json"), 201


@inner_api_ns.route("/enterprise/accounts:resolve")
class EnterpriseManagedAccountResolve(Resource):
    @inner_api_ns.doc("enterprise_resolve_account")
    @inner_api_ns.expect(inner_api_ns.models[ManagedAccountEmailPayload.__name__])
    @inner_api_ns.response(200, "Account", inner_api_ns.models[ManagedAccountEnvelopeResponse.__name__])
    @inner_api_ns.response(404, "No account", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(ManagedAccountEmailPayload)
    def post(self, args: ManagedAccountEmailPayload):
        """Resolve a single sign-on address to one account."""
        try:
            account = application_services().accounts.managed.resolve(args.email)
        except _MANAGED_ERRORS as error:
            return _translate(error)
        return ManagedAccountEnvelopeResponse(account=_account(account)).model_dump(mode="json")


@inner_api_ns.route("/enterprise/accounts:findMatching")
class EnterpriseManagedAccountMatches(Resource):
    @inner_api_ns.doc("enterprise_find_matching_accounts")
    @inner_api_ns.expect(inner_api_ns.models[ManagedAccountEmailPayload.__name__])
    @inner_api_ns.response(200, "Matching ids", inner_api_ns.models[ManagedAccountMatchesResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(ManagedAccountEmailPayload)
    def post(self, args: ManagedAccountEmailPayload):
        """List every account holding the email identity, oldest first."""
        ids = application_services().accounts.managed.find_matching_ids(args.email)
        return ManagedAccountMatchesResponse(account_ids=list(ids)).model_dump(mode="json")


@inner_api_ns.route("/enterprise/accounts/<uuid:account_id>")
class EnterpriseManagedAccount(Resource):
    @inner_api_ns.doc("enterprise_update_account")
    @inner_api_ns.expect(inner_api_ns.models[ManagedAccountUpdatePayload.__name__])
    @inner_api_ns.response(200, "Account updated", inner_api_ns.models[ManagedAccountCredentialResponse.__name__])
    @inner_api_ns.response(400, "Invalid field", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @inner_api_ns.response(404, "No account", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @inner_api_ns.response(409, "Conflict", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(ManagedAccountUpdatePayload)
    def patch(self, args: ManagedAccountUpdatePayload, account_id: UUID):
        """Apply every supplied field atomically; a replaced password also clears the sign-in lockout."""
        try:
            result = application_services().accounts.managed.apply_changes(
                str(account_id),
                ManagedAccountChanges(
                    name=args.name,
                    email=args.email,
                    status=args.status,
                    interface_language=args.interface_language,
                    timezone=args.timezone,
                    password=args.password.replacement() if args.password is not None else None,
                ),
            )
        except _MANAGED_ERRORS as error:
            return _translate(error)
        return ManagedAccountCredentialResponse(
            account=_account(result.account), generated_password=result.generated_password
        ).model_dump(mode="json")

    @inner_api_ns.doc("enterprise_delete_account")
    @inner_api_ns.response(200, "Account deleted", inner_api_ns.models[ManagedAccountDeletionResponse.__name__])
    @inner_api_ns.response(404, "No account", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @inner_api_ns.response(409, "Owns a workspace", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    def delete(self, account_id: UUID):
        """Delete an account that owns no workspace, with its memberships and sign-in bindings."""
        try:
            deletion = application_services().accounts.managed.delete(str(account_id))
        except _MANAGED_ERRORS as error:
            return _translate(error)
        return ManagedAccountDeletionResponse(
            account=_account(deletion.account), workspace_ids=list(deletion.workspace_ids)
        ).model_dump(mode="json")


@inner_api_ns.route("/enterprise/accounts/<uuid:account_id>:completeSSOLogin")
class EnterpriseManagedAccountLogin(Resource):
    @inner_api_ns.doc("enterprise_complete_sso_login")
    @inner_api_ns.expect(inner_api_ns.models[ManagedAccountLoginPayload.__name__])
    @inner_api_ns.response(200, "Login recorded", inner_api_ns.models[ManagedAccountEnvelopeResponse.__name__])
    @inner_api_ns.response(403, "Banned or closed", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @inner_api_ns.response(404, "No account", inner_api_ns.models[ManagedAccountErrorResponse.__name__])
    @enterprise_inner_api_only
    @setup_required
    @model_validate(ManagedAccountLoginPayload)
    def post(self, args: ManagedAccountLoginPayload, account_id: UUID):
        """Record a trusted single sign-on and activate a pending account; call before issuing a session."""
        try:
            account = application_services().accounts.managed.complete_sso_login(
                str(account_id), ip_address=args.ip_address
            )
        except _MANAGED_ERRORS as error:
            return _translate(error)
        return ManagedAccountEnvelopeResponse(account=_account(account)).model_dump(mode="json")
