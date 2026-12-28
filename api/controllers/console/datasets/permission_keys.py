"""RBAC capability fields included in Console dataset responses."""

from extensions.ext_application_services import application_services
from machinery.context import RequestContext


def get_dataset_permission_keys(context: RequestContext, dataset_id: str) -> list[str]:
    return application_services().rbac.members.dataset_permission_keys(context, dataset_id)
