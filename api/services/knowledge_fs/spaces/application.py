"""Use cases of the Agent Knowledge Bases of a workspace."""

import uuid
from http import HTTPStatus

from enums.knowledge_fs import KnowledgeFSControlSpaceVisibility
from machinery.context import RequestContext
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRequestRejectedError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation, KnowledgeFSProductPermission
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant
from services.knowledge_fs.spaces.contracts import (
    InitialSourceImports,
    Space,
    SpaceCreated,
    SpaceCreation,
    SpaceDirectory,
    SpaceFilter,
    SpaceMetadataChange,
    SpaceMetadataGateway,
    SpacePage,
    SpaceProvisioning,
    SpaceRecords,
    SpaceTag,
    SpaceTags,
    SpaceUpdate,
)


class SpacesService:
    def __init__(
        self,
        *,
        directory: SpaceDirectory,
        records: SpaceRecords,
        space_access: SpaceAccess,
        metadata: SpaceMetadataGateway,
        tags: SpaceTags,
        initial_sources: InitialSourceImports,
    ) -> None:
        self._directory = directory
        self._records = records
        self._space_access = space_access
        self._metadata = metadata
        self._tags = tags
        self._initial_sources = initial_sources

    def list_spaces(self, *, context: RequestContext, space_filter: SpaceFilter) -> SpacePage:
        return self._directory.list_spaces(
            workspace_id=context.active_workspace_id, account_id=context.account_id, space_filter=space_filter
        )

    def create_space(self, *, workspace_id: str, account_id: str, creation: SpaceCreation) -> SpaceCreated:
        """Record a knowledge base to provision, and start importing its first source if one is given.

        Takes explicit ids because the dataset upgrade creates knowledge bases outside a request.
        """
        self._directory.require_product_routes(workspace_id=workspace_id)
        if not self._directory.workspace_allows(
            workspace_id=workspace_id, account_id=account_id, permission=KnowledgeFSProductPermission.CREATE
        ):
            raise KnowledgeFSAccessDeniedError("KnowledgeFS space creation is not allowed")
        if creation.visibility is not KnowledgeFSControlSpaceVisibility.ONLY_ME and not (
            self._directory.workspace_allows(
                workspace_id=workspace_id,
                account_id=account_id,
                permission=KnowledgeFSProductPermission.ACCESS_CONFIG,
            )
        ):
            raise KnowledgeFSAccessDeniedError("KnowledgeFS initial access configuration is not allowed")
        idempotency_key = creation.idempotency_key or str(uuid.uuid4())
        operation_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"dify-kfs-provision:{workspace_id}:{account_id}:{idempotency_key}")
        )
        created = self._records.provision(
            SpaceProvisioning(
                workspace_id=workspace_id,
                owner_account_id=account_id,
                operation_id=operation_id,
                idempotency_key=idempotency_key,
                creation=creation,
            )
        )
        if creation.initial_source is not None:
            self._initial_sources.start(
                workspace_id=workspace_id,
                account_id=account_id,
                control_space_id=created.control_space_id,
                operation_id=operation_id,
                initial_source=creation.initial_source,
            )
        return created

    def get_space(self, *, context: RequestContext, control_space_id: str) -> Space:
        return self._directory.get_space(
            workspace_id=context.active_workspace_id, account_id=context.account_id, control_space_id=control_space_id
        )

    def update_space(self, *, context: RequestContext, control_space_id: str, update: SpaceUpdate) -> Space:
        """Change who sees the knowledge base, its KnowledgeFS metadata and its icon background, in that order."""
        workspace_id = context.active_workspace_id
        account_id = context.account_id
        knowledge_space_id = self._directory.authorize(
            workspace_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.EDIT,
        )
        if update.visibility is not None:
            self._records.update_visibility(
                workspace_id=workspace_id,
                account_id=account_id,
                control_space_id=control_space_id,
                visibility=update.visibility,
            )
        change = update.metadata
        if change is not None:
            if knowledge_space_id is None:
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS Space registration is not ready")
            revision = self._update_metadata(
                context=context,
                control_space_id=control_space_id,
                knowledge_space_id=knowledge_space_id,
                change=change,
            )
            self._records.advance_revision(
                workspace_id=workspace_id,
                control_space_id=control_space_id,
                knowledge_space_id=knowledge_space_id,
                revision=revision,
            )
        if update.icon_background is not None:
            self._records.update_icon_background(
                workspace_id=workspace_id,
                account_id=account_id,
                control_space_id=control_space_id,
                icon_background=update.icon_background,
            )
        return self.get_space(context=context, control_space_id=control_space_id)

    def delete_space(self, *, context: RequestContext, control_space_id: str) -> None:
        workspace_id = context.active_workspace_id
        self._directory.authorize(
            workspace_id=workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.DELETE,
        )
        operation_id = str(uuid.uuid4())
        self._records.request_deletion(
            workspace_id=workspace_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            idempotency_key=f"delete:{operation_id}",
        )

    def list_tags(self, *, context: RequestContext, control_space_id: str) -> tuple[SpaceTag, ...]:
        return self._tags.list_tags(
            workspace_id=context.active_workspace_id, account_id=context.account_id, control_space_id=control_space_id
        )

    def replace_tags(
        self, *, workspace_id: str, account_id: str, control_space_id: str, tag_ids: tuple[str, ...]
    ) -> tuple[SpaceTag, ...]:
        """Takes explicit ids because the dataset upgrade copies tags outside a request."""
        return self._tags.replace_tags(
            workspace_id=workspace_id, account_id=account_id, control_space_id=control_space_id, tag_ids=tag_ids
        )

    def _update_metadata(
        self, *, context: RequestContext, control_space_id: str, knowledge_space_id: str, change: SpaceMetadataChange
    ) -> int:
        try:
            return self._metadata.update(grant=self._update_grant(context, control_space_id), change=change)
        except KnowledgeFSProductRequestRejectedError as error:
            if error.status_code != HTTPStatus.CONFLICT:
                raise
            # Dify's revision fell behind KnowledgeFS; catch up from the summary and try once more.
            summary = self.get_space(context=context, control_space_id=control_space_id).technical_summary
            if summary is None or summary.knowledge_space_id != knowledge_space_id or summary.revision < 1:
                raise
            self._records.advance_revision(
                workspace_id=context.active_workspace_id,
                control_space_id=control_space_id,
                knowledge_space_id=knowledge_space_id,
                revision=summary.revision,
            )
            return self._metadata.update(grant=self._update_grant(context, control_space_id), change=change)

    def _update_grant(self, context: RequestContext, control_space_id: str) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=KnowledgeFSOperation.UPDATE_SPACE,
        )
