"""SQLAlchemy repository for atomic workspace member resource ownership transfer."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from models.account import TenantAccountJoin
from models.dataset import (
    ChildChunk,
    Dataset,
    DatasetMetadata,
    DatasetMetadataBinding,
    DatasetPermission,
    Document,
    DocumentPipelineExecutionLog,
    ExternalKnowledgeApis,
    ExternalKnowledgeBindings,
    Pipeline,
    PipelineCustomizedTemplate,
)
from models.model import (
    App,
    AppModelConfig,
    Conversation,
    DatasetRetrieverResource,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageFile,
    Site,
    Tag,
    TagBinding,
    UploadFile,
)
from models.provider import ProviderOrder
from models.tools import (
    ApiToolProvider,
    BuiltinToolProvider,
    DeprecatedPublishedAppTool,
    MCPToolProvider,
    ToolConversationVariables,
    ToolFile,
    ToolModelInvoke,
    WorkflowToolProvider,
)
from models.trigger import TriggerSubscription, WorkflowTriggerLog, WorkflowWebhookTrigger
from models.web import PinnedConversation, SavedMessage
from models.workflow import Workflow, WorkflowNodeExecutionModel, WorkflowRun
from services.workspace.inner_command_service import (
    InnerMemberResourceTransferResult,
    InnerWorkspaceMemberNotFoundError,
)


def _rowcount(result: Any) -> int:
    if isinstance(result, CursorResult):
        return max(int(result.rowcount or 0), 0)
    return 0


def _reassign_column(
    session: Session,
    model: type[Any],
    scope: ColumnElement[bool],
    column: Any,
    member_id: str,
    target_id: str,
    *,
    extra_filter: ColumnElement[bool] | None = None,
) -> int:
    predicates: list[ColumnElement[bool]] = [scope, column == member_id]
    if extra_filter is not None:
        predicates.append(extra_filter)
    result = session.execute(update(model).where(*predicates).values({column.key: target_id}))
    return _rowcount(result)


class WorkspaceResourceTransferRepository:
    """SQLAlchemy implementation of ``InnerWorkspaceResourceTransferRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def transfer_member_resources(
        self,
        *,
        workspace_id: str,
        member_account_id: str,
        target_account_id: str | None = None,
    ) -> InnerMemberResourceTransferResult:
        """Atomically reassign all workspace-scoped resources from ``member_account_id`` to target.

        Preconditions:
            ``workspace_id`` has an owner when ``target_account_id`` is omitted.
        Postconditions:
            Reassigns ownership columns across all workspace-scoped resource tables and deletes
            ``dataset_permissions`` for ``member_account_id`` in a single transaction.
        """
        account_role = CreatorUserRole.ACCOUNT.value
        with self._session_factory.begin() as session:
            resolved_target = target_account_id
            if resolved_target is None:
                owner_join = session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == workspace_id,
                        TenantAccountJoin.role == TenantAccountRole.OWNER,
                    )
                )
                if owner_join is None:
                    raise InnerWorkspaceMemberNotFoundError("workspace owner not found")
                resolved_target = owner_join.account_id

            if resolved_target == member_account_id:
                return InnerMemberResourceTransferResult(
                    workspace_id=workspace_id,
                    member_account_id=member_account_id,
                    target_account_id=resolved_target,
                    updated_rows=0,
                    deleted_permissions=0,
                )

            updated = 0

            # 1. Direct tenant_id-scoped tables
            tenant_specs: tuple[tuple[type[Any], tuple[Any, ...], ColumnElement[bool] | None], ...] = (
                (App, (App.created_by, App.updated_by, App.maintainer), None),
                (Dataset, (Dataset.created_by, Dataset.updated_by, Dataset.maintainer), None),
                (Document, (Document.created_by, Document.paused_by, Document.disabled_by, Document.archived_by), None),
                (Workflow, (Workflow.created_by, Workflow.updated_by), None),
                (Pipeline, (Pipeline.created_by, Pipeline.updated_by), None),
                (BuiltinToolProvider, (BuiltinToolProvider.user_id,), None),
                (WorkflowRun, (WorkflowRun.created_by,), WorkflowRun.created_by_role == account_role),
                (
                    WorkflowNodeExecutionModel,
                    (WorkflowNodeExecutionModel.created_by,),
                    WorkflowNodeExecutionModel.created_by_role == account_role,
                ),
                (WorkflowWebhookTrigger, (WorkflowWebhookTrigger.created_by,), None),
                (
                    WorkflowTriggerLog,
                    (WorkflowTriggerLog.created_by,),
                    WorkflowTriggerLog.created_by_role == account_role,
                ),
                (ChildChunk, (ChildChunk.created_by, ChildChunk.updated_by), None),
                (DatasetMetadata, (DatasetMetadata.created_by, DatasetMetadata.updated_by), None),
                (DatasetMetadataBinding, (DatasetMetadataBinding.created_by,), None),
                (ExternalKnowledgeApis, (ExternalKnowledgeApis.created_by, ExternalKnowledgeApis.updated_by), None),
                (ExternalKnowledgeBindings, (ExternalKnowledgeBindings.created_by,), None),
                (
                    PipelineCustomizedTemplate,
                    (PipelineCustomizedTemplate.created_by, PipelineCustomizedTemplate.updated_by),
                    None,
                ),
                (ApiToolProvider, (ApiToolProvider.user_id,), None),
                (WorkflowToolProvider, (WorkflowToolProvider.user_id,), None),
                (MCPToolProvider, (MCPToolProvider.user_id,), None),
                (TriggerSubscription, (TriggerSubscription.user_id,), None),
                (UploadFile, (UploadFile.created_by,), UploadFile.created_by_role == account_role),
                (Tag, (Tag.created_by,), None),
                (TagBinding, (TagBinding.created_by,), None),
                (ToolModelInvoke, (ToolModelInvoke.user_id,), None),
                (ToolConversationVariables, (ToolConversationVariables.user_id,), None),
                (ToolFile, (ToolFile.user_id,), None),
                (ProviderOrder, (ProviderOrder.account_id,), None),
            )
            for model, columns, extra in tenant_specs:
                scope = model.tenant_id == workspace_id
                for col in columns:
                    updated += _reassign_column(
                        session, model, scope, col, member_account_id, resolved_target, extra_filter=extra
                    )

            # 2. Delete dataset_permissions for the removed member in this workspace
            deleted_permissions = _rowcount(
                session.execute(
                    delete(DatasetPermission).where(
                        DatasetPermission.tenant_id == workspace_id,
                        DatasetPermission.account_id == member_account_id,
                    )
                )
            )

            # 3. Document-scoped tables
            doc_ids_subq = select(Document.id).where(Document.tenant_id == workspace_id)
            updated += _reassign_column(
                session,
                DocumentPipelineExecutionLog,
                DocumentPipelineExecutionLog.document_id.in_(doc_ids_subq),
                DocumentPipelineExecutionLog.created_by,
                member_account_id,
                resolved_target,
            )

            # 4. App-scoped tables
            app_ids_subq = select(App.id).where(App.tenant_id == workspace_id)
            app_specs: tuple[tuple[type[Any], Any, tuple[Any, ...], ColumnElement[bool] | None], ...] = (
                (AppModelConfig, AppModelConfig.app_id, (AppModelConfig.created_by, AppModelConfig.updated_by), None),
                (Site, Site.app_id, (Site.created_by, Site.updated_by), None),
                (Conversation, Conversation.app_id, (Conversation.from_account_id,), None),
                (Message, Message.app_id, (Message.from_account_id,), None),
                (MessageAnnotation, MessageAnnotation.app_id, (MessageAnnotation.account_id,), None),
                (
                    SavedMessage,
                    SavedMessage.app_id,
                    (SavedMessage.created_by,),
                    SavedMessage.created_by_role == account_role,
                ),
                (
                    PinnedConversation,
                    PinnedConversation.app_id,
                    (PinnedConversation.created_by,),
                    PinnedConversation.created_by_role == account_role,
                ),
                (
                    DeprecatedPublishedAppTool,
                    DeprecatedPublishedAppTool.app_id,
                    (DeprecatedPublishedAppTool.user_id,),
                    None,
                ),
            )
            for model, app_col, columns, extra in app_specs:
                scope = app_col.in_(app_ids_subq)
                for col in columns:
                    updated += _reassign_column(
                        session, model, scope, col, member_account_id, resolved_target, extra_filter=extra
                    )

            # 5. Message-scoped tables
            msg_ids_subq = select(Message.id).where(Message.app_id.in_(app_ids_subq))
            msg_specs: tuple[tuple[type[Any], Any, Any, ColumnElement[bool] | None], ...] = (
                (
                    MessageFile,
                    MessageFile.message_id,
                    MessageFile.created_by,
                    MessageFile.created_by_role == account_role,
                ),
                (
                    MessageAgentThought,
                    MessageAgentThought.message_id,
                    MessageAgentThought.created_by,
                    MessageAgentThought.created_by_role == account_role,
                ),
                (
                    DatasetRetrieverResource,
                    DatasetRetrieverResource.message_id,
                    DatasetRetrieverResource.created_by,
                    None,
                ),
            )
            for model, msg_col, col, extra in msg_specs:
                updated += _reassign_column(
                    session,
                    model,
                    msg_col.in_(msg_ids_subq),
                    col,
                    member_account_id,
                    resolved_target,
                    extra_filter=extra,
                )

            return InnerMemberResourceTransferResult(
                workspace_id=workspace_id,
                member_account_id=member_account_id,
                target_account_id=resolved_target,
                updated_rows=updated,
                deleted_permissions=deleted_permissions,
            )
