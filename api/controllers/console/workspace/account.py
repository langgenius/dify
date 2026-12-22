from __future__ import annotations

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from flask import Response, after_this_request, request
from flask_restx import Resource
from pydantic import BaseModel, Field, RootModel, field_validator, model_validator
from werkzeug.exceptions import NotFound, Unauthorized

from constants.languages import supported_language
from controllers.common.account import AccountProfilePatchPayload
from controllers.common.authorization_server import relayed_access_errors
from controllers.common.errors import InvalidArgumentError
from controllers.common.fields import (
    AvatarUrlResponse,
    BinaryFileResponse,
    SimpleResultDataResponse,
    SimpleResultResponse,
    VerificationTokenResponse,
)
from controllers.common.file_response import harden_active_content_response
from controllers.common.schema import (
    query_params_from_model,
    register_enum_models,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.auth.error import (
    EmailAlreadyInUseError,
    EmailChangeLimitError,
    EmailChangeRateLimitExceededError,
    EmailCodeAccountDeletionRateLimitExceededError,
    EmailCodeError,
    InvalidEmailError,
    InvalidTokenError,
)
from controllers.console.billing.error import (
    BillingOperationFailedError,
    BillingRequestInProgressError,
    BillingUnavailableError,
    to_billing_request_error,
)
from controllers.console.error import (
    AccountInFreezeError,
    AccountNotFound,
    EducationActivateFailedError,
    EducationActivateLimitError,
    EducationVerifyFailedError,
    EducationVerifyLimitError,
    EmailDomainSuspendedError,
    EmailSendIpLimitError,
    InvalidAccountPasswordRequestError,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace.error import (
    AccountAlreadyInitedError,
    CurrentPasswordIncorrectError,
    InvalidAccountDeletionCodeError,
    InvalidInvitationCodeError,
    MissingInvitationCodeRequestError,
    RepeatPasswordNotMatchError,
)
from controllers.console.wraps import (
    email_password_login_enabled,
    model_validate,
    setup_required,
)
from enums.account import TenantAccountJoinStatus
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.member_fields import AccountProfileResponse, AccountResponse
from libs.exception import BaseHTTPException, RelayedHTTPError, WorkspaceMemberDisabledError
from libs.external_api import error_responses
from libs.flask_restx_compat import BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY
from libs.helper import EmailStr, dump_response, extract_remote_ip, timezone, to_timestamp
from machinery.context import AccountRequestContext, RequestContext
from services import account_errors
from services.account_education_service import EDUCATION_EDITIONS
from services.authorization_server.contracts import MAX_SIGN_INS_PER_SERVER
from services.entities.account_entities import AccountSnapshot
from services.errors.billing import BillingUpstreamError
from services.upload_file_delivery_service import UploadFileDeliveryNotFoundError


class AccountInitPayload(BaseModel):
    interface_language: str
    timezone: str
    invitation_code: str | None = None

    @field_validator("interface_language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        return supported_language(value)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return timezone(value)


class AccountAvatarQuery(BaseModel):
    avatar: str = Field(..., description="Avatar file ID")


class AccountPasswordPayload(BaseModel):
    password: str | None = None
    new_password: str
    repeat_new_password: str

    @model_validator(mode="after")
    def check_passwords_match(self) -> AccountPasswordPayload:
        if self.new_password != self.repeat_new_password:
            raise RepeatPasswordNotMatchError()
        return self


class AccountDeletePayload(BaseModel):
    token: str
    code: str


class AccountDeletionFeedbackPayload(BaseModel):
    email: EmailStr
    feedback: str


class EducationActivatePayload(BaseModel):
    token: str
    institution: str
    role: str


class EducationAutocompleteQuery(BaseModel):
    keywords: str
    page: int = 0
    limit: int = 20


class ChangeEmailSendPayload(BaseModel):
    email: EmailStr
    language: str | None = None
    phase: str | None = None
    token: str | None = None


class ChangeEmailValidityPayload(BaseModel):
    email: EmailStr
    code: str
    token: str


class ChangeEmailResetPayload(BaseModel):
    new_email: EmailStr
    token: str


class CheckEmailUniquePayload(BaseModel):
    email: EmailStr


register_schema_models(
    console_ns,
    AccountInitPayload,
    AccountAvatarQuery,
    AccountProfilePatchPayload,
    AccountPasswordPayload,
    AccountDeletePayload,
    AccountDeletionFeedbackPayload,
    EducationActivatePayload,
    EducationAutocompleteQuery,
    ChangeEmailSendPayload,
    ChangeEmailValidityPayload,
    ChangeEmailResetPayload,
    CheckEmailUniquePayload,
)


class AccountMcpServerResponse(ResponseModel):
    mcp_enabled: bool = Field(description="Whether the openapi MCP server is on in this deployment")
    mcp_url: str = Field(description="Where an agent connects to the openapi MCP server")


class AccountMcpConnectionResponse(ResponseModel):
    id: str
    name: str = Field(description="The agent's name when it signed in")
    workspace_id: str | None = Field(description="Absent: every workspace of the account")
    scopes: list[str]
    created_at: datetime
    expires_at: datetime | None = Field(description="Ends unless the agent refreshes before then")
    last_used_at: datetime | None = None


class AccountMcpConnectionsResponse(ResponseModel):
    data: list[AccountMcpConnectionResponse]
    limit: int = Field(description="How many agents the account may have signed in at once")


class AccountIntegrateResponse(ResponseModel):
    provider: str
    created_at: int | None = None
    is_bound: bool
    link: str | None = None

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_created_at(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class AccountIntegrateListResponse(ResponseModel):
    data: list[AccountIntegrateResponse]


class EducationVerifyEligibleResponse(ResponseModel):
    status: Literal["eligible"]
    token: str


class EducationVerifyNotEligibleResponse(ResponseModel):
    status: Literal["not_eligible"]


class EducationVerifyResponse(
    RootModel[
        Annotated[
            EducationVerifyEligibleResponse | EducationVerifyNotEligibleResponse,
            Field(discriminator="status"),
        ]
    ]
):
    """Education verification result: a token for an eligible account, none for an ineligible one."""


class EducationActivateResponse(ResponseModel):
    message: str


class EducationStatusResponse(ResponseModel):
    result: bool
    is_student: bool
    expire_at: int | None
    allow_refresh: bool
    can_redeem_discount: bool = Field(
        description="Whether the account can redeem its education discount in the current verification period."
    )

    @field_validator("expire_at", mode="before")
    @classmethod
    def _normalize_expire_at(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class EducationAutocompleteResponse(ResponseModel):
    data: list[str]
    curr_page: int
    has_next: bool


register_enum_models(console_ns, TenantAccountJoinStatus)
register_response_schema_models(
    console_ns,
    AccountResponse,
    AccountMcpServerResponse,
    AccountMcpConnectionsResponse,
    AccountProfileResponse,
    AccountIntegrateResponse,
    AccountIntegrateListResponse,
    AvatarUrlResponse,
    BinaryFileResponse,
    EducationActivateResponse,
    EducationVerifyResponse,
    EducationStatusResponse,
    EducationAutocompleteResponse,
    SimpleResultDataResponse,
    SimpleResultResponse,
    VerificationTokenResponse,
)


@console_ns.route("/account/init")
class AccountInitApi(Resource):
    @error_responses(
        AccountAlreadyInitedError, AccountNotFound, InvalidInvitationCodeError, MissingInvitationCodeRequestError
    )
    @console_ns.expect(console_ns.models[AccountInitPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(require_initialized=False)
    @model_validate(AccountInitPayload)
    def post(self, args: AccountInitPayload, request_context: RequestContext):
        try:
            application_services().accounts.initialization.initialize(
                request_context,
                interface_language=args.interface_language,
                timezone=args.timezone,
                invitation_code=args.invitation_code,
            )
        except account_errors.AccountAlreadyInitializedError as error:
            raise AccountAlreadyInitedError() from error
        except account_errors.MissingInvitationCodeError as error:
            raise MissingInvitationCodeRequestError() from error
        except account_errors.InvalidInvitationCodeError as error:
            raise InvalidInvitationCodeError() from error
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error

        return SimpleResultResponse(result="success").model_dump(mode="json")


@console_ns.route("/account/profile")
class AccountProfileApi(Resource):
    @console_ns.doc(
        description=(
            "Get the Console Account profile, including current workspace member availability. "
            "A session without an active workspace returns 401."
        )
    )
    @error_responses(AccountNotFound)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountProfileResponse.__name__])
    @console_account_admission(require_valid_enterprise_license=True, allow_disabled_workspace_member=True)
    def get(self, request_context: RequestContext):
        """Return the profile and current workspace seat status without provisioning or Billing lookups."""
        try:
            account = application_services().accounts.profile.get(request_context)
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error
        return dump_response(AccountProfileResponse, account)

    @error_responses(AccountNotFound)
    @console_ns.expect(console_ns.models[AccountProfilePatchPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountResponse.__name__])
    @console_account_admission(require_active_workspace=False, require_active_account=True)
    @model_validate(AccountProfilePatchPayload)
    def patch(self, args: AccountProfilePatchPayload, request_context: RequestContext):
        """Update personal preferences without a workspace; require an active seat for all other fields."""
        profile = application_services().accounts.profile
        fields = args.model_fields_set
        if not fields or not fields.issubset({"interface_language", "interface_theme", "timezone"}):
            seat = profile.console_seat_status(request_context)
            if seat is None:
                raise Unauthorized()
            if seat != TenantAccountJoinStatus.ACTIVE:
                raise WorkspaceMemberDisabledError()
        try:
            account = profile.update(request_context, args.to_changes())
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error
        except account_errors.AvatarFileNotFoundError as error:
            raise InvalidArgumentError("Avatar file is invalid.") from error
        return dump_response(AccountResponse, account)


@console_ns.route("/account/mcp-server")
class AccountMcpServerApi(Resource):
    @console_ns.doc("get_account_mcp_server")
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountMcpServerResponse.__name__])
    @console_account_admission(require_active_workspace=False)
    def get(self, _request_context: RequestContext):
        """Where an agent connects to the openapi MCP server, and whether it is on in this deployment."""
        services = application_services().authorization_server
        return dump_response(
            AccountMcpServerResponse,
            {
                "mcp_enabled": services.openapi.policy.enabled(),
                "mcp_url": services.urls.for_request(request.host_url).resource_url(services.openapi.spec.path),
            },
        )


@console_ns.route("/account/mcp-server/connections")
class AccountMcpConnectionsApi(Resource):
    @console_ns.doc("get_account_mcp_server_connections")
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountMcpConnectionsResponse.__name__])
    @console_account_admission(require_active_workspace=False)
    def get(self, request_context: RequestContext):
        """The agents signed in to the openapi MCP server as this account, newest first."""
        services = application_services().authorization_server
        found = services.connections.list_connections(
            account_id=request_context.account_id, resource_path=services.openapi.spec.path
        )
        return dump_response(
            AccountMcpConnectionsResponse,
            {
                "data": [
                    {
                        "id": connection.grant_id,
                        "name": connection.name,
                        "workspace_id": connection.tenant_id,
                        "scopes": list(connection.scopes),
                        "created_at": connection.created_at,
                        "expires_at": connection.expires_at,
                        "last_used_at": connection.last_used_at,
                    }
                    for connection in found
                ],
                "limit": MAX_SIGN_INS_PER_SERVER,
            },
        )


@console_ns.route("/account/mcp-server/connections/<string:grant_id>")
class AccountMcpConnectionApi(Resource):
    @console_ns.doc("delete_account_mcp_server_connection")
    @error_responses(RelayedHTTPError)
    @console_ns.response(HTTPStatus.NO_CONTENT, "Disconnected")
    @console_account_admission(require_active_workspace=False)
    def delete(self, request_context: RequestContext, grant_id: str):
        """Disconnect one of this account's agents; its tokens stop working at once."""
        with relayed_access_errors():
            services = application_services().authorization_server
            services.connections.revoke_connection(
                account_id=request_context.account_id, grant_id=grant_id, resource_path=services.openapi.spec.path
            )
        return "", HTTPStatus.NO_CONTENT


@console_ns.route("/account/avatar")
class AccountAvatarApi(Resource):
    @console_ns.doc("get_account_avatar")
    @console_ns.doc(description="Get account avatar url")
    @console_ns.doc(params=query_params_from_model(AccountAvatarQuery))
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AvatarUrlResponse.__name__])
    @console_account_admission()
    @model_validate(AccountAvatarQuery)
    def get(self, args: AccountAvatarQuery, request_context: RequestContext):
        try:
            avatar_url = application_services().accounts.avatar.resolve(request_context, args.avatar)
        except account_errors.AvatarFileNotFoundError as error:
            raise NotFound("Avatar file not found") from error
        return AvatarUrlResponse(avatar_url=avatar_url).model_dump(mode="json")


