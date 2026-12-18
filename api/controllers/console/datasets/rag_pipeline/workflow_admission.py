"""Console admission and HTTP error mapping for dataset-bound workflow operations."""

import re
from collections.abc import Callable
from functools import wraps
from typing import Concatenate

from werkzeug.routing import UUIDConverter

from controllers.common.errors import ForbiddenError, InvalidArgumentError, NotFoundError, ServiceUnavailableError
from controllers.common.rbac import (
    RBAC_CHECKS_ATTR,
    DatasetByPipeline,
    DatasetId,
    RBACCheck,
    RBACPermission,
    Workspace,
    enforce_rbac_checks,
)
from controllers.console.app.error import ConversationCompletedError, DraftWorkflowNotExist, DraftWorkflowNotSync
from controllers.console.datasets.error import DatasetConcurrentUpdateError, PipelineNotFoundError
from controllers.console.flask_admission import console_account_admission
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from libs.external_api import document_errors
from libs.login import current_account_with_tenant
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
from services.knowledge.documents.contracts import (
    DocumentVectorSpaceLimitExceededError,
    DocumentVectorSpaceUnavailableError,
)
from services.rag_pipeline.dsl.errors import PipelineDslDependencyError, PipelineExportError
from services.rag_pipeline.dsl.errors import PipelineNotFoundError as MissingDslPipeline
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.workflows import DraftMissingError


def workflow_errors[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Map use-case failures at the Flask boundary, preserving the editor's documented error codes."""

    @wraps(view)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return view(*args, **kwargs)
        except (MissingPipeline, MissingDslPipeline) as exc:
            raise PipelineNotFoundError() from exc
        except (PipelineDslDependencyError, PipelineExportError) as exc:
            raise InvalidArgumentError(str(exc)) from exc
        except DraftMissingError as exc:
            raise DraftWorkflowNotExist() from exc
        except WorkflowHashNotEqualError as exc:
            raise DraftWorkflowNotSync() from exc
        except DatasetAccessDeniedError as exc:
            raise ForbiddenError(str(exc)) from exc
        except DocumentVectorSpaceLimitExceededError as exc:
            raise ForbiddenError(
                "The capacity of the knowledge storage space has reached the limit of your subscription."
            ) from exc
        except DocumentVectorSpaceUnavailableError as exc:
            raise ServiceUnavailableError(str(exc)) from exc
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


def admit_dsl_import(context: RequestContext, pipeline_id: str | None, template: bool = False) -> str | None:
    """Authorize new DSL imports on the workspace and overwrites on the current dataset binding."""
    if not template and not current_account_with_tenant().account.has_edit_permission:
        raise ForbiddenError()
    if pipeline_id is None:
        enforce_rbac_checks(
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            checks=(RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
        )
        return None
    scope = application_services().knowledge.pipeline.workflows.scope(context, pipeline_id)
    for permission in (RBACPermission.DATASET_EDIT, RBACPermission.DATASET_IMPORT_EXPORT_DSL):
        enforce_rbac_checks(
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            checks=(RBACCheck(permission, DatasetId()),),
            path_args={"dataset_id": scope.dataset_id},
        )
    return scope.dataset_id


def _pipeline_admission(
    permission: RBACPermission,
    roles: frozenset[TenantAccountRole] | None,
    *,
    require_uuid: bool = False,
    require_valid_enterprise_license: bool = False,
):
    """Admit the account, reject malformed DSL identifiers before lookup, then authorize the bound dataset."""
    checks = (RBACCheck(permission, DatasetId()),)

    def decorate[T, **P, R](view: Callable[Concatenate[T, PipelineScope, P], R]):
        @wraps(view)
        def resolve(self: T, context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
            pipeline_id = str(kwargs.pop("pipeline_id"))
            if require_uuid:
                if re.fullmatch(UUIDConverter.regex, pipeline_id) is None:
                    raise PipelineNotFoundError()
                pipeline_id = pipeline_id.lower()
            scope = application_services().knowledge.pipeline.workflows.scope(context, pipeline_id)
            enforce_rbac_checks(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                checks=checks,
                path_args={"dataset_id": scope.dataset_id},
            )
            return view(self, scope, *args, **kwargs)

        # Discovery sees the URL identity. Runtime checks the dataset already resolved for this request.
        setattr(resolve, RBAC_CHECKS_ATTR, (RBACCheck(permission, DatasetByPipeline()),))
        admit = console_account_admission(
            allowed_roles=roles, require_valid_enterprise_license=require_valid_enterprise_license
        )
        return document_errors(admit(resolve), PipelineNotFoundError)

    return decorate


_EDITING_ROLES = frozenset(filter(TenantAccountRole.is_editing_role, TenantAccountRole))
pipeline_export = _pipeline_admission(RBACPermission.DATASET_IMPORT_EXPORT_DSL, _EDITING_ROLES, require_uuid=True)
_DATASET_EDITING_ROLES = frozenset(filter(TenantAccountRole.is_dataset_edit_role, TenantAccountRole))
pipeline_edit = _pipeline_admission(RBACPermission.DATASET_EDIT, _DATASET_EDITING_ROLES)
workspace_template_access = console_account_admission(require_valid_enterprise_license=True)
pipeline_template_release = _pipeline_admission(
    RBACPermission.DATASET_PIPELINE_RELEASE, _DATASET_EDITING_ROLES, require_valid_enterprise_license=True
)
pipeline_dependencies = _pipeline_admission(RBACPermission.DATASET_READONLY, _DATASET_EDITING_ROLES, require_uuid=True)
dsl_import = console_account_admission(allowed_roles=_DATASET_EDITING_ROLES)
dataset_creation = console_account_admission(
    allowed_roles=_DATASET_EDITING_ROLES,
    rbac_checks=(RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    billing_rate_limit="knowledge",
)
pipeline_history = _pipeline_admission(RBACPermission.DATASET_READONLY, None)
dataset_transform = console_account_admission(
    allowed_roles=_DATASET_EDITING_ROLES,
    rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
)
