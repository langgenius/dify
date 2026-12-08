"""Request mappings shared by the source import and source edit routes.

Both route modules take the same sync policy and provider item payloads; converting them here keeps
the import and reselect field mappings aligned while each route keeps its own use case.
"""

from collections.abc import Iterable

from enums.knowledge_fs import KnowledgeFSSyncPolicyMode
from services.knowledge_fs.product_dto import (
    KnowledgeFSOnlineDocumentWorkflowImportItemPayload,
    KnowledgeFSOnlineDriveWorkflowImportItemPayload,
    KnowledgeFSSyncPolicyFields,
)
from services.knowledge_fs.sources.contracts import OnlineDocumentItem, OnlineDriveItem, SyncPolicySetting


def sync_policy_setting(payload: KnowledgeFSSyncPolicyFields) -> SyncPolicySetting:
    """The sync policy a validated payload asks for."""
    return SyncPolicySetting(
        mode=KnowledgeFSSyncPolicyMode(payload.mode),
        enabled=payload.enabled,
        custom_interval_seconds=payload.custom_interval_seconds,
    )


def online_document_items(
    items: Iterable[KnowledgeFSOnlineDocumentWorkflowImportItemPayload],
) -> tuple[OnlineDocumentItem, ...]:
    """The online-document pages a validated payload selects, in order."""
    return tuple(
        OnlineDocumentItem(
            provider_item_id=item.provider_item_id,
            page_id=item.page_id,
            workspace_id=item.workspace_id,
            type=item.type,
            name=item.name,
            etag=item.etag,
            last_edited_time=item.last_edited_time,
        )
        for item in items
    )


def online_drive_items(items: Iterable[KnowledgeFSOnlineDriveWorkflowImportItemPayload]) -> tuple[OnlineDriveItem, ...]:
    """The online-drive files a validated payload selects, in order."""
    return tuple(
        OnlineDriveItem(
            provider_item_id=item.provider_item_id,
            id=item.id,
            name=item.name,
            bucket=item.bucket,
            etag=item.etag,
            mime_type=item.mime_type,
        )
        for item in items
    )