_ACCOUNT_AVATAR_MEDIA_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"]


@console_ns.route("/accounts/<uuid:account_id>/avatars/<uuid:file_id>")
class CurrentAccountAvatarFileApi(Resource):
    @console_ns.doc(
        "get_current_account_avatar_file",
        produces=_ACCOUNT_AVATAR_MEDIA_TYPES,
        vendor={BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY: _ACCOUNT_AVATAR_MEDIA_TYPES},
    )
    @console_ns.response(HTTPStatus.OK, "Avatar image", console_ns.models[BinaryFileResponse.__name__])
    @console_ns.response(HTTPStatus.NOT_MODIFIED, "Avatar image has not changed")
    @console_ns.response(HTTPStatus.NOT_FOUND, "Avatar file not found")
    @console_account_admission(require_active_workspace=False, require_initialized=False)
    def get(self, _request_context: RequestContext, account_id: UUID, file_id: UUID) -> Response:
        """Serve an account's assigned raster avatar to an authenticated Console account."""
        return self._avatar_response(account_id, file_id)

    @console_ns.doc(False)
    @console_account_admission(require_active_workspace=False, require_initialized=False)
    def head(self, _request_context: RequestContext, account_id: UUID, file_id: UUID) -> Response:
        """Use the same account-only admission and metadata as GET."""
        return self._avatar_response(account_id, file_id)

    @staticmethod
    def _avatar_response(account_id: UUID, file_id: UUID) -> Response:
        """Build the conditional avatar response after account admission."""
        file_id_str = str(file_id)
        try:
            delivery = application_services().upload_file_delivery.get_current_account_avatar(
                account_id=str(account_id), file_id=file_id_str
            )
        except UploadFileDeliveryNotFoundError as error:
            raise CurrentAccountAvatarFileApi._not_found() from error

        file = delivery.file
        response = Response(delivery.content, mimetype=file.mime_type, direct_passthrough=True)
        if harden_active_content_response(
            response, mime_type=file.mime_type, filename=file.name, extension=file.extension
        ):
            raise CurrentAccountAvatarFileApi._not_found()
        response.content_length = file.size
        response.headers["Cache-Control"] = "private, max-age=300, must-revalidate"
        response.set_etag(file_id_str)
        response.make_conditional(request)
        return response

    @staticmethod
    def _not_found() -> NotFound:
        """Retain the Console error response while preventing a cached miss at this stable URL."""

        @after_this_request
        def no_store(response: Response) -> Response:
            response.cache_control.private = True
            response.cache_control.no_store = True
            return response

        return NotFound("Avatar file not found")


