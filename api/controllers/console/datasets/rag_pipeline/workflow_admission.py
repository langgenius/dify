"""Console admission and HTTP error mapping for dataset-bound workflow operations."""

from collections.abc import Callable
from functools import wraps
from typing import Concatenate

from controllers.common.errors import ForbiddenError, InvalidArgumentError, NotFoundError
from controllers.common.rbac import RBAC_CHECKS_ATTR, DatasetId, RBACCheck, RBACPermission, enforce_rbac_checks
from controllers.console.app.error import ConversationCompletedError, DraftWorkflowNotExist, DraftWorkflowNotSync
from controllers.console.datasets.error import DatasetConcurrentUpdateError, PipelineNotFoundError
from controllers.console.flask_admission import console_account_admission
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from libs.external_api import document_errors
from machinery.context import RequestContext
from services.data_source.credential_gateway import DatasourceCredentialNotFoundError
from services.errors.app import IsDraftWorkflowError, WorkflowHashNotEqualError, WorkflowNotFoundError
from services.errors.conversation import ConversationCompletedError as Completed
from services.errors.conversation import ConversationNotExistsError
from services.errors.llm import InvokeRateLimitError
from services.errors.rag_pipeline import PipelineNotFoundError as MissingPipeline
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError as ConcurrentUpdate
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.workflows import DraftMissingError


def workflow_errors[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Map use-case failures at the Flask boundary, preserving the editor's documented error codes."""

    @wraps(view)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return view(*args, **kwargs)
        except MissingPipeline as exc:
            raise PipelineNotFoundError() from exc
        except DraftMissingError as exc:
            raise DraftWorkflowNotExist() from exc
        except WorkflowHashNotEqualError as exc:
            raise DraftWorkflowNotSync() from exc
        except DatasetAccessDeniedError as exc:
            raise ForbiddenError(str(exc)) from exc
        except (
            WorkflowNotFoundError,
            DatasetNotFoundError,
            RagPipelineResourceNotFoundError,
            DatasourceCredentialNotFoundError,
        ) as exc:
            raise NotFoundError(str(exc)) from exc
        except (IsDraftWorkflowError, DraftWorkflowDeletionError, WorkflowInUseError) as exc:
            raise InvalidArgumentError(str(exc)) from exc
        except ConcurrentUpdate as exc:
            raise DatasetConcurrentUpdateError() from exc
        except InvokeRateLimitError as exc:
            raise InvokeRateLimitHttpError(exc.description) from exc
        except ConversationNotExistsError as exc:
            raise NotFoundError("Conversation Not Exists.") from exc
        except Completed as exc:
            raise ConversationCompletedError() from exc

    return wrapped


def _pipeline_admission(permission: RBACPermission, roles: frozenset[TenantAccountRole] | None):
    checks = (RBACCheck(permission, DatasetId()),)

    def decorate[T, **P, R](view: Callable[Concatenate[T, PipelineScope, P], R]):
        @wraps(view)
        def resolve(self: T, context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
            scope = application_services().knowledge.pipeline.workflows.scope(context, str(kwargs.pop("pipeline_id")))
            enforce_rbac_checks(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                checks=checks,
                path_args={"dataset_id": scope.dataset_id},
            )
            return view(self, scope, *args, **kwargs)

        setattr(resolve, RBAC_CHECKS_ATTR, checks)
        return document_errors(console_account_admission(allowed_roles=roles)(resolve), PipelineNotFoundError)

    return decorate


pipeline_edit = _pipeline_admission(
    RBACPermission.DATASET_EDIT, frozenset(filter(TenantAccountRole.is_editing_role, TenantAccountRole))
)
pipeline_history = _pipeline_admission(RBACPermission.DATASET_READONLY, None)
dataset_transform = console_account_admission(
    allowed_roles=frozenset(filter(TenantAccountRole.is_dataset_edit_role, TenantAccountRole)),
    rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
)
