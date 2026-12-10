"""Stable HTTP error contracts for the Agent Inner API."""

from http import HTTPStatus

from libs.exception import BaseHTTPException


class InvalidAgentRequestError(BaseHTTPException):
    error_code = "invalid_request"
    description = "The Agent request is malformed."
    code = HTTPStatus.BAD_REQUEST


class AgentFileTenantNotFoundHttpError(BaseHTTPException):
    error_code = "tenant_not_found"
    description = "tenant not found"
    code = HTTPStatus.NOT_FOUND


class AgentFileUploadOwnerNotFoundHttpError(BaseHTTPException):
    error_code = "user_not_found"
    description = "user not found"
    code = HTTPStatus.NOT_FOUND


class AgentFileNotAccessibleHttpError(BaseHTTPException):
    error_code = "file_not_accessible"
    description = "File is not accessible."
    code = HTTPStatus.NOT_FOUND


class AgentInnerAppNotFoundHttpError(BaseHTTPException):
    error_code = "app_not_found"
    description = "App not found."
    code = HTTPStatus.NOT_FOUND


class AgentInnerAppTenantMismatchHttpError(BaseHTTPException):
    error_code = "app_tenant_mismatch"
    description = "App does not belong to the caller tenant."
    code = HTTPStatus.FORBIDDEN


class AgentLLMModelNotFoundHttpError(BaseHTTPException):
    error_code = "model_not_found"
    description = "Model not found."
    code = HTTPStatus.NOT_FOUND


class AgentLLMInvalidModelRequestHttpError(BaseHTTPException):
    error_code = "invalid_model_request"
    description = "Invalid model request."
    code = HTTPStatus.BAD_REQUEST


class AgentLLMQuotaExceededHttpError(BaseHTTPException):
    error_code = "agent_llm_quota_exceeded"
    description = "Insufficient AI Credits."
    code = HTTPStatus.TOO_MANY_REQUESTS


class AgentToolDeclarationNotFoundHttpError(BaseHTTPException):
    error_code = "agent_tool_declaration_not_found"
    description = "Tool declaration not found."
    code = HTTPStatus.NOT_FOUND


class AgentToolCredentialInvalidHttpError(BaseHTTPException):
    error_code = "agent_tool_credential_invalid"
    description = "Invalid tool credential."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolParametersInvalidHttpError(BaseHTTPException):
    error_code = "tool_parameters_invalid"
    description = "Invalid tool parameters."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolInvocationFailedHttpError(BaseHTTPException):
    error_code = "agent_tool_invoke_failed"
    description = "Agent tool invocation failed."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolUnexpectedHttpError(BaseHTTPException):
    error_code = "agent_tool_invoke_unexpected_error"
    description = "Agent tool invocation failed unexpectedly."
    code = HTTPStatus.INTERNAL_SERVER_ERROR
