"""Canonical error contract for the /openapi/v1 surface.

``ErrorBody`` is the wire shape an /openapi/v1 endpoint emits for a non-2xx
response, with two exceptions: RFC 8628 device-flow responses (that shape is
mandated by the OAuth spec), and a failed DSL import or import confirm, which
answers 400 with the ``Import`` body (``status: failed`` and ``error``), as the
console does::

    code     str                 semantic error code (OpenApiErrorCode member)
    message  str                 human-readable summary
    status   int                 HTTP status, duplicated in the body
    hint     str | None          actionable next step for the caller
    hints    list[Hint] | None   ops the caller can run next, with ready input
    details  list[ErrorDetail]   per-field validation breakdown {type, loc, msg}

``OpenApiErrorFormatter`` is injected into ``ExternalApi`` so every
error-handler path funnels through one builder, and it also rewrites
``e.data`` because flask-restx ``Api.handle_error`` lets a pre-existing
``e.data`` override the registered handler's return value.

The transport-generic enum members, ``_CODE_BY_STATUS`` and the
``OpenApiError``/``OpenApiErrorFormatter`` bases are openapi-only today;
promote them to ``libs`` if a second surface adopts ``ErrorBody``.
"""

import contextlib
import logging
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Final, NoReturn
from uuid import UUID

from flask_restx import abort
from pydantic import BaseModel
from werkzeug.exceptions import HTTPException

from controllers.openapi._models import Hint
from libs.external_api import http_status_message
from services.workflow_test_credentials import TestCredentialNotReadyError, TestCredentialStatus

REQUEST_VALIDATION_FAILED: Final = "Request validation failed"


def refuse_invalid_request(errors: Sequence[Mapping[str, Any]]) -> NoReturn:
    """Answer a request whose input did not validate.

    Precondition: errors are pydantic error details without input values, URLs or context.
    Postcondition: raises the 422 every request validation answers, with errors as its details.
    """
    abort(422, message=REQUEST_VALIDATION_FAILED, errors=list(errors))


