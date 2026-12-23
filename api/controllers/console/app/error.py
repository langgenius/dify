from http import HTTPStatus

from fields.base import ResponseModel
from libs.exception import AppQuotaDisabledDetails, BaseHTTPException
from models.model import AppMode
from services.entities.app_list_entities import AppListMode
from services.errors.app import AppImportListModeMismatchError


class AnnotationIdsRequiredError(BaseHTTPException):
    error_code = "bad_request"
    description = "annotation_ids are required if the parameter is provided."
    code = HTTPStatus.BAD_REQUEST


class AnnotationImportRateLimitError(BaseHTTPException):
    error_code = "too_many_requests"
    code = HTTPStatus.TOO_MANY_REQUESTS


class AppNotFoundError(BaseHTTPException):
    error_code = "app_not_found"
    description = "App not found."
    code = 404


class AppQuotaDisabledError(BaseHTTPException):
    error_code = "app_disabled"
    description = "App disabled by quota."
    code = HTTPStatus.FORBIDDEN
    details_model = AppQuotaDisabledDetails

    def __init__(self, details: AppQuotaDisabledDetails | None = None) -> None:
        super().__init__()
        if details is not None:
            assert self.data is not None
            payload = details.model_dump(mode="json")
            if details.can_export is None:
                payload.pop("can_export", None)
            self.data["details"] = payload


class LogExportLimitReachedHTTPError(BaseHTTPException):
    error_code = "log_export_limit_reached"
    description = "There is already an active log export for this requester and app."
    code = HTTPStatus.TOO_MANY_REQUESTS


class LogExportTaskNotCancelableHTTPError(BaseHTTPException):
    error_code = "log_export_task_not_cancelable"
    description = "Only queued log export tasks can be canceled."
    code = HTTPStatus.CONFLICT


class ConversationLogExportTaskNotFoundHTTPError(BaseHTTPException):
    error_code = "conversation_log_export_task_not_found"
    description = "Conversation log export task not found."
    code = HTTPStatus.NOT_FOUND


class ConversationLogExportTaskNotReadyHTTPError(BaseHTTPException):
    error_code = "conversation_log_export_task_not_ready"
    description = "The conversation log export is not ready for download."
    code = HTTPStatus.CONFLICT


class ConversationLogExportFileNotFoundHTTPError(BaseHTTPException):
    error_code = "conversation_log_export_file_not_found"
    description = "Conversation log export file not found."
    code = HTTPStatus.NOT_FOUND


class WorkflowLogExportTaskNotFoundHTTPError(BaseHTTPException):
    error_code = "workflow_log_export_task_not_found"
    description = "Workflow log export task not found."
    code = HTTPStatus.NOT_FOUND


class WorkflowLogExportTaskNotReadyHTTPError(BaseHTTPException):
    error_code = "workflow_log_export_task_not_ready"
    description = "The Workflow log export is not ready for download."
    code = HTTPStatus.CONFLICT


class WorkflowLogExportFileNotFoundHTTPError(BaseHTTPException):
    error_code = "workflow_log_export_file_not_found"
    description = "Workflow log export file not found."
    code = HTTPStatus.NOT_FOUND


class AppTriggerNotFoundError(BaseHTTPException):
    error_code = "app_trigger_not_found"
    description = "Trigger not found."
    code = HTTPStatus.NOT_FOUND


class WebhookTriggerNotFoundError(BaseHTTPException):
    error_code = "webhook_trigger_not_found"
    description = "Webhook trigger not found for this node."
    code = HTTPStatus.NOT_FOUND


class AgentPreviewUnavailableError(BaseHTTPException):
    error_code = "agent_preview_unavailable"
    description = "Agent preview is not available in this edition."
    code = HTTPStatus.FORBIDDEN


class ProviderNotInitializeError(BaseHTTPException):
    error_code = "provider_not_initialize"
    description = (
        "No valid model provider credentials found. "
        "Please go to Settings -> Model Provider to complete your provider credentials."
    )
    code = 400


class ProviderQuotaExceededError(BaseHTTPException):
    error_code = "provider_quota_exceeded"
    description = (
        "Your quota for Dify Hosted Model Provider has been exhausted. "
        "Please go to Settings -> Model Provider to complete your own provider credentials."
    )
    code = 400


class ProviderModelCurrentlyNotSupportError(BaseHTTPException):
    error_code = "model_currently_not_support"
    description = "Dify Hosted OpenAI trial currently not support the GPT-4 model."
    code = 400


class ConversationCompletedError(BaseHTTPException):
    error_code = "conversation_completed"
    description = "The conversation has ended. Please start a new conversation."
    code = 400


class AppUnavailableError(BaseHTTPException):
    error_code = "app_unavailable"
    description = "App unavailable, please check your app configurations."
    code = 400


class CompletionRequestError(BaseHTTPException):
    error_code = "completion_request_error"
    description = "Completion request failed."
    code = 400


class AppMoreLikeThisDisabledError(BaseHTTPException):
    error_code = "app_more_like_this_disabled"
    description = "The 'More like this' feature is disabled. Please refresh your page."
    code = 403


class NoAudioUploadedError(BaseHTTPException):
    error_code = "no_audio_uploaded"
    description = "Please upload your audio."
    code = 400


class AudioTooLargeError(BaseHTTPException):
    error_code = "audio_too_large"
    description = "Audio size exceeded. {message}"
    code = 413


class UnsupportedAudioTypeError(BaseHTTPException):
    error_code = "unsupported_audio_type"
    description = "Audio type not allowed."
    code = 415


