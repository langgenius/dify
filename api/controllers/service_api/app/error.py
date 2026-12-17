from http import HTTPStatus

from libs.exception import BaseHTTPException
from services.errors.app import (
    TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_CODE,
    TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_MESSAGE,
)


class AppNotFoundError(BaseHTTPException):
    error_code = "app_not_found"
    description = "The app no longer exists."
    code = HTTPStatus.FORBIDDEN


class AppAbnormalStatusError(BaseHTTPException):
    error_code = "app_abnormal_status"
    description = "The app's status is abnormal."
    code = HTTPStatus.FORBIDDEN


class AppApiDisabledError(BaseHTTPException):
    error_code = "app_api_disabled"
    description = "The app's API service has been disabled."
    code = HTTPStatus.FORBIDDEN


class WorkspaceNotFoundError(BaseHTTPException):
    error_code = "workspace_not_found"
    description = "Tenant does not exist."
    code = HTTPStatus.FORBIDDEN


class WorkspaceArchivedError(BaseHTTPException):
    error_code = "workspace_archived"
    description = "The workspace's status is archived."
    code = HTTPStatus.FORBIDDEN


class AppUnavailableError(BaseHTTPException):
    error_code = "app_unavailable"
    description = "App unavailable, please check your app configurations."
    code = 400


class AgentNotPublishedError(BaseHTTPException):
    error_code = "agent_not_published"
    description = "Agent has not been published. Please publish the Agent before using the API."
    code = 400


class NotCompletionAppError(BaseHTTPException):
    error_code = "not_completion_app"
    description = "Please check if your Completion app mode matches the right API route."
    code = 400


class NotChatAppError(BaseHTTPException):
    error_code = "not_chat_app"
    description = "Please check if your app mode matches the right API route."
    code = 400


class NotWorkflowAppError(BaseHTTPException):
    error_code = "not_workflow_app"
    description = "Please check if your app mode matches the right API route."
    code = 400


class WorkflowVersionExecutionNotAllowedError(BaseHTTPException):
    error_code = "workflow_version_execution_not_allowed"
    description = "Workflow version execution is not available on your current plan. Please upgrade to a paid plan."
    code = 403


class TriggerWorkflowServiceModeUnavailableError(BaseHTTPException):
    error_code = TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_CODE
    description = TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_MESSAGE
    code = 403


class ConversationCompletedError(BaseHTTPException):
    error_code = "conversation_completed"
    description = "The conversation has ended. Please start a new conversation."
    code = 400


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
        "Your quota for Dify Hosted OpenAI has been exhausted. "
        "Please go to Settings -> Model Provider to complete your own provider credentials."
    )
    code = 400


class ProviderModelCurrentlyNotSupportError(BaseHTTPException):
    error_code = "model_currently_not_support"
    description = "Dify Hosted OpenAI trial currently not support the GPT-4 model."
    code = 400


class CompletionRequestError(BaseHTTPException):
    error_code = "completion_request_error"
    description = "Completion request failed."
    code = 400


class AppSuggestedQuestionsAfterAnswerDisabledError(BaseHTTPException):
    error_code = "app_suggested_questions_after_answer_disabled"
    description = "The 'Suggested Questions After Answer' feature is disabled."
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


class ProviderNotSupportSpeechToTextError(BaseHTTPException):
    error_code = "provider_not_support_speech_to_text"
    description = "Provider not support speech to text."
    code = 400


class SpeechToTextDisabledError(BaseHTTPException):
    error_code = "speech_to_text_disabled"
    description = "Speech to text is disabled."
    code = 400


class FileNotFoundError(BaseHTTPException):
    error_code = "file_not_found"
    description = "The requested file was not found."
    code = 404


class FileAccessDeniedError(BaseHTTPException):
    error_code = "file_access_denied"
    description = "Access to the requested file is denied."
    code = 403


class ApiLogDeletionDisabledHTTPError(BaseHTTPException):
    error_code = "api_log_deletion_disabled"
    description = "Service API log deletion is disabled for this application."
    code = HTTPStatus.FORBIDDEN


class LogDeletionUnsupportedAppModeHTTPError(BaseHTTPException):
    error_code = "log_deletion_unsupported_app_mode"
    description = "Log deletion is not supported for this application mode or route."
    code = HTTPStatus.BAD_REQUEST


class LogDeletionTaskInProgressHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_in_progress"
    description = "An active log deletion task already exists for this application."
    code = HTTPStatus.CONFLICT


class LogDeletionTaskNotFoundHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_not_found"
    description = "The requested log deletion task was not found."
    code = HTTPStatus.NOT_FOUND


class LogDeletionTaskNotCancelableHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_not_cancelable"
    description = "The log deletion task is already finished and cannot be canceled."
    code = HTTPStatus.CONFLICT
