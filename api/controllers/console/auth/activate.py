from contextlib import suppress

from flask import make_response, request
from flask_restx import Resource
from pydantic import BaseModel, Field, field_validator
from werkzeug.exceptions import Unauthorized

from constants.languages import supported_language
from controllers.common.schema import query_params_from_model, register_schema_models
from controllers.console import console_ns
from controllers.console.auth.error import InvitationAccountMismatchError as InvitationAccountMismatchHTTPError
from controllers.console.error import (
    AccountInFreezeError,
    AlreadyActivateError,
    EmailDomainSuspendedError,
    InvitationWorkspaceMemberLimitError,
)
from controllers.console.flask_admission import console_account_only_identity
from controllers.console.wraps import model_validate
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import EmailStr, dump_response, timezone
from libs.login import current_account_with_tenant_optional
from libs.token import extract_access_token
from services.account_errors import AccountEmailDomainSuspendedError as EmailDomainSuspendedRegistrationError
from services.account_errors import (
    FrozenAccountError,
    InvalidInvitationError,
    InvitationAccountMismatchError,
    InvitationWorkspaceFullError,
)
from services.entities.account_activation_entities import ActivationCommand, InvitationLookup
from services.errors.workspace import WorkspaceInvitationQuotaError


class ActivateCheckQuery(BaseModel):
    workspace_id: str | None = Field(default=None)
    email: EmailStr | None = Field(default=None)
    token: str


class ActivatePayload(BaseModel):
    workspace_id: str | None = Field(default=None)
    email: EmailStr | None = Field(default=None)
    token: str
    name: str | None = Field(default=None, max_length=30)
    interface_language: str | None = Field(default=None)
    timezone: str | None = Field(default=None)

    @field_validator("interface_language")
    @classmethod
    def validate_lang(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return supported_language(value)

    @field_validator("timezone")
    @classmethod
    def validate_tz(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return timezone(value)


class ActivationResponse(BaseModel):
    result: str = Field(description="Operation result")


class ActivationCheckData(BaseModel):
    workspace_name: str | None
    workspace_id: str | None
    email: str | None
    account_status: str | None = None
    requires_setup: bool | None = None
    is_current_account: bool = False


class ActivationCheckResponse(BaseModel):
    is_valid: bool = Field(description="Whether token is valid")
    data: ActivationCheckData | None = Field(default=None, description="Activation data if valid")


register_schema_models(
    console_ns,
    ActivateCheckQuery,
    ActivatePayload,
    ActivationCheckData,
    ActivationCheckResponse,
    ActivationResponse,
)


@console_ns.route("/activate/check")
class ActivateCheckApi(Resource):
    @console_account_only_identity
    @console_ns.doc("check_activation_token")
    @console_ns.doc(description="Check if activation token is valid")
    @console_ns.doc(params=query_params_from_model(ActivateCheckQuery))
    @console_ns.response(
        200,
        "Success",
        console_ns.models[ActivationCheckResponse.__name__],
    )
    @model_validate(ActivateCheckQuery)
    def get(self, args: ActivateCheckQuery):
        authenticated_account_id: str | None = None
        if extract_access_token(request) is not None:
            with suppress(Unauthorized):
                account, _ = current_account_with_tenant_optional()
                if account is not None:
                    authenticated_account_id = account.id

        result = application_services().accounts.activation.check(
            InvitationLookup(
                workspace_id=args.workspace_id,
                email=args.email,
                token=args.token,
            ),
            authenticated_account_id=authenticated_account_id,
        )
        # response-contract:ignore session-dependent invitation check must not be cached
        response = make_response(
            ActivationCheckResponse.model_validate(result, from_attributes=True).model_dump(
                mode="json",
                exclude_none=True,
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return response


@console_ns.route("/activate")
class ActivateApi(Resource):
    @console_account_only_identity
    @error_responses(
        AccountInFreezeError,
        AlreadyActivateError,
        EmailDomainSuspendedError,
        InvitationAccountMismatchHTTPError,
        InvitationWorkspaceMemberLimitError,
    )
    @console_ns.doc("activate_account")
    @console_ns.doc(description="Activate account with invitation token")
    @console_ns.expect(console_ns.models[ActivatePayload.__name__])
    @console_ns.response(
        200,
        "Account activated successfully",
        console_ns.models[ActivationResponse.__name__],
    )
    @console_ns.response(400, "Already activated or invalid token")
    @model_validate(ActivatePayload)
    def post(self, args: ActivatePayload):
        """Accept an invitation without letting an existing session act for another account.

        Token-only activation remains available for legacy clients. When the request already
        carries a console session, that session must belong to the account encoded in the
        invitation before the token is consumed or tenant membership is changed.
        """
        authenticated_account_id: str | None = None
        if extract_access_token(request) is not None:
            account, _ = current_account_with_tenant_optional()
            if account is None:
                raise Unauthorized()
            authenticated_account_id = account.id

        try:
            application_services().accounts.activation.activate(
                ActivationCommand(
                    invitation=InvitationLookup(
                        workspace_id=args.workspace_id,
                        email=args.email,
                        token=args.token,
                    ),
                    name=args.name,
                    interface_language=args.interface_language,
                    timezone=args.timezone,
                ),
                authenticated_account_id=authenticated_account_id,
            )
        except InvalidInvitationError:
            raise AlreadyActivateError() from None
        except InvitationAccountMismatchError:
            raise InvitationAccountMismatchHTTPError() from None
        except EmailDomainSuspendedRegistrationError:
            raise EmailDomainSuspendedError() from None
        except FrozenAccountError:
            raise AccountInFreezeError() from None
        except (WorkspaceInvitationQuotaError, InvitationWorkspaceFullError):
            raise InvitationWorkspaceMemberLimitError() from None

        return dump_response(ActivationResponse, {"result": "success"})
