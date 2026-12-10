"""Sources use cases: authorize each operation on the knowledge base, then forward it.

Every method takes the caller's ``RequestContext`` and the control space the knowledge base is
reached through. A refused authorization raises the shared space access errors before anything
is forwarded; KnowledgeFS refusals and unreadable replies raise the shared KnowledgeFS errors.
"""

from dataclasses import replace

from domain.knowledge_fs.source_edit import (
    PROVIDER_SELECTION_KEY,
    ContentEdit,
    KnowledgeFSSourceSelectionKind,
    SourceContent,
    edit_changes_content,
    selects_other_kind,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus
from machinery.context import RequestContext
from services.knowledge_fs.documents.contracts import DeletionAccepted, KnowledgeFSDeletionMode
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.sources.contracts import (
    ContentReselection,
    CredentialTest,
    ImportedSourceUpdate,
    NewSource,
    NewSourceConnection,
    Source,
    SourceConnection,
    SourceConnectionPage,
    SourceEdit,
    SourcePage,
    SourceProviders,
    SourceReimports,
    SourcesGateway,
    SourceSyncPolicy,
    SourceUpdate,
    SourceWorkflow,
    SyncPolicyChange,
    SyncPolicyRevisions,
)
from services.knowledge_fs.sources.errors import SourceSelectionKindChangedError
from services.knowledge_fs.space_access.contracts import SpaceAccess, authorize_request


class SourcesService:
    def __init__(
        self,
        *,
        space_access: SpaceAccess,
        gateway: SourcesGateway,
        policy_revisions: SyncPolicyRevisions,
        reimports: SourceReimports,
    ) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._policy_revisions = policy_revisions
        self._reimports = reimports

    def list_source_providers(self, *, context: RequestContext, control_space_id: str) -> SourceProviders:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_PROVIDERS
        )
        return self._gateway.list_source_providers(grant=grant)

    def list_source_connections(
        self, *, context: RequestContext, control_space_id: str, cursor: str | None, limit: int
    ) -> SourceConnectionPage:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_SOURCE_CONNECTIONS
        )
        return self._gateway.list_source_connections(grant=grant, cursor=cursor, limit=limit)

    def create_source_connection(
        self, *, context: RequestContext, control_space_id: str, connection: NewSourceConnection
    ) -> SourceConnection:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.CREATE_SOURCE_CONNECTION
        )
        return self._gateway.create_source_connection(grant=grant, connection=connection)

    def refresh_source_connection(
        self, *, context: RequestContext, control_space_id: str, connection_id: str, expected_version: int
    ) -> SourceConnection:
        """Have KnowledgeFS renew the connection's credentials; refused once it moved past ``expected_version``."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.REFRESH_SOURCE_CONNECTION
        )
        return self._gateway.refresh_source_connection(
            grant=grant, connection_id=connection_id, expected_version=expected_version
        )

    def list_sources(
        self, *, context: RequestContext, control_space_id: str, cursor: str | None, limit: int
    ) -> SourcePage:
        grant = authorize_request(self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_SOURCES)
        return self._gateway.list_sources(grant=grant, cursor=cursor, limit=limit)

    def create_source(self, *, context: RequestContext, control_space_id: str, source: NewSource) -> Source:
        grant = authorize_request(self._space_access, context, control_space_id, KnowledgeFSOperation.CREATE_SOURCE)
        return self._gateway.create_source(grant=grant, source=source)

    def get_source(self, *, context: RequestContext, control_space_id: str, source_id: str) -> Source:
        return self._read_source(context, control_space_id, source_id)

    def edit_source(
        self, *, context: RequestContext, control_space_id: str, source_id: str, edit: SourceEdit
    ) -> Source:
        """Apply the edit, starting a new import when it changes what the source imports.

        An edit that selects content or a sync policy reads the source first. When the selected
        content differs from what the source imports, the source is disabled and the new import
        carries the rest of the edit; the returned source, read again afterwards, carries that
        import in ``sync_workflow``. Otherwise one update applies the edit, together with the sync
        policy when one was given (expected at its current revision, or at ``0`` when the source
        has none yet).

        Raises ``SourceSelectionKindChangedError`` when the edit selects another kind of content
        than the source imports; nothing is changed then.
        """
        content = edit.content
        current = (
            self._read_source(context, control_space_id, source_id)
            if content is not None or edit.sync_policy is not None
            else None
        )
        if current is not None and content is not None:
            current_content = SourceContent(
                type=current.type, status=current.status, uri=current.uri, metadata=current.metadata
            )
            if selects_other_kind(current_content, content.selection.content):
                raise SourceSelectionKindChangedError()
            content_edit = ContentEdit(
                selection=content.selection.content,
                uri=edit.uri,
                provider_parameters=edit.provider_parameters,
                metadata=edit.metadata,
            )
            if edit_changes_content(current_content, content_edit):
                return self._reimport(context, control_space_id, source_id, edit, current, content)
        desired_policy = content.sync_policy if content is not None else edit.sync_policy
        expected_policy_revision: int | None = None
        if desired_policy is not None:
            policy_grant = authorize_request(
                self._space_access,
                context,
                control_space_id,
                KnowledgeFSOperation.GET_SOURCE_SYNC_POLICY,
                resource_id=source_id,
            )
            expected_policy_revision = self._policy_revisions.current(grant=policy_grant, source_id=source_id)
        update = SourceUpdate(
            expected_version=edit.expected_version or (current.version if current is not None else None),
            metadata=edit.metadata,
            name=edit.name,
            provider_parameters=edit.provider_parameters,
            sync_after_update=edit.sync_after_update,
            sync_policy=desired_policy,
            status=edit.status,
            uri=edit.uri,
            expected_policy_revision=expected_policy_revision,
        )
        return self._update(context, control_space_id, source_id, update)

    def delete_source(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        expected_revision: int,
        documents: KnowledgeFSDeletionMode,
        idempotency_key: str,
    ) -> DeletionAccepted:
        """Start the durable deletion of the source, deleting or keeping its documents as ``documents`` says."""
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.DELETE_SOURCE, resource_id=source_id
        )
        return self._gateway.delete_source(
            grant=grant,
            source_id=source_id,
            expected_revision=expected_revision,
            documents=documents,
            idempotency_key=idempotency_key,
        )

    def test_source(self, *, context: RequestContext, control_space_id: str, source_id: str) -> CredentialTest:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.TEST_SOURCE, resource_id=source_id
        )
        return self._gateway.test_source(grant=grant, source_id=source_id)

    def sync_source(
        self, *, context: RequestContext, control_space_id: str, source_id: str, idempotency_key: str
    ) -> SourceWorkflow:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.SYNC_SOURCE, resource_id=source_id
        )
        return self._gateway.sync_source(grant=grant, source_id=source_id, idempotency_key=idempotency_key)

    def get_sync_policy(self, *, context: RequestContext, control_space_id: str, source_id: str) -> SourceSyncPolicy:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_SOURCE_SYNC_POLICY,
            resource_id=source_id,
        )
        return self._gateway.get_sync_policy(grant=grant, source_id=source_id)

    def update_sync_policy(
        self, *, context: RequestContext, control_space_id: str, source_id: str, change: SyncPolicyChange
    ) -> SourceSyncPolicy:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.UPDATE_SOURCE_SYNC_POLICY,
            resource_id=source_id,
        )
        return self._gateway.update_sync_policy(grant=grant, source_id=source_id, change=change)

    def _reimport(
        self,
        context: RequestContext,
        control_space_id: str,
        source_id: str,
        edit: SourceEdit,
        current: Source,
        content: ContentReselection,
    ) -> Source:
        """Disable the source and import ``content`` into it with the rest of the edit, then read it again."""
        metadata = edit.metadata
        if content.selection.content.kind is not KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL:
            # The provider selection is recorded again once the new import finishes.
            metadata = {**(metadata or {}), PROVIDER_SELECTION_KEY: None}
        expected_version = edit.expected_version or current.version
        workflow = self._reimports.start(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            content=content,
            source_update=ImportedSourceUpdate(
                expected_version=expected_version,
                metadata=metadata,
                name=edit.name,
                provider_parameters=edit.provider_parameters,
                status=KnowledgeFSSourceStatus.DISABLED,
                uri=edit.uri,
            ),
            idempotency_key=f"source-edit:{source_id}:{expected_version}",
        )
        return replace(self._read_source(context, control_space_id, source_id), sync_workflow=workflow)

    def _update(self, context: RequestContext, control_space_id: str, source_id: str, update: SourceUpdate) -> Source:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.UPDATE_SOURCE, resource_id=source_id
        )
        return self._gateway.update_source(grant=grant, source_id=source_id, update=update)

    def _read_source(self, context: RequestContext, control_space_id: str, source_id: str) -> Source:
        grant = authorize_request(
            self._space_access, context, control_space_id, KnowledgeFSOperation.GET_SOURCE, resource_id=source_id
        )
        return self._gateway.get_source(grant=grant, source_id=source_id)
