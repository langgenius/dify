"""Every product operation Dify may ask KnowledgeFS for, with its transport contract.

This module only describes operations. Whether the deployment's Capability registry can
actually run one is answered by ``services.knowledge_fs.product_operations``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from http import HTTPMethod
from types import MappingProxyType
from typing import Final, NamedTuple

from core.rbac.entities import RBACPermission


class KnowledgeFSProductPermission(StrEnum):
    """Product-level capability of a caller on one Agent Knowledge Base.

    These values are what the console returns as ``permission_keys`` so the web can gate
    its UI. Enterprise RBAC is not evaluated in this vocabulary: Agent Knowledge Bases reuse
    the Classic Knowledge Base (``dataset_*``) permission points, and each capability is
    granted when the caller holds the dataset permission it maps to (see
    :data:`RBAC_PERMISSION_BY_PRODUCT_PERMISSION`).
    """

    READ = "knowledge_space_read"
    CREATE = "knowledge_space_create"
    EDIT = "knowledge_space_edit"
    DELETE = "knowledge_space_delete"
    ACCESS_CONFIG = "knowledge_space_access_config"
    DOCUMENT_WRITE = "knowledge_space_document_write"
    QUERY = "knowledge_space_query"


# Legacy knowledge base permission point that grants each KnowledgeFS capability. This is
# the same mapping the legacy dataset console applies: reads need ``dataset_readonly``,
# every content or settings write needs ``dataset_edit``, and retrieval tests need
# ``dataset_retrieval_recall``. The enterprise RBAC service answers KnowledgeFS lookups in
# this vocabulary, so a workspace role configured for knowledge bases applies to spaces.
RBAC_PERMISSION_BY_PRODUCT_PERMISSION: Final[Mapping[KnowledgeFSProductPermission, RBACPermission]] = MappingProxyType(
    {
        KnowledgeFSProductPermission.READ: RBACPermission.DATASET_READONLY,
        KnowledgeFSProductPermission.CREATE: RBACPermission.DATASET_CREATE_AND_MANAGEMENT,
        KnowledgeFSProductPermission.EDIT: RBACPermission.DATASET_EDIT,
        KnowledgeFSProductPermission.DELETE: RBACPermission.DATASET_DELETE,
        KnowledgeFSProductPermission.ACCESS_CONFIG: RBACPermission.DATASET_ACCESS_CONFIG,
        KnowledgeFSProductPermission.DOCUMENT_WRITE: RBACPermission.DATASET_EDIT,
        KnowledgeFSProductPermission.QUERY: RBACPermission.DATASET_RETRIEVAL_RECALL,
    }
)

# Every dataset permission point KnowledgeFS consults, in a stable order (no duplicates).
KNOWLEDGE_FS_RBAC_PERMISSION_KEYS: Final[tuple[str, ...]] = tuple(
    dict.fromkeys(permission.value for permission in RBAC_PERMISSION_BY_PRODUCT_PERMISSION.values())
)


def product_permissions_from_rbac_keys(permission_keys: Iterable[str]) -> frozenset[KnowledgeFSProductPermission]:
    """Translate enterprise permission keys into the KnowledgeFS capabilities they grant.

    Accepts the ``dataset_*`` vocabulary the enterprise service now returns and, for the
    transition window, the historical ``knowledge_space_*`` keys. Unknown keys are ignored.
    """
    keys = frozenset(str(key) for key in permission_keys)
    return frozenset(
        permission
        for permission, rbac_permission in RBAC_PERMISSION_BY_PRODUCT_PERMISSION.items()
        if rbac_permission.value in keys or permission.value in keys
    )


class KnowledgeFSTransport(StrEnum):
    """How Dify carries one operation's request and reply."""

    BINARY = "binary"
    JSON = "json"
    MULTIPART = "multipart"
    SSE = "sse"
    UNAVAILABLE = "unavailable"


class KnowledgeFSResourceKind(StrEnum):
    """The resource a capability for the operation is bound to."""

    DOCUMENT = "document"
    JOB = "job"
    KNOWLEDGE_SPACE = "knowledge_space"
    NAMESPACE = "namespace"
    QUERY = "query"
    RESEARCH_TASK = "research_task"
    SOURCE = "source"
    UPLOAD_SESSION = "upload_session"