@console_ns.route("/account/password")
class AccountPasswordApi(Resource):
    @error_responses(AccountNotFound, CurrentPasswordIncorrectError, InvalidAccountPasswordRequestError)
    @console_ns.expect(console_ns.models[AccountPasswordPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountResponse.__name__])
    @console_account_admission()
    @email_password_login_enabled
    @model_validate(AccountPasswordPayload)
    def post(self, args: AccountPasswordPayload, request_context: RequestContext):
        """Change admitted Account credentials only while password login is enabled.

        Existing passwords require verification. Disabled policy rejects before
        payload validation or credential writes; failures leave credentials unchanged.
        """
        try:
            assert args.password is not None
            account = application_services().accounts.password.change(
                request_context,
                current_password=args.password,
                new_password=args.new_password,
            )
        except account_errors.CurrentAccountPasswordIncorrectError as error:
            raise CurrentPasswordIncorrectError() from error
        except account_errors.InvalidAccountPasswordError as error:
            raise InvalidAccountPasswordRequestError(description=str(error)) from error
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error

        return dump_response(AccountResponse, account)


@console_ns.route("/account/integrates")
class AccountIntegrateApi(Resource):
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountIntegrateListResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        base_url = request.url_root.rstrip("/")
        oauth_base_path = "/console/api/oauth/login"
        integrations = application_services().accounts.integrations.list(request_context)
        integrate_data = [
            AccountIntegrateResponse(
                provider=integration.provider,
                created_at=to_timestamp(integration.created_at),
                is_bound=integration.is_bound,
                link=(None if integration.is_bound else f"{base_url}{oauth_base_path}/{integration.provider}"),
            )
            for integration in integrations
        ]

        return AccountIntegrateListResponse(data=integrate_data).model_dump(mode="json")


