"""Admission shared by the draft-variable endpoints of apps, snippets and knowledge pipelines.

Holds only protocol concerns: the editor roles, the translation of the draft-variable
capability's errors into HTTP errors, and the request models. Each
handler writes its own admission; each owner's controller translates its owner-not-found error.
"""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus
from typing import Any

from flask import Response
from pydantic import BaseModel, Field

from controllers.common.errors import ConflictError, InvalidArgumentError, NotFoundError
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, SecretVariableResetUnsupportedHTTPError
from enums.account import TenantAccountRole
from fields.workflow_draft_variable_fields import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableFullContentResponse,
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
    WorkflowDraftVariableWithoutValueResponse,
)
from services.workflow.draft_variables.contracts import (
    DraftVariablePatch,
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
    UnreadableDraftVariableError,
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


@contextmanager
def draft_variable_errors() -> Generator[None]:
    """Translate the draft-variable capability's failures into HTTP errors.

    A missing draft workflow is reported as ``DraftWorkflowNotExist``; handlers whose route
    answers it differently translate ``DraftWorkflowMissingError`` themselves. Each owner's
    controller translates its own owner-not-found error around this.
    """
    try:
        yield
    except DraftWorkflowMissingError as error:
        raise DraftWorkflowNotExist() from error
    except DraftVariableNotFoundError as error:
        raise NotFoundError(description=str(error)) from error
    except DraftVariableTypeChangedError as error:
        raise ConflictError(description=str(error)) from error
    except SecretDraftVariableResetError as error:
        raise SecretVariableResetUnsupportedHTTPError() from error
    except (
        ReservedNodeIdError,
        InvalidDraftVariableValueError,
        DraftVariableNotEditableError,
        DraftVariableResetError,
        UnreadableDraftVariableError,
    ) as error:
        raise InvalidArgumentError(description=str(error)) from error


def no_content() -> Response:
    return Response("", HTTPStatus.NO_CONTENT)
