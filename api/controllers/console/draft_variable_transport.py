"""Transport pieces shared by the draft-variable endpoints of apps, snippets and knowledge pipelines.

Holds only protocol concerns: request models, the editor role set, the translation of the
draft-variable capability's errors into HTTP errors, and response serialization. Each owner's
controller adds its own admission and its own owner-not-found translation.
"""

from collections.abc import Callable, Sequence
from functools import wraps
from http import HTTPStatus
from typing import Any, Concatenate

from flask import Response
from pydantic import BaseModel, Field

from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.rbac import RBACCheck
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, SecretVariableResetUnsupportedHTTPError
from controllers.console.flask_admission import console_account_admission
from enums.account import TenantAccountRole
from fields.workflow_draft_variable_fields import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableFullContentResponse,
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
    WorkflowDraftVariableWithoutValueResponse,
)
from libs.exception import BaseHTTPException
from libs.external_api import document_errors
from libs.helper import dump_response
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import (
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariablePatch,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.errors import (
    DraftVariableNotEditableError,
    DraftVariableNotFoundError,
    DraftVariableResetError,
    DraftVariableTypeChangedError,
    DraftWorkflowMissingError,
    InvalidDraftVariableValueError,
    ReservedNodeIdError,
    SecretDraftVariableResetError,
)

DRAFT_EDITOR_ROLES = frozenset(filter(TenantAccountRole.is_editing_role, TenantAccountRole))


class WorkflowDraftVariableListQuery(BaseModel):
    page: int = Field(default=1, ge=1, le=100_000, description="Page number")
    limit: int = Field(default=20, ge=1, le=100, description="Items per page")


class WorkflowDraftVariableUpdatePayload(BaseModel):
    name: str | None = Field(default=None, description="Variable name")
    value: Any | None = Field(default=None, description="Variable value")

    def to_patch(self) -> DraftVariablePatch:
        return DraftVariablePatch(name=self.name, value=self.value)


register_schema_models(console_ns, WorkflowDraftVariableListQuery, WorkflowDraftVariableUpdatePayload)
register_response_schema_models(
    console_ns,
    EnvironmentVariableListResponse,
    WorkflowDraftVariableFullContentResponse,
    WorkflowDraftVariableWithoutValueResponse,
    WorkflowDraftVariableResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableListResponse,
)


class DraftVariableChangedHTTPError(BaseHTTPException):
    error_code = "conflict"
    description = "The variable type changed while you were editing. Refresh and try again."
    code = HTTPStatus.CONFLICT


def draft_variable_admission[T, **P, R](
    *,
    rbac_checks: Sequence[RBACCheck] | None,
    owner_not_found: type[Exception],
    owner_http_error: Callable[[Exception], BaseHTTPException],
    documented_owner_error: type[BaseHTTPException],
) -> Callable[[Callable[Concatenate[T, RequestContext, P], R]], Callable[Concatenate[T, P], R | Response]]:
    """Admit a workspace editor, then translate owner and draft-variable failures into HTTP errors.

    A missing draft workflow is reported as ``DraftWorkflowNotExist``; handlers whose route
    answers it differently translate ``DraftWorkflowMissingError`` themselves.
    """

    def decorator(
        view: Callable[Concatenate[T, RequestContext, P], R],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(view)
        def translated(self: T, context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return view(self, context, *args, **kwargs)
            except owner_not_found as error:
                raise owner_http_error(error) from error
            except DraftWorkflowMissingError as error:
                raise DraftWorkflowNotExist() from error
            except DraftVariableNotFoundError as error:
                raise NotFoundError(description=str(error)) from error
            except DraftVariableTypeChangedError as error:
                raise DraftVariableChangedHTTPError() from error
            except SecretDraftVariableResetError as error:
                raise SecretVariableResetUnsupportedHTTPError() from error
            except (
                ReservedNodeIdError,
                InvalidDraftVariableValueError,
                DraftVariableNotEditableError,
                DraftVariableResetError,
            ) as error:
                raise InvalidArgumentError(description=str(error)) from error

        admitted = console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES, rbac_checks=rbac_checks)(translated)
        return document_errors(admitted, documented_owner_error)

    return decorator


def dump_page(page: DraftVariablePage) -> dict[str, Any]:
    return dump_response(WorkflowDraftVariableListWithoutValueResponse, page)


def dump_variables(variables: Sequence[DraftVariableDetail]) -> dict[str, Any]:
    return dump_response(WorkflowDraftVariableListResponse, {"items": variables})


def dump_variable(variable: DraftVariableDetail) -> dict[str, Any]:
    return dump_response(WorkflowDraftVariableResponse, variable)


def dump_reset(variable: DraftVariableDetail | None) -> dict[str, Any] | Response:
    """A reset that removed the variable has no body."""
    return no_content() if variable is None else dump_variable(variable)


def dump_environment_variables(variables: Sequence[EnvironmentVariableView]) -> dict[str, Any]:
    return dump_response(EnvironmentVariableListResponse, {"items": variables})


def no_content() -> Response:
    return Response("", HTTPStatus.NO_CONTENT)