class SpeechToTextDisabledError(BaseHTTPException):
    error_code = "speech_to_text_disabled"
    description = "Speech to text is disabled."
    code = 400


class DraftWorkflowNotExist(BaseHTTPException):
    error_code = "draft_workflow_not_exist"
    description = "Draft workflow need to be initialized."
    code = 404


class DraftWorkflowNotSync(BaseHTTPException):
    error_code = "draft_workflow_not_sync"
    description = "Workflow graph might have been modified, please refresh and resubmit."
    code = 409


class AppImportListModeMismatchDetails(ResponseModel):
    list_mode: AppListMode
    app_mode: AppMode


class AppImportListModeMismatchHttpError(BaseHTTPException):
    error_code = "app_import_list_mode_mismatch"
    description = "The imported app is not one the app list filtered by list_mode shows."
    code = HTTPStatus.BAD_REQUEST
    details_model = AppImportListModeMismatchDetails

    def __init__(self, error: AppImportListModeMismatchError) -> None:
        super().__init__(str(error))
        assert self.data is not None
        self.data["details"] = AppImportListModeMismatchDetails(
            list_mode=error.list_mode, app_mode=AppMode(error.app_mode)
        ).model_dump(mode="json")


class SecretVariableResetUnsupportedHTTPError(BaseHTTPException):
    error_code = "secret_variable_reset_unsupported"
    description = (
        "This Secret variable cannot be restored to its last run value. "
        "Rerun the node that produced it to generate a new value."
    )
    code = HTTPStatus.CONFLICT


class TracingConfigNotFoundError(BaseHTTPException):
    error_code = "trace_config_not_found"
    description = "Tracing configuration not found."
    code = 404


class TracingConfigAlreadyExistsError(BaseHTTPException):
    error_code = "trace_config_already_exists"
    description = "A tracing configuration already exists for this provider."
    code = 409


class UnsupportedTracingProviderError(BaseHTTPException):
    error_code = "unsupported_tracing_provider"
    description = "The tracing provider is not supported."
    code = 400


class TracingProviderUnavailableError(BaseHTTPException):
    error_code = "tracing_provider_unavailable"
    description = "The tracing provider is not available in this deployment."
    code = 400


class InvalidTracingConfigError(BaseHTTPException):
    error_code = "invalid_tracing_config"
    description = "The tracing configuration is invalid."
    code = 400


class TracingConfigVerificationFailedError(BaseHTTPException):
    error_code = "tracing_config_verification_failed"
    description = "The tracing configuration could not be verified."
    code = 400


class TracingConfigProcessingError(BaseHTTPException):
    error_code = "tracing_config_processing_failed"
    description = "The tracing configuration could not be processed."
    code = 500


class InvokeRateLimitError(BaseHTTPException):
    """Raised when the Invoke returns rate limit error."""

    error_code = "rate_limit_error"
    description = "Rate Limit Error"
    code = 429


class NeedAddIdsError(BaseHTTPException):
    error_code = "need_add_ids"
    description = "Need to add ids."
    code = 400


class AgentSandboxBindingNotFoundHTTPError(BaseHTTPException):
    error_code = "no_active_binding"
    description = "No active sandbox binding."
    code = 404


class AgentSandboxUnavailableHTTPError(BaseHTTPException):
    error_code = "inspector_unavailable"
    description = "Sandbox inspector is unavailable."
    code = 503


class AgentSandboxDownloadUnavailableHTTPError(BaseHTTPException):
    error_code = "binding_file_download_unavailable"
    description = "Sandbox file download is unavailable."
    code = 502


class AgentBackendUnreachableError(BaseHTTPException):
    error_code = "agent_backend_unreachable"
    description = "Agent backend is unreachable."
    code = 502


class AgentNotBoundError(BaseHTTPException):
    error_code = "agent_not_bound"
    description = "no agent is bound for this app/node"
    code = 400


class TracingConfigConflictError(BaseHTTPException):
    error_code = "tracing_config_conflict"
    description = "Tracing configuration changed. Refresh and try again."
    code = 409


class TriggerNodeLimitDetails(ResponseModel):
    count: int
    limit: int


class TriggerNodeLimitExceededError(BaseHTTPException):
    error_code = "trigger_node_limit_exceeded"
    description = "The workflow has more trigger nodes than the workspace plan allows."
    code = HTTPStatus.FORBIDDEN
    details_model = TriggerNodeLimitDetails

    def __init__(self, *, count: int, limit: int) -> None:
        super().__init__()
        assert self.data is not None
        self.data["details"] = TriggerNodeLimitDetails(count=count, limit=limit).model_dump(mode="json")


class AppInUseError(BaseHTTPException):
    error_code = "app_in_use"
    description = (
        "The app is deployed, or being deployed, to one or more environments. "
        "Undeploy it from every environment before deleting the app."
    )
    code = HTTPStatus.CONFLICT


class AppDeployUnavailableError(BaseHTTPException):
    error_code = "app_deploy_unavailable"
    description = "Cannot verify the deployment status of this resource right now. Please try again later."
    code = HTTPStatus.SERVICE_UNAVAILABLE


class WebAppAccessUnavailableHTTPError(BaseHTTPException):
    error_code = "webapp_access_unavailable"
    description = "The app access service is unavailable. Please try again later."
    code = HTTPStatus.SERVICE_UNAVAILABLE


class WebAppPublicAccessDisabledHTTPError(BaseHTTPException):
    error_code = "webapp_public_access_disabled"
    description = "Public web app access is disabled on this server."
    code = HTTPStatus.FORBIDDEN