class KnowledgeFSStreamKind(StrEnum):
    BINARY = "binary"
    BUFFERED_MULTIPART = "buffered-multipart"
    JSON = "json"
    SSE = "sse"


class KnowledgeFSProductOperation(NamedTuple):
    method: HTTPMethod
    capability_operation_id: str | None
    permission: KnowledgeFSProductPermission
    kfs_path: str | None
    transport: KnowledgeFSTransport
    resource_resolver: KnowledgeFSResourceKind
    rbac_permission: RBACPermission
    max_request_bytes: int
    max_response_bytes: int
    stream_kind: KnowledgeFSStreamKind


def _operation(
    method: HTTPMethod,
    capability_operation_id: str | None,
    permission: KnowledgeFSProductPermission,
    kfs_path: str | None,
    transport: KnowledgeFSTransport,
    *,
    resource_resolver: KnowledgeFSResourceKind,
    max_request_bytes: int,
    max_response_bytes: int,
    stream_kind: KnowledgeFSStreamKind,
) -> KnowledgeFSProductOperation:
    return KnowledgeFSProductOperation(
        method=method,
        capability_operation_id=capability_operation_id,
        permission=permission,
        kfs_path=kfs_path,
        transport=transport,
        resource_resolver=resource_resolver,
        rbac_permission=RBAC_PERMISSION_BY_PRODUCT_PERMISSION[permission],
        max_request_bytes=max_request_bytes,
        max_response_bytes=max_response_bytes,
        stream_kind=stream_kind,
    )


