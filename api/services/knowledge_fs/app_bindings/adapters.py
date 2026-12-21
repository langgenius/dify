"""App bindings kept by Dify's app binding management service."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Protocol

from pydantic import ValidationError

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType
from services.knowledge_fs.app_bindings.contracts import AppBinding
from services.knowledge_fs.app_bindings.errors import AppBindingRequestInvalidError
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSAppBindingManagementError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import KnowledgeFSAppBindingListResponse, KnowledgeFSAppBindingResponse
from services.knowledge_fs.retrieval_contracts import KnowledgeFSAppBindingPayload
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError


class _BindingManagement(Protocol):
    def list(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSAppBindingListResponse: ...

    def upsert(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSAppBindingPayload
    ) -> KnowledgeFSAppBindingResponse: ...

    def revoke(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None: ...


class ManagedAppBindings:
    def __init__(self, *, load_management: Callable[[], _BindingManagement]) -> None:
        self._load_management = load_management

    def list_bindings(self, *, workspace_id: str, account_id: str, control_space_id: str) -> tuple[AppBinding, ...]:
        with _binding_errors():
            listing = self._load_management().list(
                tenant_id=workspace_id, actor_account_id=account_id, control_space_id=control_space_id
            )
        return tuple(_binding(item) for item in listing.data)

    def enable(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> AppBinding:
        with _binding_errors():
            binding = self._load_management().upsert(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                payload=KnowledgeFSAppBindingPayload(app_id=app_id, caller_kind=caller_kind),
            )
        return _binding(binding)

    def revoke(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None:
        with _binding_errors():
            self._load_management().revoke(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                app_id=app_id,
                caller_kind=caller_kind,
            )


def _binding(binding: KnowledgeFSAppBindingResponse) -> AppBinding:
    return AppBinding(
        id=binding.id,
        app_id=binding.app_id,
        caller_kind=binding.caller_kind,
        status=binding.status,
        revision=binding.revision,
    )


@contextmanager
def _binding_errors() -> Generator[None]:
    """Translate what the binding records refuse with, as the console did for these routes."""
    try:
        yield
    except KnowledgeFSProductNotFoundError as error:
        raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
    except PermissionError as error:
        raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
    except (KnowledgeFSAppBindingManagementError, KnowledgeFSControlPlaneInvariantError, ValidationError) as error:
        raise AppBindingRequestInvalidError(str(error)) from error