class OpenApiErrorCode(StrEnum):
    # transport-generic (resolved from HTTP status for plain werkzeug raises)
    BAD_REQUEST = "bad_request"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    NOT_ACCEPTABLE = "not_acceptable"
    CONFLICT = "conflict"
    REQUEST_TOO_LARGE = "request_entity_too_large"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    INVALID_PARAM = "invalid_param"
    TOO_MANY_REQUESTS = "too_many_requests"
    INTERNAL_ERROR = "internal_server_error"
    BAD_GATEWAY = "bad_gateway"
    UNKNOWN = "unknown"
    # domain codes (must match the error_code attribute of the exception
    # classes raised on the openapi surface)
    APP_UNAVAILABLE = "app_unavailable"
    AGENT_NOT_PUBLISHED = "agent_not_published"
    APP_NOT_PUBLISHED = "app_not_published"
    CONVERSATION_COMPLETED = "conversation_completed"
    PROVIDER_NOT_INITIALIZE = "provider_not_initialize"
    PROVIDER_QUOTA_EXCEEDED = "provider_quota_exceeded"
    MODEL_NOT_SUPPORTED = "model_currently_not_support"
    COMPLETION_REQUEST_ERROR = "completion_request_error"
    RATE_LIMIT_ERROR = "rate_limit_error"
    FILE_TOO_LARGE = "file_too_large"
    UNSUPPORTED_FILE_TYPE = "unsupported_file_type"
    NO_FILE_UPLOADED = "no_file_uploaded"
    TOO_MANY_FILES = "too_many_files"
    FILENAME_NOT_EXISTS = "filename_not_exists"
    FILE_EXTENSION_BLOCKED = "file_extension_blocked"
    MEMBER_LIMIT_EXCEEDED = "member_limit_exceeded"
    MEMBER_LICENSE_EXCEEDED = "member_license_exceeded"
    HUMAN_INPUT_FORM_NOT_FOUND = "form_not_found"
    RECIPIENT_SURFACE_MISMATCH = "recipient_surface_mismatch"
    KNOWLEDGE_FS_ACCESS_DENIED = "knowledge_fs_access_denied"
    KNOWLEDGE_FS_CONFLICT = "knowledge_fs_conflict"
    KNOWLEDGE_FS_INVALID_REQUEST = "knowledge_fs_invalid_request"
    KNOWLEDGE_FS_REQUEST_REJECTED = "knowledge_fs_request_rejected"
    KNOWLEDGE_FS_REQUEST_TOO_LARGE = "knowledge_fs_request_too_large"
    KNOWLEDGE_FS_RESOURCE_NOT_FOUND = "knowledge_fs_resource_not_found"
    KNOWLEDGE_FS_UNAVAILABLE = "knowledge_fs_unavailable"
    CATALOG_STALE = "catalog_stale"
    TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE = "trigger_workflow_service_mode_unavailable"
    RUN_NOT_FOUND = "run_not_found"
    RUN_NOT_STOPPABLE = "run_not_stoppable"
    JOB_NOT_FOUND = "job_not_found"
    JOB_NOT_SUPPORTED = "job_not_supported"
    VERSION_NOT_FOUND = "version_not_found"
    VERSION_NOT_RESTORABLE = "version_not_restorable"
    DRAFT_NOT_FOUND = "draft_not_found"
    ENV_VARIABLE_NOT_FOUND = "env_variable_not_found"
    SECRET_MASK_UNKNOWN_ID = "secret_mask_unknown_id"
    WEBAPP_ACCESS_REQUIRES_EE = "webapp_access_requires_ee"
    WEBAPP_ACCESS_UNAVAILABLE = "webapp_access_unavailable"
    NODE_TYPE_NOT_FOUND = "node_type_not_found"
    NODE_NOT_FOUND = "node_not_found"
    WEBAPP_ACCESS_MODE_CONSOLE_ONLY = "webapp_access_mode_console_only"
    WEBAPP_PUBLIC_ACCESS_DISABLED = "webapp_public_access_disabled"
    SECRET_MASK_NOT_SECRET = "secret_mask_not_secret"
    MARKETPLACE_DISABLED = "marketplace_disabled"
    MARKETPLACE_UNAVAILABLE = "marketplace_unavailable"
    PLUGIN_INSTALL_FORBIDDEN = "plugin_install_forbidden"
    PLUGIN_NOT_INSTALLED = "plugin_not_installed"
    PROVIDER_NOT_FOUND = "provider_not_found"
    TOOL_NOT_FOUND = "tool_not_found"
    CREDENTIAL_INVALID = "credential_invalid"
    CREDENTIAL_OAUTH_ONLY = "credential_oauth_only"
    CREDENTIAL_NOT_FOUND = "credential_not_found"
    MODEL_NOT_FOUND = "model_not_found"
    PLUGIN_SERVICE_UNAVAILABLE = "plugin_service_unavailable"
    DSL_INVALID = "dsl_invalid"
    DRAFT_CHANGED = "draft_changed"
    APP_MODE_MISMATCH = "app_mode_mismatch"
    SERVICE_API_DISABLED = "service_api_disabled"
    TEST_CREDENTIALS_NOT_READY = "test_credentials_not_ready"
    END_USER_AUTH_IN_TRIGGER_WORKFLOW = "end_user_auth_in_trigger_workflow"
    END_USER_AUTH_IN_WORKFLOW_TOOL = "end_user_auth_in_workflow_tool"
    PRIVATE_APP_ACCESS_DENIED = "private_app_access_denied"
    SKILLS_DISABLED = "skills_disabled"
    SKILL_NOT_FOUND = "skill_not_found"
    SKILL_VERSION_NOT_FOUND = "skill_version_not_found"
    SKILL_NAME_CONFLICT = "skill_name_conflict"
    SKILL_NAME_MISMATCH = "skill_name_mismatch"
    SKILL_PACKAGE_INVALID = "skill_package_invalid"
    APP_FOLDER_INVALID = "app_folder_invalid"
    APP_FOLDER_NOT_EXPORTABLE = "app_folder_not_exportable"
    SKILL_REQUEST_REJECTED = "skill_request_rejected"
    MAX_KEYS_EXCEEDED = "max_keys_exceeded"
    UPLOAD_NOT_FOUND = "upload_not_found"
    UPLOAD_NOT_RECEIVED = "upload_not_received"
    UPLOAD_LINK_EXPIRED = "upload_link_expired"
    DOWNLOAD_LINK_EXPIRED = "download_link_expired"
    UPLOAD_ALREADY_RECEIVED = "upload_already_received"
    UPLOAD_TOO_LARGE = "upload_too_large"
    UPLOAD_NOT_A_ZIP = "upload_not_a_zip"
    UPLOAD_IS_A_FOLDER = "upload_is_a_folder"
    UPLOAD_IS_ONE_FILE = "upload_is_one_file"
    UPLOAD_FIELD_TOO_LONG = "upload_field_too_long"
    UPLOAD_ARCHIVE_INVALID = "upload_archive_invalid"
    TRANSFERS_BUSY = "transfers_busy"
    ONE_SHOT_CALL_GONE = "one_shot_call_gone"
    ONE_SHOT_CALL_UNFINISHED = "one_shot_call_unfinished"
    ONE_SHOT_CALL_OUTDATED = "one_shot_call_outdated"
    ONE_SHOT_CALL_FILES_DIFFER = "one_shot_call_files_differ"
    FILE_TRANSFERS_DISABLED = "file_transfers_disabled"
    TRIGGER_SUBSCRIPTION_NOT_FOUND = "trigger_subscription_not_found"
    TRIGGER_SUBSCRIPTION_CONFLICT = "trigger_subscription_conflict"
    TRIGGER_SUBSCRIPTION_LIMIT_EXCEEDED = "trigger_subscription_limit_exceeded"
    TRIGGER_SUBSCRIPTION_PROVIDER_ERROR = "trigger_subscription_provider_error"