class KnowledgeFSOperation(StrEnum):
    """Every product operation Dify may ask KnowledgeFS for, with its transport contract on the member."""

    spec: KnowledgeFSProductOperation

    def __new__(cls, value: str, spec: KnowledgeFSProductOperation) -> KnowledgeFSOperation:
        member = str.__new__(cls, value)
        member._value_ = value
        member.spec = spec
        return member

    BATCH_SPACE_SUMMARIES = (
        "batchSpaceSummaries",
        _operation(
            HTTPMethod.POST,
            "batchKnowledgeSpaceProductSummaries",
            KnowledgeFSProductPermission.READ,
            "/internal/knowledge-spaces/product-summaries/batch",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.NAMESPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_TIDY_SETTINGS = (
        "getTidySettings",
        _operation(
            HTTPMethod.GET,
            "getTidySettings",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/tidy/settings",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_TIDY_SETTINGS = (
        "updateTidySettings",
        _operation(
            HTTPMethod.PATCH,
            "updateTidySettings",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/tidy/settings",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TIDY_FINDINGS = (
        "listTidyFindings",
        _operation(
            HTTPMethod.GET,
            "listTidyFindings",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/tidy/findings",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_TIDY_SUMMARY = (
        "getTidySummary",
        _operation(
            HTTPMethod.GET,
            "getTidySummary",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/tidy/summary",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TIDY_SCANS = (
        "listTidyScans",
        _operation(
            HTTPMethod.GET,
            "listTidyScans",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/tidy/scans",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    ACT_ON_TIDY_FINDING = (
        "actOnTidyFinding",
        _operation(
            HTTPMethod.POST,
            "actOnTidyFinding",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/tidy/findings/{findingId}/actions",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RETRY_TIDY_SCANS = (
        "retryTidyScans",
        _operation(
            HTTPMethod.POST,
            "retryTidyScans",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/tidy/retry",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16384,
            max_response_bytes=1048576,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_SPACE = (
        "getSpace",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpace",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_KNOWLEDGE_FS = (
        "listKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/ls",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    TREE_KNOWLEDGE_FS = (
        "treeKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "treeKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/tree",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GREP_KNOWLEDGE_FS = (
        "grepKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "grepKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/grep",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    FIND_KNOWLEDGE_FS = (
        "findKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "findKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/find",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DIFF_KNOWLEDGE_FS = (
        "diffKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "diffKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/diff",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CAT_KNOWLEDGE_FS = (
        "catKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "catKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/cat",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    STAT_KNOWLEDGE_FS = (
        "statKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "statKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/stat",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    OPEN_NODE_KNOWLEDGE_FS = (
        "openNodeKnowledgeFs",
        _operation(
            HTTPMethod.GET,
            "openNodeKnowledgeFs",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/fs/open_node",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DOCUMENT_MULTIMODAL_ASSET = (
        "getDocumentMultimodalAsset",
        _operation(
            HTTPMethod.GET,
            "getDocumentMultimodalAsset",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/multimodal/{itemId}/asset",
            KnowledgeFSTransport.BINARY,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.BINARY,
        ),
    )
    UPDATE_SPACE = (
        "updateSpace",
        _operation(
            HTTPMethod.PATCH,
            "updateKnowledgeSpace",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=32 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_SETTINGS = (
        "getSettings",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceProductSettings",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/product-settings",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_OVERVIEW_STATS = (
        "getOverviewStats",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceOverviewStats",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/stats",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_OVERVIEW_QUERY_OUTCOMES = (
        "getOverviewQueryOutcomes",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceOverviewQueryOutcomes",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/query-outcomes",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_OVERVIEW_INVENTORY = (
        "getOverviewInventory",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceOverviewInventory",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/inventory",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_OVERVIEW_ATTENTION = (
        "listOverviewAttention",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceOverviewAttention",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/attention",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_OVERVIEW_ACTIVITY = (
        "listOverviewActivity",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceOverviewActivity",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/activity",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_OVERVIEW_HEALTH = (
        "getOverviewHealth",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceProductHealth",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/overview/health",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_SETTINGS = (
        "updateSettings",
        _operation(
            HTTPMethod.PATCH,
            "updateKnowledgeSpaceProductSettings",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/product-settings",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_EMBEDDING_PROFILE = (
        "updateEmbeddingProfile",
        _operation(
            HTTPMethod.PUT,
            "updateKnowledgeSpaceEmbeddingProfile",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/embedding-profile",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=32 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_RETRIEVAL_PROFILE = (
        "updateRetrievalProfile",
        _operation(
            HTTPMethod.PUT,
            "updateKnowledgeSpaceRetrievalProfile",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/retrieval-profile",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_PROFILE_MIGRATION = (
        "getProfileMigration",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceProfileMigration",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/profile-migrations/{migrationId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_METADATA_FIELDS = (
        "listMetadataFields",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceMetadataFields",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/metadata-fields",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_METADATA_FIELD = (
        "createMetadataField",
        _operation(
            HTTPMethod.POST,
            "createKnowledgeSpaceMetadataField",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/metadata-fields",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_METADATA_FIELD = (
        "updateMetadataField",
        _operation(
            HTTPMethod.PATCH,
            "updateKnowledgeSpaceMetadataField",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/metadata-fields/{fieldId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DELETE_METADATA_FIELD = (
        "deleteMetadataField",
        _operation(
            HTTPMethod.DELETE,
            "deleteKnowledgeSpaceMetadataField",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/metadata-fields/{fieldId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RESUME_RESEARCH_TASK = (
        "resumeResearchTask",
        _operation(
            HTTPMethod.POST,
            "resumeResearchTask",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks/{id}/resume",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.RESEARCH_TASK,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCE_WORKFLOWS = (
        "listSourceWorkflows",
        _operation(
            HTTPMethod.GET,
            "listSourceWorkflows",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/source-workflows",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DELETION_JOB = (
        "getDeletionJob",
        _operation(
            HTTPMethod.GET,
            "getDurableDeletionJob",
            KnowledgeFSProductPermission.READ,
            "/deletion-jobs/{jobId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RETRY_DELETION_JOB = (
        "retryDeletionJob",
        _operation(
            HTTPMethod.POST,
            "retryDurableDeletionJob",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/deletion-jobs/{jobId}/retry",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DELETION_BATCH = (
        "getDeletionBatch",
        _operation(
            HTTPMethod.GET,
            "getDurableDeletionBatch",
            KnowledgeFSProductPermission.READ,
            "/deletion-batches/{batchId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_DOCUMENT_PROCESSING_TASKS = (
        "listDocumentProcessingTasks",
        _operation(
            HTTPMethod.GET,
            "listDocumentProcessingTasks",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/processing-tasks",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DOCUMENT_PROCESSING_TASK = (
        "getDocumentProcessingTask",
        _operation(
            HTTPMethod.GET,
            "getDocumentProcessingTask",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/processing-tasks/{taskId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_DOCUMENTS = (
        "listDocuments",
        _operation(
            HTTPMethod.GET,
            "listDocuments",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_LOGICAL_DOCUMENTS = (
        "listLogicalDocuments",
        _operation(
            HTTPMethod.GET,
            "listLogicalDocuments",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/logical-documents",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RESOLVE_DOCUMENT_REFERENCE = (
        "resolveDocumentReference",
        _operation(
            HTTPMethod.GET,
            "resolveDocumentReference",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/document-references/resolve",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_LOGICAL_DOCUMENT = (
        "getLogicalDocument",
        _operation(
            HTTPMethod.GET,
            "getLogicalDocument",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/logical-documents/{documentId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_LOGICAL_DOCUMENT_AVAILABILITY = (
        "updateLogicalDocumentAvailability",
        _operation(
            HTTPMethod.PATCH,
            "patchLogicalDocumentAvailability",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/logical-documents/{documentId}/availability",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    BULK_UPDATE_LOGICAL_DOCUMENT_AVAILABILITY = (
        "bulkUpdateLogicalDocumentAvailability",
        _operation(
            HTTPMethod.PATCH,
            "bulkPatchLogicalDocumentAvailability",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/logical-documents/bulk/availability",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=256 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DELETE_LOGICAL_DOCUMENT = (
        "deleteLogicalDocument",
        _operation(
            HTTPMethod.DELETE,
            "requestLogicalDocumentDeletion",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/logical-documents/{documentId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    BULK_DELETE_LOGICAL_DOCUMENTS = (
        "bulkDeleteLogicalDocuments",
        _operation(
            HTTPMethod.DELETE,
            "requestBulkLogicalDocumentDeletion",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/logical-documents/bulk",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=256 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_DOCUMENT = (
        "createDocument",
        _operation(
            HTTPMethod.POST,
            "uploadDocument",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/documents",
            KnowledgeFSTransport.MULTIPART,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=15 * 1024 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.BUFFERED_MULTIPART,
        ),
    )
    GET_DOCUMENT = (
        "getDocument",
        _operation(
            HTTPMethod.GET,
            "getDocument",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DOCUMENT_OUTLINE = (
        "getDocumentOutline",
        _operation(
            HTTPMethod.GET,
            "getDocumentOutline",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/outline",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DOCUMENT_MULTIMODAL_MANIFEST = (
        "getDocumentMultimodalManifest",
        _operation(
            HTTPMethod.GET,
            "getDocumentMultimodalManifest",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/multimodal",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_DOCUMENT_REVISIONS = (
        "listDocumentRevisions",
        _operation(
            HTTPMethod.GET,
            "listDocumentRevisions",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/revisions",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_DOCUMENT_METADATA = (
        "updateDocumentMetadata",
        _operation(
            HTTPMethod.PATCH,
            "patchDocumentMetadata",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/documents/{documentId}/metadata",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=128 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_DOCUMENT_CHUNKS = (
        "listDocumentChunks",
        _operation(
            HTTPMethod.GET,
            "listDocumentChunks",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/revisions/{revision}/chunks",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_DOCUMENT_CHUNK = (
        "getDocumentChunk",
        _operation(
            HTTPMethod.GET,
            "getDocumentChunk",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/documents/{documentId}/revisions/{revision}/chunks/{chunkId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=0,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DELETE_DOCUMENT = (
        "deleteDocument",
        _operation(
            HTTPMethod.DELETE,
            "requestDocumentDeletion",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/documents/{documentId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    BULK_DELETE_DOCUMENTS = (
        "bulkDeleteDocuments",
        _operation(
            HTTPMethod.DELETE,
            "requestBulkDocumentDeletion",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/documents/bulk",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=1024 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    REINDEX_DOCUMENTS = (
        "reindexDocuments",
        _operation(
            HTTPMethod.POST,
            "bulkReindexDocuments",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/documents/bulk/reindex",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=1024 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_COMPILATION_JOB = (
        "getCompilationJob",
        _operation(
            HTTPMethod.GET,
            "getDocumentCompilationJob",
            KnowledgeFSProductPermission.READ,
            "/jobs/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CANCEL_COMPILATION_JOB = (
        "cancelCompilationJob",
        _operation(
            HTTPMethod.DELETE,
            "cancelDocumentCompilationJob",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/jobs/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RETRY_COMPILATION_JOB = (
        "retryCompilationJob",
        _operation(
            HTTPMethod.POST,
            "retryDocumentCompilationJob",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/jobs/{id}/retry",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_BULK_JOB = (
        "getBulkJob",
        _operation(
            HTTPMethod.GET,
            "getBulkOperation",
            KnowledgeFSProductPermission.READ,
            "/bulk-jobs/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_BACKGROUND_TASKS = (
        "listBackgroundTasks",
        _operation(
            HTTPMethod.GET,
            "listBackgroundTasks",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/background-tasks",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CANCEL_BACKGROUND_TASK = (
        "cancelBackgroundTask",
        _operation(
            HTTPMethod.POST,
            "cancelBackgroundTask",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/background-tasks/{taskKind}/{taskId}/cancel",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RETRY_BACKGROUND_TASK = (
        "retryBackgroundTask",
        _operation(
            HTTPMethod.POST,
            "retryBackgroundTask",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/background-tasks/{taskKind}/{taskId}/retry",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCES = (
        "listSources",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceSources",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/sources",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_SOURCE = (
        "createSource",
        _operation(
            HTTPMethod.POST,
            "createKnowledgeSpaceSource",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=256 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_SOURCE = (
        "getSource",
        _operation(
            HTTPMethod.GET,
            "getKnowledgeSpaceSource",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/sources/{sourceId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_SOURCE = (
        "updateSource",
        _operation(
            HTTPMethod.PATCH,
            "updateKnowledgeSpaceSource",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=256 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DELETE_SOURCE = (
        "deleteSource",
        _operation(
            HTTPMethod.DELETE,
            "requestSourceDeletion",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    TEST_SOURCE = (
        "testSource",
        _operation(
            HTTPMethod.POST,
            "testKnowledgeSpaceSource",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/test",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    SYNC_SOURCE = (
        "syncSource",
        _operation(
            HTTPMethod.POST,
            "createSourceSyncWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/sync",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCE_PROVIDERS = (
        "listSourceProviders",
        _operation(
            HTTPMethod.GET,
            "listSourceProviders",
            KnowledgeFSProductPermission.READ,
            "/source-providers",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.NAMESPACE,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_SOURCE_CONNECTION = (
        "createSourceConnection",
        _operation(
            HTTPMethod.POST,
            "createSourceConnection",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/source-connections",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=256 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCE_CONNECTIONS = (
        "listSourceConnections",
        _operation(
            HTTPMethod.GET,
            "listSourceConnections",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/source-connections",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    REFRESH_SOURCE_CONNECTION = (
        "refreshSourceConnection",
        _operation(
            HTTPMethod.POST,
            "refreshSourceConnection",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/source-connections/{connectionId}/refresh",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    PREVIEW_SOURCE_CRAWL = (
        "previewSourceCrawl",
        _operation(
            HTTPMethod.POST,
            "createSourceCrawlPreviewWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/crawl-preview",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_NAMESPACE_SOURCE_PREVIEW = (
        "createNamespaceSourcePreview",
        _operation(
            HTTPMethod.POST,
            "createNamespaceSourcePreview",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/namespace/source-preview-jobs",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.NAMESPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_NAMESPACE_SOURCE_PREVIEW = (
        "getNamespaceSourcePreview",
        _operation(
            HTTPMethod.GET,
            "getNamespaceSourcePreview",
            KnowledgeFSProductPermission.READ,
            "/namespace/source-preview-jobs/{jobId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.NAMESPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CANCEL_NAMESPACE_SOURCE_PREVIEW = (
        "cancelNamespaceSourcePreview",
        _operation(
            HTTPMethod.DELETE,
            "cancelNamespaceSourcePreview",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/namespace/source-preview-jobs/{jobId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.NAMESPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CONSUME_NAMESPACE_SOURCE_PREVIEW = (
        "consumeNamespaceSourcePreview",
        _operation(
            HTTPMethod.POST,
            "consumeNamespaceSourcePreview",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/namespace-preview-import",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    IMPORT_SELECTED_SOURCE_CRAWL = (
        "importSelectedSourceCrawl",
        _operation(
            HTTPMethod.POST,
            "createSourceCrawlImportWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/crawl-import",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=1024 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    IMPORT_SOURCE_WORKFLOW = (
        "importSourceWorkflow",
        _operation(
            HTTPMethod.POST,
            "createSourceImportWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/workflow-imports",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=4 * 1024 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_SOURCE_SYNC_POLICY = (
        "getSourceSyncPolicy",
        _operation(
            HTTPMethod.GET,
            "getSourceSyncPolicy",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/sources/{sourceId}/sync-policy",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=0,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_SOURCE_SYNC_POLICY = (
        "updateSourceSyncPolicy",
        _operation(
            HTTPMethod.PUT,
            "putSourceSyncPolicy",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/sync-policy",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=32 * 1024,
            max_response_bytes=256 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_SOURCE_WORKFLOW = (
        "getSourceWorkflow",
        _operation(
            HTTPMethod.GET,
            "getSourceWorkflow",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/source-workflows/{runId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CANCEL_SOURCE_WORKFLOW = (
        "cancelSourceWorkflow",
        _operation(
            HTTPMethod.POST,
            "cancelSourceWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/source-workflows/{runId}/cancel",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=32 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    RETRY_SOURCE_WORKFLOW = (
        "retrySourceWorkflow",
        _operation(
            HTTPMethod.POST,
            "retrySourceWorkflow",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/source-workflows/{runId}/retry",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_CRAWL_PREVIEW_PAGES = (
        "listCrawlPreviewPages",
        _operation(
            HTTPMethod.GET,
            "listCrawlPreviewPages",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/source-workflows/{runId}/pages",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    SELECT_CRAWL_PREVIEW_PAGES = (
        "selectCrawlPreviewPages",
        _operation(
            HTTPMethod.POST,
            "selectCrawlPreviewPages",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/source-workflows/{runId}/selection",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.JOB,
            max_request_bytes=256 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CRAWL_SOURCE = (
        "crawlSource",
        _operation(
            HTTPMethod.POST,
            "crawlKnowledgeSpaceSource",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/crawl",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=0,
            max_response_bytes=8 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCE_PAGES = (
        "listSourcePages",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceSourcePages",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/sources/{sourceId}/pages",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    IMPORT_SOURCE_PAGES = (
        "importSourcePages",
        _operation(
            HTTPMethod.POST,
            "importKnowledgeSpaceSourcePages",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/import",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=1024 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_SOURCE_FILES = (
        "listSourceFiles",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceSourceFiles",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/sources/{sourceId}/files",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=32 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    IMPORT_SOURCE_FILES = (
        "importSourceFiles",
        _operation(
            HTTPMethod.POST,
            "importKnowledgeSpaceSourceFiles",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/sources/{sourceId}/import-files",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.SOURCE,
            max_request_bytes=1024 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_QUERY = (
        "createQuery",
        _operation(
            HTTPMethod.POST,
            "createQuery",
            KnowledgeFSProductPermission.QUERY,
            "/queries",
            KnowledgeFSTransport.SSE,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=0,
            stream_kind=KnowledgeFSStreamKind.SSE,
        ),
    )
    RETRIEVE_EVIDENCE = (
        "retrieveEvidence",
        _operation(
            HTTPMethod.POST,
            "runRetrievalTest",
            KnowledgeFSProductPermission.QUERY,
            "/knowledge-spaces/{id}/retrieval-tests",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CAPTURE_AGENT_KNOWLEDGE_INVESTIGATION = (
        "captureAgentKnowledgeInvestigation",
        _operation(
            HTTPMethod.POST,
            "captureAgentKnowledgeInvestigation",
            KnowledgeFSProductPermission.QUERY,
            "/knowledge-spaces/{id}/agent-investigations",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=4 * 1024 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CAPTURE_WORKFLOW_FAILED_RETRIEVAL = (
        "captureWorkflowFailedRetrieval",
        _operation(
            HTTPMethod.POST,
            "captureWorkflowFailedRetrieval",
            KnowledgeFSProductPermission.QUERY,
            "/knowledge-spaces/{id}/failed-queries/workflow-retrieval-misses",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=128 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_RESEARCH_TASKS = (
        "listResearchTasks",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceResearchTasks",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/research-tasks",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_RESEARCH_TASK = (
        "createResearchTask",
        _operation(
            HTTPMethod.POST,
            "createResearchTask",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    PLAN_RESEARCH_TASK = (
        "planResearchTask",
        _operation(
            HTTPMethod.POST,
            "planResearchTask",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks/plan",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_RESEARCH_TASK = (
        "getResearchTask",
        _operation(
            HTTPMethod.GET,
            "getResearchTask",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.RESEARCH_TASK,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_RESEARCH_TASK_PARTIALS = (
        "listResearchTaskPartials",
        _operation(
            HTTPMethod.GET,
            "listResearchTaskPartials",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks/{id}/partials",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.RESEARCH_TASK,
            max_request_bytes=16 * 1024,
            max_response_bytes=8 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CANCEL_RESEARCH_TASK = (
        "cancelResearchTask",
        _operation(
            HTTPMethod.DELETE,
            "cancelResearchTask",
            KnowledgeFSProductPermission.QUERY,
            "/research-tasks/{id}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.RESEARCH_TASK,
            max_request_bytes=16 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_GOLDEN_QUESTIONS = (
        "listGoldenQuestions",
        _operation(
            HTTPMethod.GET,
            "listGoldenQuestions",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/golden-questions",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_GOLDEN_QUESTION = (
        "createGoldenQuestion",
        _operation(
            HTTPMethod.POST,
            "createGoldenQuestion",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/golden-questions",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    MATCH_GOLDEN_QUESTION_EVIDENCE = (
        "matchGoldenQuestionEvidence",
        _operation(
            HTTPMethod.POST,
            "matchGoldenQuestionEvidence",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/golden-questions/evidence-matches",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=128 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    BULK_IMPORT_GOLDEN_QUESTIONS = (
        "bulkImportGoldenQuestions",
        _operation(
            HTTPMethod.POST,
            "bulkImportGoldenQuestions",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/golden-questions/bulk-import",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=4 * 1024 * 1024,
            max_response_bytes=8 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_GOLDEN_QUESTION = (
        "updateGoldenQuestion",
        _operation(
            HTTPMethod.PATCH,
            "updateGoldenQuestion",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/golden-questions/{questionId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    DELETE_GOLDEN_QUESTION = (
        "deleteGoldenQuestion",
        _operation(
            HTTPMethod.DELETE,
            "deleteGoldenQuestion",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/golden-questions/{questionId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_QUALITY_BAD_CASES = (
        "listQualityBadCases",
        _operation(
            HTTPMethod.GET,
            "listQualityBadCases",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/bad-cases",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_QUALITY_BAD_CASE = (
        "createQualityBadCase",
        _operation(
            HTTPMethod.POST,
            "createQualityBadCase",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/quality/bad-cases",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_QUALITY_BAD_CASE = (
        "getQualityBadCase",
        _operation(
            HTTPMethod.GET,
            "getQualityBadCase",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/bad-cases/{badCaseId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPDATE_QUALITY_BAD_CASE = (
        "updateQualityBadCase",
        _operation(
            HTTPMethod.PATCH,
            "updateQualityBadCase",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/quality/bad-cases/{badCaseId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=512 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_QUALITY_REPLAY = (
        "createQualityReplay",
        _operation(
            HTTPMethod.POST,
            "createQualityReplay",
            KnowledgeFSProductPermission.EDIT,
            "/knowledge-spaces/{id}/quality/replay-runs",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_QUALITY_REPLAYS = (
        "listQualityReplays",
        _operation(
            HTTPMethod.GET,
            "listQualityReplays",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/replay-runs",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_QUALITY_REPLAY = (
        "getQualityReplay",
        _operation(
            HTTPMethod.GET,
            "getQualityReplay",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/replay-runs/{runId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            # The optional evidenceItemId detail selector is transported as a query string.
            # Keep the same bounded query allowance as the replay list operation.
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_QUALITY_BAD_CASE_TRACE_REFERENCE = (
        "getQualityBadCaseTraceReference",
        _operation(
            HTTPMethod.GET,
            "getQualityBadCaseTraceReference",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/bad-cases/{badCaseId}/trace-reference",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=0,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TRACES = (
        "listTraces",
        _operation(
            HTTPMethod.GET,
            "listKnowledgeSpaceQualityTraces",
            KnowledgeFSProductPermission.READ,
            "/knowledge-spaces/{id}/quality/traces",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    GET_TRACE = (
        "getTrace",
        _operation(
            HTTPMethod.GET,
            "getAnswerTrace",
            KnowledgeFSProductPermission.QUERY,
            "/queries/{traceId}",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.QUERY,
            max_request_bytes=16 * 1024,
            max_response_bytes=2 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TRACE_EVIDENCE = (
        "listTraceEvidence",
        _operation(
            HTTPMethod.GET,
            "listQueryEvidence",
            KnowledgeFSProductPermission.QUERY,
            "/queries/{traceId}/evidence",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.QUERY,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TRACE_CONFLICTS = (
        "listTraceConflicts",
        _operation(
            HTTPMethod.GET,
            "listQueryConflicts",
            KnowledgeFSProductPermission.QUERY,
            "/queries/{traceId}/conflicts",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.QUERY,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    LIST_TRACE_MISSING = (
        "listTraceMissing",
        _operation(
            HTTPMethod.GET,
            "listQueryMissing",
            KnowledgeFSProductPermission.QUERY,
            "/queries/{traceId}/missing",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.QUERY,
            max_request_bytes=16 * 1024,
            max_response_bytes=4 * 1024 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    CREATE_UPLOAD_SESSION = (
        "createUploadSession",
        _operation(
            HTTPMethod.POST,
            "createUploadSession",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/knowledge-spaces/{id}/upload-sessions",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.KNOWLEDGE_SPACE,
            max_request_bytes=64 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    PRESIGN_UPLOAD_SESSION_PART = (
        "presignUploadSessionPart",
        _operation(
            HTTPMethod.POST,
            "presignUploadSessionPart",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/upload-sessions/{id}/parts/{partNumber}/presign",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.UPLOAD_SESSION,
            max_request_bytes=32 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    UPLOAD_SMALL_FILE = (
        "uploadSmallFile",
        _operation(
            HTTPMethod.POST,
            "uploadSmallFile",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/upload-sessions/{id}/small-file",
            KnowledgeFSTransport.BINARY,
            resource_resolver=KnowledgeFSResourceKind.UPLOAD_SESSION,
            max_request_bytes=15 * 1024 * 1024,
            max_response_bytes=128 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    COMPLETE_UPLOAD_SESSION = (
        "completeUploadSession",
        _operation(
            HTTPMethod.POST,
            "completeUploadSession",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/upload-sessions/{id}/complete",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.UPLOAD_SESSION,
            max_request_bytes=128 * 1024,
            max_response_bytes=128 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    ABORT_UPLOAD_SESSION = (
        "abortUploadSession",
        _operation(
            HTTPMethod.POST,
            "abortUploadSession",
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "/upload-sessions/{id}/abort",
            KnowledgeFSTransport.JSON,
            resource_resolver=KnowledgeFSResourceKind.UPLOAD_SESSION,
            max_request_bytes=32 * 1024,
            max_response_bytes=64 * 1024,
            stream_kind=KnowledgeFSStreamKind.JSON,
        ),
    )
    STREAM_RESEARCH_TASK = (
        "streamResearchTask",
        _operation(
            HTTPMethod.GET,
            "streamResearchTaskProgress",
            KnowledgeFSProductPermission.READ,
            "/research-tasks/{id}/events",
            KnowledgeFSTransport.SSE,
            resource_resolver=KnowledgeFSResourceKind.RESEARCH_TASK,
            max_request_bytes=16 * 1024,
            max_response_bytes=0,
            stream_kind=KnowledgeFSStreamKind.SSE,
        ),
    )
