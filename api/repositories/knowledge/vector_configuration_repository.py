"""Resolve vector backend inputs in the caller's transaction, without external I/O."""

from sqlalchemy.orm import Session

from configs import dify_config
from models.dataset import Dataset
from repositories.knowledge.dataset_read_repository import resolve_dataset_vector_type


def resolve_vector_type_for_tenant(*, tenant_id: str, session: Session) -> str:
    """Resolve the tenant's default backend in the caller's session without external I/O.

    Honor the vector DB whitelist and raise ValueError if no backend is configured.
    The caller retains ownership of the session and transaction on every path.
    """
    return resolve_dataset_vector_type(
        Dataset(tenant_id=tenant_id),
        session=session,
        vector_store=dify_config.VECTOR_STORE,
        whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
    )
