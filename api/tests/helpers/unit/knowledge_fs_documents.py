"""Documents records as the Documents gateway reads them from KnowledgeFS replies.

Tests that stand in for ``DocumentsService`` answer with these records, so each one is built
from the same JSON KnowledgeFS sends and goes through the gateway's own reading.
"""

from pydantic import JsonValue

from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway
from services.knowledge_fs.documents.contracts import (
    BackgroundTaskPage,
    DeletionJob,
    Document,
    LogicalDocument,
    LogicalDocumentPage,
    MetadataFieldPage,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import space_grant


def _gateway(reply: JsonValue) -> RemoteDocumentsGateway:
    return RemoteDocumentsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: RecordingRemote(reply=reply)))


def logical_document(reply: JsonValue) -> LogicalDocument:
    """The document record read from a ``getLogicalDocument`` reply."""
    grant = space_grant(KnowledgeFSOperation.GET_LOGICAL_DOCUMENT)
    return _gateway(reply).get_logical_document(grant=grant, document_id="document")


def logical_document_page(reply: JsonValue) -> LogicalDocumentPage:
    """The document page record read from a ``listLogicalDocuments`` reply."""
    grant = space_grant(KnowledgeFSOperation.LIST_LOGICAL_DOCUMENTS)
    return _gateway(reply).list_logical_documents(grant=grant, cursor=None, limit=50, query=None, status=None)


def document_asset(reply: JsonValue) -> Document:
    """The document asset record read from a ``getDocument`` reply."""
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT)
    return _gateway(reply).get_document(grant=grant, document_id="document")


def background_task_page(reply: JsonValue) -> BackgroundTaskPage:
    """The background task page record read from a ``listBackgroundTasks`` reply."""
    grant = space_grant(KnowledgeFSOperation.LIST_BACKGROUND_TASKS)
    return _gateway(reply).list_background_tasks(grant=grant, cursor=None, limit=50, task_ids=None)


def deletion_job(reply: JsonValue) -> DeletionJob:
    """The deletion job record read from a ``getDeletionJob`` reply."""
    grant = space_grant(KnowledgeFSOperation.GET_DELETION_JOB)
    return _gateway(reply).get_deletion_job(grant=grant, job_id="job")


def metadata_field_page(reply: JsonValue) -> MetadataFieldPage:
    """The metadata field page record read from a ``listMetadataFields`` reply."""
    grant = space_grant(KnowledgeFSOperation.LIST_METADATA_FIELDS)
    return _gateway(reply).list_metadata_fields(grant=grant, cursor=None, limit=100)
