"""HTTP error contracts for Console operations on Agents."""

from http import HTTPStatus

from libs.exception import BaseHTTPException


class AgentNotFoundHTTPError(BaseHTTPException):
    error_code = "agent_not_found_error"
    description = "Agent not found."
    code = HTTPStatus.NOT_FOUND


class AgentVersionNotFoundHTTPError(BaseHTTPException):
    error_code = "agent_version_not_found_error"
    description = "Agent config version not found."
    code = HTTPStatus.NOT_FOUND