class ErrorDetail(BaseModel):
    type: str
    loc: list[str | int] = []
    msg: str


class ErrorBody(BaseModel):
    """Canonical non-2xx body. ``code`` is typed ``str`` (not the enum) so the
    generated client schema stays an open enum — old CLIs keep parsing when a
    future server adds a code. Formatter tests pin emitted values to the enum."""

    code: str
    message: str
    status: int
    hint: str | None = None
    hints: list[Hint] | None = None
    details: list[ErrorDetail] | None = None


_CODE_BY_STATUS: dict[int, OpenApiErrorCode] = {
    400: OpenApiErrorCode.BAD_REQUEST,
    401: OpenApiErrorCode.UNAUTHORIZED,
    403: OpenApiErrorCode.FORBIDDEN,
    404: OpenApiErrorCode.NOT_FOUND,
    405: OpenApiErrorCode.METHOD_NOT_ALLOWED,
    406: OpenApiErrorCode.NOT_ACCEPTABLE,
    409: OpenApiErrorCode.CONFLICT,
    413: OpenApiErrorCode.REQUEST_TOO_LARGE,
    415: OpenApiErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: OpenApiErrorCode.INVALID_PARAM,
    429: OpenApiErrorCode.TOO_MANY_REQUESTS,
    500: OpenApiErrorCode.INTERNAL_ERROR,
    502: OpenApiErrorCode.BAD_GATEWAY,
}

_GENERIC_500_MESSAGE = "Internal Server Error"

logger = logging.getLogger(__name__)


