from controllers.common.errors import PaidPlanRequiredError  # noqa: F401 - Preserve the Console import path.
from fields.base import ResponseModel
from libs.exception import BaseHTTPException


class AlreadySetupError(BaseHTTPException):
    error_code = "already_setup"
    description = "Dify has been successfully installed. Please refresh the page or return to the dashboard homepage."
    code = 403


class NotSetupError(BaseHTTPException):
    error_code = "not_setup"
    description = (
        "Dify has not been initialized and installed yet. "
        "Please proceed with the initialization and installation process first."
    )
    code = 401


class NotInitValidateError(BaseHTTPException):
    error_code = "not_init_validated"
    description = "Init validation has not been completed yet. Please proceed with the init validation process first."
    code = 401


class InitValidateFailedError(BaseHTTPException):
    error_code = "init_validate_failed"
    description = "Init validation failed. Please check the password and try again."
    code = 401


class AccountNotLinkTenantError(BaseHTTPException):
    error_code = "account_not_link_tenant"
    description = "Account not link tenant."
    code = 403


class AlreadyActivateError(BaseHTTPException):
    error_code = "already_activate"
    description = "Auth Token is invalid or account already activated, please check again."
    code = 403


class NotAllowedCreateWorkspace(BaseHTTPException):
    error_code = "not_allowed_create_workspace"
    description = "Workspace not found, please contact system admin to invite you to join in a workspace."
    code = 400


class WorkspaceMembersLimitExceeded(BaseHTTPException):
    error_code = "limit_exceeded"
    description = "Unable to add member because the maximum workspace's member limit was exceeded"
    code = 400


class InvitationWorkspaceMemberLimitError(BaseHTTPException):
    error_code = "workspace_member_limit_reached"
    description = "The workspace has reached its member limit, so this invitation cannot be accepted right now."
    code = 400


class WorkspacesLimitExceeded(BaseHTTPException):
    error_code = "limit_exceeded"
    description = "Unable to create workspace because the maximum workspace limit was exceeded"
    code = 400


class SeatsLimitExceeded(BaseHTTPException):
    error_code = "limit_exceeded"
    description = "Unable to create account because the licensed seats limit was exceeded"
    code = 400


class AccountBannedError(BaseHTTPException):
    error_code = "account_banned"
    description = "Account is banned."
    code = 400


class AccountNotFound(BaseHTTPException):
    error_code = "account_not_found"
    description = "Account not found."
    code = 400


class InvalidAccountPasswordRequestError(BaseHTTPException):
    error_code = "invalid_account_password"
    description = "The password does not satisfy the account password policy."
    code = 400


class EmailSendIpLimitError(BaseHTTPException):
    error_code = "email_send_ip_limit"
    description = "Too many emails have been sent from this IP address recently. Please try again later."
    code = 429


class UnauthorizedAndForceLogout(BaseHTTPException):
    error_code = "unauthorized_and_force_logout"
    description = "Unauthorized and force logout."
    code = 401


class AccountInFreezeError(BaseHTTPException):
    error_code = "account_in_freeze"
    code = 400
    description = (
        "This email account has been deleted within the past 30 days "
        "and is temporarily unavailable for new account registration."
    )


class EmailDomainSuspendedError(BaseHTTPException):
    error_code = "email_domain_suspended"
    code = 400
    description = "This email domain has been suspended."


class EducationVerifyLimitError(BaseHTTPException):
    error_code = "education_verify_limit"
    description = "Rate limit exceeded"
    code = 429


class EducationActivateLimitError(BaseHTTPException):
    error_code = "education_activate_limit"
    description = "Rate limit exceeded"
    code = 429


class EducationVerifyFailedError(BaseHTTPException):
    error_code = "education_verify_failed"
    description = "We couldn't verify your education status."
    code = 400


class EducationActivateFailedError(BaseHTTPException):
    error_code = "education_activate_failed"
    description = "We couldn't activate your education discount."
    code = 400


class ApiKeyLimitExceededHTTPError(BaseHTTPException):
    error_code = "max_keys_exceeded"
    description = "The API key limit has been reached."
    code = 400


class EvaluationDatasetInvalidHTTPError(BaseHTTPException):
    """The uploaded evaluation dataset cannot be run; the message names the row or column."""

    error_code = "evaluation_dataset_invalid"
    description = "Evaluation dataset is invalid."
    code = 400


class EvaluationFrameworkNotConfiguredHTTPError(BaseHTTPException):
    """The selected evaluation framework is unavailable; the message says why."""

    error_code = "evaluation_framework_not_configured"
    description = "Selected evaluation framework is unavailable."
    code = 400


class EvaluationConfigInvalidHTTPError(BaseHTTPException):
    """The evaluation configuration cannot be saved; the message names the field or model."""

    error_code = "evaluation_config_invalid"
    description = "Evaluation configuration is invalid."
    code = 400


class EvaluationMaxConcurrentRunsDetails(ResponseModel):
    limit: int


class EvaluationMaxConcurrentRunsHTTPError(BaseHTTPException):
    """The workspace already runs as many evaluations as it may at once; ``details.limit`` says how many."""

    error_code = "evaluation_max_concurrent_runs"
    description = "Maximum number of concurrent evaluation runs reached."
    code = 429
    details_model = EvaluationMaxConcurrentRunsDetails

    def __init__(self, description: str | None = None, *, limit: int | None = None) -> None:
        super().__init__(description)
        if limit is not None:
            assert self.data is not None
            self.data["details"] = EvaluationMaxConcurrentRunsDetails(limit=limit).model_dump(mode="json")


class InvalidCredentialSecretUpdateError(BaseHTTPException):
    """A credential request using ``secret_updates`` does not satisfy the provider's schema.

    Raised when ``credentials`` carries a secret field, a field is not declared by the
    schema, a required secret is cleared, or a required field ends up without a value.
    """

    error_code = "invalid_credential_secret_update"
    description = "The credential request does not match the provider's credential schema."
    code = 400