@console_ns.route("/account/delete/verify")
class AccountDeleteVerifyApi(Resource):
    @error_responses(AccountNotFound, EmailCodeAccountDeletionRateLimitExceededError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultDataResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        try:
            token = application_services().accounts.deletion.issue_verification(request_context)
        except account_errors.AccountDeletionRateLimitError as error:
            raise EmailCodeAccountDeletionRateLimitExceededError(error.retry_after_minutes) from None
        except account_errors.AccountNotFoundError:
            raise AccountNotFound() from None

        return SimpleResultDataResponse(result="success", data=token).model_dump(mode="json")


@console_ns.route("/account/delete")
class AccountDeleteApi(Resource):
    @error_responses(InvalidAccountDeletionCodeError)
    @console_ns.expect(console_ns.models[AccountDeletePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission()
    @model_validate(AccountDeletePayload)
    def post(self, args: AccountDeletePayload, request_context: RequestContext):
        try:
            application_services().accounts.deletion.request_deletion(
                request_context,
                token=args.token,
                code=args.code,
            )
        except account_errors.InvalidAccountDeletionVerificationError:
            raise InvalidAccountDeletionCodeError() from None

        return SimpleResultResponse(result="success").model_dump(mode="json")


@console_ns.route("/account/delete/feedback")
class AccountDeleteUpdateFeedbackApi(Resource):
    @console_ns.expect(console_ns.models[AccountDeletionFeedbackPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @setup_required
    @model_validate(AccountDeletionFeedbackPayload)
    def post(self, args: AccountDeletionFeedbackPayload):
        application_services().accounts.deletion_feedback.submit(email=args.email, feedback=args.feedback)

        return SimpleResultResponse(result="success").model_dump(mode="json")


_EDUCATION_BILLING_ERRORS = (
    account_errors.EducationVerificationFailedError,
    account_errors.EducationActivationFailedError,
    account_errors.EducationRequestInProgressError,
    BillingUpstreamError,
)


def _education_billing_error(
    error: account_errors.EducationVerificationFailedError
    | account_errors.EducationActivationFailedError
    | account_errors.EducationRequestInProgressError
    | BillingUpstreamError,
) -> BaseHTTPException:
    if isinstance(error, account_errors.EducationVerificationFailedError):
        return EducationVerifyFailedError()
    if isinstance(error, account_errors.EducationActivationFailedError):
        return EducationActivateFailedError()
    if isinstance(error, account_errors.EducationRequestInProgressError):
        return BillingRequestInProgressError()
    return to_billing_request_error(error)


@console_ns.route("/account/education/verify")
class EducationVerifyApi(Resource):
    @error_responses(
        AccountNotFound,
        BillingOperationFailedError,
        BillingRequestInProgressError,
        BillingUnavailableError,
        EducationVerifyFailedError,
        EducationVerifyLimitError,
    )
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[EducationVerifyResponse.__name__])
    @console_account_admission(editions=EDUCATION_EDITIONS)
    def get(self, request_context: RequestContext):
        try:
            verification = application_services().accounts.education.verify(request_context)
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error
        except account_errors.EducationRateLimitExceededError as error:
            raise EducationVerifyLimitError() from error
        except _EDUCATION_BILLING_ERRORS as error:
            raise _education_billing_error(error) from error
        return dump_response(EducationVerifyResponse, verification)


@console_ns.route("/account/education")
class EducationApi(Resource):
    @error_responses(
        AccountNotFound,
        BillingOperationFailedError,
        BillingRequestInProgressError,
        BillingUnavailableError,
        EducationActivateFailedError,
        EducationActivateLimitError,
    )
    @console_ns.expect(console_ns.models[EducationActivatePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[EducationActivateResponse.__name__])
    @console_account_admission(editions=EDUCATION_EDITIONS)
    @model_validate(EducationActivatePayload)
    def post(self, args: EducationActivatePayload, request_context: RequestContext):
        try:
            activation = application_services().accounts.education.activate(
                request_context,
                token=args.token,
                institution=args.institution,
                role=args.role,
            )
        except account_errors.AccountNotFoundError as error:
            raise AccountNotFound() from error
        except account_errors.EducationRateLimitExceededError as error:
            raise EducationActivateLimitError() from error
        except _EDUCATION_BILLING_ERRORS as error:
            raise _education_billing_error(error) from error
        return dump_response(EducationActivateResponse, activation)

    @error_responses(BillingOperationFailedError, BillingRequestInProgressError, BillingUnavailableError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[EducationStatusResponse.__name__])
    @console_account_admission(editions=EDUCATION_EDITIONS)
    def get(self, request_context: RequestContext):
        try:
            status = application_services().accounts.education.status(request_context)
        except _EDUCATION_BILLING_ERRORS as error:
            raise _education_billing_error(error) from error
        return dump_response(EducationStatusResponse, status)


@console_ns.route("/account/education/autocomplete")
class EducationAutoCompleteApi(Resource):
    @error_responses(BillingOperationFailedError, BillingUnavailableError)
    @console_ns.doc(params=query_params_from_model(EducationAutocompleteQuery))
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[EducationAutocompleteResponse.__name__])
    @console_account_admission(editions=EDUCATION_EDITIONS)
    @model_validate(EducationAutocompleteQuery)
    def get(self, args: EducationAutocompleteQuery, request_context: RequestContext):
        try:
            institutions = application_services().accounts.education.autocomplete(
                request_context,
                keywords=args.keywords,
                page=args.page,
                limit=args.limit,
            )
        except _EDUCATION_BILLING_ERRORS as error:
            raise _education_billing_error(error) from error
        return dump_response(EducationAutocompleteResponse, institutions)


def send_change_email_code(
    context: AccountRequestContext | RequestContext, args: ChangeEmailSendPayload
) -> SimpleResultDataResponse:
    """Send an admitted Account's challenge using the existing Console arguments and HTTP errors.

    The caller must validate admission and payload first. Challenge creation does not
    change the Account; service failures retain their existing Console responses.
    """
    ip_address = extract_remote_ip(request)
    try:
        token = application_services().accounts.change_email.send_code(
            context,
            requested_email=args.email,
            language=args.language,
            phase=args.phase,
            predecessor_token=args.token,
            ip_address=ip_address,
        )
    except account_errors.ChangeEmailSendIPLimitedError:
        raise EmailSendIpLimitError() from None
    except account_errors.ChangeEmailSendRateLimitError as error:
        raise EmailChangeRateLimitExceededError(error.retry_after_minutes) from None
    except account_errors.InvalidChangeEmailTokenError:
        raise InvalidTokenError() from None
    except account_errors.InvalidChangeEmailAddressError:
        raise InvalidEmailError() from None
    except account_errors.AccountNotFoundError:
        raise AccountNotFound() from None
    return SimpleResultDataResponse(result="success", data=token)


def verify_change_email_code(
    context: AccountRequestContext | RequestContext, args: ChangeEmailValidityPayload
) -> VerificationTokenResponse:
    """Verify an admitted Account's validated challenge using the existing Console error contract.

    Success promotes the verification token without changing identity; invalid codes
    and token state retain the service's security accounting and HTTP responses.
    """
    try:
        verification = application_services().accounts.change_email.verify_code(
            context, email=args.email, code=args.code, token=args.token
        )
    except account_errors.ChangeEmailVerificationLimitError:
        raise EmailChangeLimitError() from None
    except account_errors.InvalidChangeEmailTokenError:
        raise InvalidTokenError() from None
    except account_errors.InvalidChangeEmailAddressError:
        raise InvalidEmailError() from None
    except account_errors.InvalidChangeEmailCodeError:
        raise EmailCodeError() from None
    return VerificationTokenResponse(is_valid=True, email=verification.email, token=verification.token)


def reset_change_email(
    context: AccountRequestContext | RequestContext, args: ChangeEmailResetPayload
) -> AccountSnapshot:
    """Reset an admitted Account's verified email with the existing Console behavior and errors.

    The caller supplies a validated payload and serializes the returned Account.
    Rejected verification or policy checks cannot update identity.
    """
    try:
        return application_services().accounts.change_email.reset(context, new_email=args.new_email, token=args.token)
    except account_errors.AccountEmailDomainSuspendedError:
        raise EmailDomainSuspendedError() from None
    except account_errors.AccountEmailFrozenError:
        raise AccountInFreezeError() from None
    except account_errors.AccountEmailAlreadyInUseError:
        raise EmailAlreadyInUseError() from None
    except account_errors.InvalidChangeEmailTokenError:
        raise InvalidTokenError() from None
    except account_errors.AccountNotFoundError:
        raise AccountNotFound() from None


def check_change_email_available(
    context: AccountRequestContext | RequestContext, args: CheckEmailUniquePayload
) -> SimpleResultResponse:
    """Check an admitted caller's validated address using existing Console policy and errors.

    Availability checks leave Account and token state unchanged, including on failure.
    """
    try:
        application_services().accounts.change_email.ensure_available(args.email, account_id=context.account_id)
    except account_errors.AccountEmailDomainSuspendedError:
        raise EmailDomainSuspendedError() from None
    except account_errors.AccountEmailFrozenError:
        raise AccountInFreezeError() from None
    except account_errors.AccountEmailAlreadyInUseError:
        raise EmailAlreadyInUseError() from None
    return SimpleResultResponse(result="success")


@console_ns.route("/account/change-email")
class ChangeEmailSendEmailApi(Resource):
    @error_responses(
        AccountNotFound, EmailChangeRateLimitExceededError, EmailSendIpLimitError, InvalidEmailError, InvalidTokenError
    )
    @console_ns.expect(console_ns.models[ChangeEmailSendPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultDataResponse.__name__])
    @console_account_admission(require_change_email_enabled=True)
    @model_validate(ChangeEmailSendPayload)
    def post(self, args: ChangeEmailSendPayload, request_context: RequestContext):
        return send_change_email_code(request_context, args).model_dump(mode="json")


@console_ns.route("/account/change-email/validity")
class ChangeEmailCheckApi(Resource):
    @error_responses(EmailChangeLimitError, EmailCodeError, InvalidEmailError, InvalidTokenError)
    @console_ns.expect(console_ns.models[ChangeEmailValidityPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[VerificationTokenResponse.__name__])
    @console_account_admission(require_change_email_enabled=True)
    @model_validate(ChangeEmailValidityPayload)
    def post(self, args: ChangeEmailValidityPayload, request_context: RequestContext):
        return verify_change_email_code(request_context, args).model_dump(mode="json")


@console_ns.route("/account/change-email/reset")
class ChangeEmailResetApi(Resource):
    @error_responses(
        AccountInFreezeError, AccountNotFound, EmailAlreadyInUseError, EmailDomainSuspendedError, InvalidTokenError
    )
    @console_ns.expect(console_ns.models[ChangeEmailResetPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AccountResponse.__name__])
    @console_account_admission(require_change_email_enabled=True)
    @model_validate(ChangeEmailResetPayload)
    def post(self, args: ChangeEmailResetPayload, request_context: RequestContext):
        updated_account = reset_change_email(request_context, args)
        return dump_response(AccountResponse, updated_account)


@console_ns.route("/account/change-email/check-email-unique")
class CheckEmailUnique(Resource):
    @error_responses(AccountInFreezeError, EmailAlreadyInUseError, EmailDomainSuspendedError)
    @console_ns.expect(console_ns.models[CheckEmailUniquePayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission()
    @model_validate(CheckEmailUniquePayload)
    def post(self, args: CheckEmailUniquePayload, request_context: RequestContext):
        return check_change_email_available(request_context, args).model_dump(mode="json")