class OpenApiError(HTTPException):
    """Dedicated throwable for the /openapi/v1 surface.

    A subclass declares ``code`` (HTTP status), ``error_code`` and
    ``description`` exactly once; call sites just ``raise SomeError()`` —
    no per-site dict building, no duplicated message constants. The
    formatter emits all three (plus optional ``hint``/``details``) verbatim.
    """

    code = 400
    error_code: OpenApiErrorCode = OpenApiErrorCode.UNKNOWN
    hint: str | None = None
    hints: list[Hint] | None = None

    def __init__(
        self,
        message: str | None = None,
        *,
        hint: str | None = None,
        hints: list[Hint] | None = None,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(description=message)
        if hint is not None:
            self.hint = hint
        if hints is not None:
            self.hints = hints
        self.details = details


class OpenApiErrorFormatter:
    """Builds the canonical ErrorBody from whatever the shared handlers computed.

    Resolution order for ``code``: explicit ``error_code`` class attribute
    (BaseHTTPException subclasses and OpenApiError subclasses) → HTTP status
    map → ``unknown``. Class-name-derived codes from the shared handler are
    deliberately ignored — they are not a stable contract.
    """

    def finalize(self, e: Exception, data: dict[str, Any], status_code: int) -> dict[str, Any]:
        exc_data = getattr(e, "data", None)
        merged: dict[str, Any] = {**data, **exc_data} if isinstance(exc_data, dict) else dict(data)

        # finalize runs inside the framework error handler: raising here would
        # replace the response with an unformatted 500, so fall back instead
        try:
            body = ErrorBody(
                code=self._resolve_code(e, status_code),
                message=self._resolve_message(e, merged, status_code),
                status=status_code,
                hint=self._resolve_hint(e),
                hints=e.hints if isinstance(e, OpenApiError) else None,
                details=self._extract_details(e, merged),
            )
            wire = body.model_dump(mode="json", exclude_none=True)
        except Exception:
            logger.exception("error-body build failed; emitting fallback body")
            wire = {
                "code": str(_CODE_BY_STATUS.get(status_code, OpenApiErrorCode.UNKNOWN)),
                "message": http_status_message(status_code) or "request failed",
                "status": status_code,
            }

        # flask-restx Api.handle_error does `data = getattr(e, "data", default_data)`
        # AFTER our handler returns, so a pre-existing e.data (flask_restx.abort,
        # BaseHTTPException) would override the canonical body. Rewrite it.
        with contextlib.suppress(AttributeError):
            e.data = wire  # type: ignore[attr-defined]
        return wire

    def _resolve_code(self, e: Exception, status_code: int) -> str:
        explicit = getattr(type(e), "error_code", None)
        return self.code_for(status_code, str(explicit) if isinstance(explicit, str) else None)

    @staticmethod
    def code_for(status_code: int, error_code: str | None) -> str:
        """The wire ``code`` for an exception class's ``error_code`` (if any) at this status."""
        if error_code is not None and error_code != "unknown":
            return error_code
        return str(_CODE_BY_STATUS.get(status_code, OpenApiErrorCode.UNKNOWN))

    def _resolve_message(self, e: Exception, merged: dict[str, Any], status_code: int) -> str:
        if status_code >= 500 and not isinstance(e, OpenApiError):
            return _GENERIC_500_MESSAGE
        message = merged.get("message")
        if isinstance(message, str) and message:
            return message
        return http_status_message(status_code) or "request failed"

    def _resolve_hint(self, e: Exception) -> str | None:
        hint = getattr(e, "hint", None)
        return hint if isinstance(hint, str) and hint else None

    def _extract_details(self, e: Exception, merged: dict[str, Any]) -> list[ErrorDetail] | None:
        explicit = getattr(e, "details", None)
        if isinstance(explicit, list) and explicit and all(isinstance(d, ErrorDetail) for d in explicit):
            return explicit
        # an already-canonical body (e.g. e.data rewritten by a prior finalize)
        # carries "details"; re-validate so finalize stays idempotent
        canonical = merged.get("details")
        if isinstance(canonical, list) and canonical and all(isinstance(d, dict) for d in canonical):
            return [ErrorDetail.model_validate(d) for d in canonical]
        errors = merged.get("errors")
        if isinstance(errors, list) and errors:
            details = [
                ErrorDetail(
                    type=str(item.get("type", "invalid")),
                    loc=[part for part in item.get("loc", []) if self._is_loc_part(part)],
                    msg=str(item.get("msg", "")),
                )
                for item in errors
                if isinstance(item, dict)
            ]
            return details or None
        params = merged.get("params")
        if isinstance(params, str) and params:
            return [ErrorDetail(type="invalid", loc=[params], msg=str(merged.get("message", "")))]
        return None

    @staticmethod
    def _is_loc_part(part: Any) -> bool:
        # bool is an int subclass but is not a valid path segment
        return isinstance(part, (str, int)) and not isinstance(part, bool)


class FilenameNotExists(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.FILENAME_NOT_EXISTS
    description = "The specified filename does not exist."


class MemberLimitExceeded(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.MEMBER_LIMIT_EXCEEDED
    description = "Subscription member limit reached."
    hint = "Upgrade your plan to invite more members or remove an existing member first."


class MemberLicenseExceeded(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.MEMBER_LICENSE_EXCEEDED
    description = "Workspace member license capacity reached."
    hint = "Contact your workspace administrator to expand the license seat count."


class HumanInputFormNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.HUMAN_INPUT_FORM_NOT_FOUND
    description = "No human-input form matches this token. It may be wrong, expired, or already submitted."


class RecipientSurfaceMismatch(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.RECIPIENT_SURFACE_MISMATCH
    description = "This form's recipient can't be submitted via the OpenAPI surface."
    hint = "Action it through its channel (web app or console)."


class KnowledgeFsInvalidRequestError(OpenApiError):
    code = 400
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_INVALID_REQUEST
    description = "The Agent Knowledge Base request is invalid."


class KnowledgeFsAccessDeniedError(OpenApiError):
    code = 403
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_ACCESS_DENIED
    description = "Access to this Agent Knowledge Base is denied."


class KnowledgeFsResourceNotFoundError(OpenApiError):
    code = 404
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_RESOURCE_NOT_FOUND
    description = "The Agent Knowledge Base or entry was not found."


class KnowledgeFsConflictError(OpenApiError):
    code = 409
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_CONFLICT
    description = "The Agent Knowledge Base request conflicts with the current state."


class KnowledgeFsRequestTooLargeError(OpenApiError):
    code = 413
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_REQUEST_TOO_LARGE
    description = "The Agent Knowledge Base request exceeds the allowed size."


class KnowledgeFsRequestRejectedError(OpenApiError):
    code = 422
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_REQUEST_REJECTED
    description = "The Agent Knowledge Base request could not be processed."


class KnowledgeFsUnavailableError(OpenApiError):
    code = 503
    error_code = OpenApiErrorCode.KNOWLEDGE_FS_UNAVAILABLE
    description = "Agent Knowledge Base is temporarily unavailable."


class CatalogStale(OpenApiError):  # noqa: N818
    code = 412
    error_code = OpenApiErrorCode.CATALOG_STALE
    description = "The request was built from a catalog that is not this server's current catalog."
    hint = "GET /openapi/v1/_catalog, rebuild the request from it, and send its sha256 in X-Dify-Catalog."


class InvalidFilePart(OpenApiError):  # noqa: N818
    code = 422
    error_code = OpenApiErrorCode.INVALID_PARAM
    description = "A request part could not be used"


class RequestOverRouteLimits(OpenApiError):  # noqa: N818
    code = 413
    error_code = OpenApiErrorCode.REQUEST_TOO_LARGE
    description = "Request is over this route's limits"


class AppNotPublished(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.APP_NOT_PUBLISHED
    description = "This app has never been published, so it has no version to run."
    hint = "Publish the draft with publish.console_app, or test the draft with the test.console_app op for its mode."


class RunNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.RUN_NOT_FOUND
    description = "No run with this id exists for this app."


class JobNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.JOB_NOT_FOUND
    description = "No job with this id exists for this app, or it has expired."


class JobNotSupported(OpenApiError):  # noqa: N818
    """422: a chat, agent-chat or completion app's runs execute in the API process, so they cannot run as jobs yet."""

    code = 422
    error_code = OpenApiErrorCode.JOB_NOT_SUPPORTED
    description = "Chat, agent and completion apps cannot run as a job."
    hint = "Call it without the job header to stream it."


class RunNotStoppable(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.RUN_NOT_STOPPABLE
    description = (
        "This run has already finished, or it started before runs recorded a stop id; stop it from the console."
    )


class VersionNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.VERSION_NOT_FOUND
    description = "No version with this id exists for this app."


class WebAppAccessRequiresEE(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.WEBAPP_ACCESS_REQUIRES_EE
    description = "Web-app access control needs Dify Enterprise with web-app sign-in turned on."


class WebAppAccessUnavailable(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.WEBAPP_ACCESS_UNAVAILABLE
    description = "Web-app access could not be read or changed."
    hint = "Enterprise is unreachable or did not answer."


class NodeTypeNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.NODE_TYPE_NOT_FOUND
    description = "No node type with this name exists on this server."
    hint = "List the node types with get.node_type."


class NodeNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.NODE_NOT_FOUND
    description = "The draft has no node with this id."


class WebAppAccessModeConsoleOnly(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.WEBAPP_ACCESS_MODE_CONSOLE_ONLY
    description = "Member lists for access_mode private must be chosen in the Dify console."
    hint = "Use public, private_all or sso_verified here."


class WebAppPublicAccessDisabled(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.WEBAPP_PUBLIC_ACCESS_DISABLED
    description = "This server does not allow web apps with access_mode public."
    hint = "Use private_all or sso_verified."


class VersionNotRestorable(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.VERSION_NOT_RESTORABLE
    description = "Only a published version can be restored."


class DraftNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.DRAFT_NOT_FOUND
    description = "This app has no draft."


class EnvVariableNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.ENV_VARIABLE_NOT_FOUND
    description = "The draft has no environment variable with this id."


class SecretMaskUnknownId(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.SECRET_MASK_UNKNOWN_ID
    description = "The value is the masked secret placeholder, but env_id is not an existing secret."


class SecretMaskNotSecret(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.SECRET_MASK_NOT_SECRET
    description = "The value is the masked secret placeholder, which only a secret value_type can keep."


class MarketplaceDisabled(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.MARKETPLACE_DISABLED
    description = "Marketplace is disabled on this server."
    hint = "Ask an admin to install the plugin."


class MarketplaceUnavailable(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.MARKETPLACE_UNAVAILABLE
    description = "The marketplace did not answer."


class PluginInstallForbidden(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.PLUGIN_INSTALL_FORBIDDEN
    description = "Plugin install is not allowed here."


class PluginNotInstalled(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.PLUGIN_NOT_INSTALLED
    description = "This plugin is not installed in the workspace."
    hint = "List installed plugins with get.plugin."


class ProviderNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.PROVIDER_NOT_FOUND
    description = "No provider with this id in the workspace."
    hint = "Provider ids look like langgenius/openai/openai; get.plugin shows them under provides."


class ToolNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.TOOL_NOT_FOUND
    description = "This workspace has no such tool."
    hint = "Find installed tools with get.tool, and plugins to install with get.marketplace.plugin."


class TriggerProviderNotFound(ProviderNotFound):
    description = "No trigger provider with this id in the workspace."
    hint = "Trigger provider ids look like langgenius/lark_trigger/lark_trigger; get.trigger_provider lists them."


class CredentialInvalid(OpenApiError):  # noqa: N818
    code = 422
    error_code = OpenApiErrorCode.CREDENTIAL_INVALID
    description = "The provider rejected these credentials; nothing was saved."


class CredentialOAuthOnly(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.CREDENTIAL_OAUTH_ONLY
    description = "This provider uses OAuth."
    hint = "Ask the user to authorize it in the console."


class CredentialNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.CREDENTIAL_NOT_FOUND
    description = "No credential with this id for this provider that you can see."
    hint = "List them with the describe op of the provider."


class ModelNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.MODEL_NOT_FOUND
    description = "No custom model with this name and type for this provider."
    hint = "Custom models are listed under custom_models of describe.model_provider."


class PluginServiceUnavailable(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.PLUGIN_SERVICE_UNAVAILABLE
    description = "Plugin service is unavailable."


class DslInvalid(OpenApiError):  # noqa: N818
    code = 422
    error_code = OpenApiErrorCode.DSL_INVALID
    description = "The DSL has problems the import refuses; each is in details with its location"


class DraftChanged(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.DRAFT_CHANGED
    description = "The draft changed after it was exported. Export it again and reapply your edits."


class AppModeMismatch(OpenApiError):  # noqa: N818
    code = 422
    error_code = OpenApiErrorCode.APP_MODE_MISMATCH
    description = "This op does not serve apps of this mode."
    hint = "describe.console_app shows the app's mode."


class ServiceApiDisabled(OpenApiError):  # noqa: N818
    code = 403
    error_code = OpenApiErrorCode.SERVICE_API_DISABLED
    description = "This app's Service API is turned off."
    hint = "A workspace admin can turn it on; hints holds the op."


class TestCredentialsNotReady(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.TEST_CREDENTIALS_NOT_READY
    description = "Every EndUser tool node needs a ready test credential before a draft test can run."
    hint = "Choose a test credential for each listed node in the Dify console draft, then retest."

    @classmethod
    def listing(cls, error: TestCredentialNotReadyError) -> "TestCredentialsNotReady":
        """One detail per node whose test credential is not connected."""
        return cls(
            details=[
                ErrorDetail(
                    type=state.status,
                    loc=["credentials", state.node_id],
                    msg=f"Test credential is {state.status}.",
                )
                for state in error.result.credentials
                if state.status is not TestCredentialStatus.CONNECTED
            ]
        )


class EndUserAuthInTriggerWorkflow(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.END_USER_AUTH_IN_TRIGGER_WORKFLOW
    description = "EndUser tool credentials cannot be published in a workflow started by a trigger."
    hint = "Switch those tool nodes to workspace credentials, or drop the trigger before publishing."


class EndUserAuthInWorkflowTool(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.END_USER_AUTH_IN_WORKFLOW_TOOL
    description = "EndUser tool credentials cannot be published while this app is registered as a workflow tool."
    hint = "Switch those tool nodes to workspace credentials, or stop exposing this app as a workflow tool."


class PrivateAppAccessDenied(OpenApiError):  # noqa: N818
    """The hint names the operations that change web access; it carries no hints entry, as choosing one would tell
    a refused caller the app's mode."""

    code = 403
    error_code = OpenApiErrorCode.PRIVATE_APP_ACCESS_DENIED
    description = "This app's web access is private, and this login is not on its list."


class SkillsDisabled(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.SKILLS_DISABLED
    description = "Skills are turned off on this server."
    hint = "Ask an admin to turn on Skills."


class SkillNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.SKILL_NOT_FOUND
    description = "No skill with this id exists in this workspace."
    hint = "List them with get.skill."


class SkillVersionNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.SKILL_VERSION_NOT_FOUND
    description = "No version with this id exists for this skill."
    hint = "List them with get.skill.version."


class SkillNameConflict(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.SKILL_NAME_CONFLICT
    description = "A skill with this name already exists in this workspace."


class SkillNameMismatch(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.SKILL_NAME_MISMATCH
    description = "The name in SKILL.md is not the name of the skill being overwritten."


class SkillPackageInvalid(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.SKILL_PACKAGE_INVALID
    description = "The skill folder is not a valid skill."


class AppFolderInvalid(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.APP_FOLDER_INVALID
    description = "The app folder has a path the server does not accept."


class AppFolderNotExportable(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.APP_FOLDER_NOT_EXPORTABLE
    description = "The app cannot be shown as a folder; each reason is in details."


class AppFolderTooLarge(OpenApiError):  # noqa: N818
    code = 413
    error_code = OpenApiErrorCode.REQUEST_TOO_LARGE
    description = "The app folder is over a limit of this server."


class SkillPackageTooLarge(OpenApiError):  # noqa: N818
    code = 413
    error_code = OpenApiErrorCode.REQUEST_TOO_LARGE
    description = "The skill folder is over a limit of this server."


class SkillRequestRejected(OpenApiError):  # noqa: N818
    error_code = OpenApiErrorCode.SKILL_REQUEST_REJECTED
    description = "The skill request was refused."

    def __init__(
        self, message: str | None = None, *, status_code: int, details: list[ErrorDetail] | None = None
    ) -> None:
        super().__init__(message, details=details)
        self.code = status_code


class ApiKeyLimitExceeded(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.MAX_KEYS_EXCEEDED
    description = "The API key limit has been reached."


class AppApiKeyNotReady(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.AGENT_NOT_PUBLISHED
    description = "Publish the Agent before enabling Web App or API access."


class UploadNotFound(OpenApiError):  # noqa: N818
    """404 on the transfer byte route; 400 when the id sits in a request body."""

    error_code = OpenApiErrorCode.UPLOAD_NOT_FOUND
    description = "No upload for this login. It is unknown, expired, or was dropped to make room."

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.code = status_code


class UploadNotReceived(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_NOT_RECEIVED
    description = "The upload was prepared but no file reached this server."


class UploadLinkExpired(OpenApiError):  # noqa: N818
    code = 410
    error_code = OpenApiErrorCode.UPLOAD_LINK_EXPIRED
    description = "The upload link has expired. Prepare again."


class DownloadLinkExpired(OpenApiError):  # noqa: N818
    code = 410
    error_code = OpenApiErrorCode.DOWNLOAD_LINK_EXPIRED
    description = (
        "The download link has expired. Pass the id to an operation, or run the operation again for a new link."
    )


class UploadAlreadyReceived(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.UPLOAD_ALREADY_RECEIVED
    description = "This upload already holds a different file. Prepare again to send another."


class UploadTooLarge(OpenApiError):  # noqa: N818
    code = 413
    error_code = OpenApiErrorCode.UPLOAD_TOO_LARGE
    description = "The file is larger than this server allows."


class UploadFieldTooLong(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_FIELD_TOO_LONG
    description = "The file's name or type is longer than this server stores."


class UploadNotAZip(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_NOT_A_ZIP
    description = "Send a zip of the folder's contents."


class UploadIsAFolder(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_IS_A_FOLDER
    description = (
        'This upload is a folder, and this field takes one file. Call prepare.upload without "folder" and send '
        "one file."
    )


class UploadIsOneFile(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_IS_ONE_FILE
    description = (
        'This upload is one file, and this field takes a folder. Call prepare.upload with "folder": true and send '
        'the folder, or name each file: {"<name>": "<id>"}.'
    )


class UploadArchiveInvalid(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.UPLOAD_ARCHIVE_INVALID
    description = "The folder's zip cannot be unpacked."


class UploadNotOneFile(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.BAD_REQUEST
    description = "Send exactly one file part."


class TransfersBusy(OpenApiError):  # noqa: N818
    """429 with ``Retry-After``: every slot for transfer bytes in this process is taken."""

    code = 429
    error_code = OpenApiErrorCode.TRANSFERS_BUSY
    description = "This server is moving as many files as it allows."

    def __init__(self, *, retry_after_seconds: int) -> None:
        super().__init__(f"{self.description} Retry after {retry_after_seconds} seconds.")
        self.headers = {"Retry-After": str(retry_after_seconds)}


class OneShotCallGone(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.ONE_SHOT_CALL_GONE
    description = "This command has expired or was used. An earlier try may have run. Look before you try again."


class OneShotCallUnfinished(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.ONE_SHOT_CALL_UNFINISHED
    description = "This command started and has not finished here. Look at the current state before you try again."


class OneShotCallOutdated(OpenApiError):  # noqa: N818
    code = 412
    error_code = OpenApiErrorCode.ONE_SHOT_CALL_OUTDATED
    description = "The server changed after this command was made. Nothing ran. Call the operation again for a new one."


class OneShotCallFilesDiffer(OpenApiError):  # noqa: N818
    """The command was not used up, so the same one works once it sends the right files."""

    code = 400
    error_code = OpenApiErrorCode.ONE_SHOT_CALL_FILES_DIFFER
    description = "These are not the files this command was made for."


class FileTransfersDisabled(OpenApiError):  # noqa: N818
    code = 503
    error_code = OpenApiErrorCode.FILE_TRANSFERS_DISABLED
    description = "File transfers are turned off on this server."
    hint = "Ask an admin to turn on OPENAPI_MCP_ENABLED."


class TriggerSubscriptionNotFound(OpenApiError):  # noqa: N818
    code = 404
    error_code = OpenApiErrorCode.TRIGGER_SUBSCRIPTION_NOT_FOUND
    description = "No trigger subscription with this id for this provider in this workspace."
    hint = "Trigger subscriptions are listed under get.trigger_provider.subscription."


class TriggerSubscriptionConflict(OpenApiError):  # noqa: N818
    code = 409
    error_code = OpenApiErrorCode.TRIGGER_SUBSCRIPTION_CONFLICT
    description = "Trigger subscription name already exists or the subscription changed concurrently."


class TriggerSubscriptionLimitExceeded(OpenApiError):  # noqa: N818
    code = 400
    error_code = OpenApiErrorCode.TRIGGER_SUBSCRIPTION_LIMIT_EXCEEDED
    description = "This trigger provider has reached the maximum number of subscriptions."


class TriggerSubscriptionProviderFailed(OpenApiError):  # noqa: N818
    code = 502
    error_code = OpenApiErrorCode.TRIGGER_SUBSCRIPTION_PROVIDER_ERROR
    description = "The trigger provider plugin could not complete the requested subscription operation."


def require_uuid(value: str, *, not_found: type[OpenApiError]) -> str:
    """Parse a path id as a UUID or raise 404; an unparsed id would otherwise reach
    a UUID-typed database column and fail as a 500."""
    try:
        return str(UUID(value))
    except ValueError as e:
        raise not_found() from e
