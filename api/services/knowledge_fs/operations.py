"""The product vocabulary of KnowledgeFS: what a caller may do, and every operation by name.

How an operation travels to KnowledgeFS (method, path, transport, limits) is a fact of the remote
integration and lives in ``services.knowledge_fs.operation_specs``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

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


class KnowledgeFSOperation(StrEnum):
    """Every product operation Dify may ask KnowledgeFS for."""

    BATCH_SPACE_SUMMARIES = "batchSpaceSummaries"
    GET_TIDY_SETTINGS = "getTidySettings"
    UPDATE_TIDY_SETTINGS = "updateTidySettings"
    LIST_TIDY_FINDINGS = "listTidyFindings"
    GET_TIDY_SUMMARY = "getTidySummary"
    LIST_TIDY_SCANS = "listTidyScans"
    ACT_ON_TIDY_FINDING = "actOnTidyFinding"
    RETRY_TIDY_SCANS = "retryTidyScans"
    GET_SPACE = "getSpace"
    LIST_KNOWLEDGE_FS = "listKnowledgeFs"
    TREE_KNOWLEDGE_FS = "treeKnowledgeFs"
    GREP_KNOWLEDGE_FS = "grepKnowledgeFs"
    FIND_KNOWLEDGE_FS = "findKnowledgeFs"
    DIFF_KNOWLEDGE_FS = "diffKnowledgeFs"
    CAT_KNOWLEDGE_FS = "catKnowledgeFs"
    STAT_KNOWLEDGE_FS = "statKnowledgeFs"
    OPEN_NODE_KNOWLEDGE_FS = "openNodeKnowledgeFs"
    GET_DOCUMENT_MULTIMODAL_ASSET = "getDocumentMultimodalAsset"
    UPDATE_SPACE = "updateSpace"
    GET_SETTINGS = "getSettings"
    GET_OVERVIEW_STATS = "getOverviewStats"
    GET_OVERVIEW_QUERY_OUTCOMES = "getOverviewQueryOutcomes"
    GET_OVERVIEW_INVENTORY = "getOverviewInventory"
    LIST_OVERVIEW_ATTENTION = "listOverviewAttention"
    LIST_OVERVIEW_ACTIVITY = "listOverviewActivity"
    GET_OVERVIEW_HEALTH = "getOverviewHealth"
    UPDATE_SETTINGS = "updateSettings"
    UPDATE_EMBEDDING_PROFILE = "updateEmbeddingProfile"
    UPDATE_RETRIEVAL_PROFILE = "updateRetrievalProfile"
    GET_PROFILE_MIGRATION = "getProfileMigration"
    LIST_METADATA_FIELDS = "listMetadataFields"
    CREATE_METADATA_FIELD = "createMetadataField"
    UPDATE_METADATA_FIELD = "updateMetadataField"
    DELETE_METADATA_FIELD = "deleteMetadataField"
    RESUME_RESEARCH_TASK = "resumeResearchTask"
    LIST_SOURCE_WORKFLOWS = "listSourceWorkflows"
    GET_DELETION_JOB = "getDeletionJob"
    RETRY_DELETION_JOB = "retryDeletionJob"
    GET_DELETION_BATCH = "getDeletionBatch"
    LIST_DOCUMENT_PROCESSING_TASKS = "listDocumentProcessingTasks"
    GET_DOCUMENT_PROCESSING_TASK = "getDocumentProcessingTask"
    LIST_DOCUMENTS = "listDocuments"
    LIST_LOGICAL_DOCUMENTS = "listLogicalDocuments"
    RESOLVE_DOCUMENT_REFERENCE = "resolveDocumentReference"
    GET_LOGICAL_DOCUMENT = "getLogicalDocument"
    UPDATE_LOGICAL_DOCUMENT_AVAILABILITY = "updateLogicalDocumentAvailability"
    BULK_UPDATE_LOGICAL_DOCUMENT_AVAILABILITY = "bulkUpdateLogicalDocumentAvailability"
    DELETE_LOGICAL_DOCUMENT = "deleteLogicalDocument"
    BULK_DELETE_LOGICAL_DOCUMENTS = "bulkDeleteLogicalDocuments"
    CREATE_DOCUMENT = "createDocument"
    GET_DOCUMENT = "getDocument"
    GET_DOCUMENT_OUTLINE = "getDocumentOutline"
    GET_DOCUMENT_MULTIMODAL_MANIFEST = "getDocumentMultimodalManifest"
    LIST_DOCUMENT_REVISIONS = "listDocumentRevisions"
    UPDATE_DOCUMENT_METADATA = "updateDocumentMetadata"
    LIST_DOCUMENT_CHUNKS = "listDocumentChunks"
    GET_DOCUMENT_CHUNK = "getDocumentChunk"
    DELETE_DOCUMENT = "deleteDocument"
    BULK_DELETE_DOCUMENTS = "bulkDeleteDocuments"
    REINDEX_DOCUMENTS = "reindexDocuments"
    GET_COMPILATION_JOB = "getCompilationJob"
    CANCEL_COMPILATION_JOB = "cancelCompilationJob"
    RETRY_COMPILATION_JOB = "retryCompilationJob"
    GET_BULK_JOB = "getBulkJob"
    LIST_BACKGROUND_TASKS = "listBackgroundTasks"
    CANCEL_BACKGROUND_TASK = "cancelBackgroundTask"
    RETRY_BACKGROUND_TASK = "retryBackgroundTask"
    LIST_SOURCES = "listSources"
    CREATE_SOURCE = "createSource"
    GET_SOURCE = "getSource"
    UPDATE_SOURCE = "updateSource"
    DELETE_SOURCE = "deleteSource"
    TEST_SOURCE = "testSource"
    SYNC_SOURCE = "syncSource"
    LIST_SOURCE_PROVIDERS = "listSourceProviders"
    CREATE_SOURCE_CONNECTION = "createSourceConnection"
    LIST_SOURCE_CONNECTIONS = "listSourceConnections"
    REFRESH_SOURCE_CONNECTION = "refreshSourceConnection"
    PREVIEW_SOURCE_CRAWL = "previewSourceCrawl"
    CREATE_NAMESPACE_SOURCE_PREVIEW = "createNamespaceSourcePreview"
    GET_NAMESPACE_SOURCE_PREVIEW = "getNamespaceSourcePreview"
    CANCEL_NAMESPACE_SOURCE_PREVIEW = "cancelNamespaceSourcePreview"
    CONSUME_NAMESPACE_SOURCE_PREVIEW = "consumeNamespaceSourcePreview"
    IMPORT_SELECTED_SOURCE_CRAWL = "importSelectedSourceCrawl"
    IMPORT_SOURCE_WORKFLOW = "importSourceWorkflow"
    GET_SOURCE_SYNC_POLICY = "getSourceSyncPolicy"
    UPDATE_SOURCE_SYNC_POLICY = "updateSourceSyncPolicy"
    GET_SOURCE_WORKFLOW = "getSourceWorkflow"
    CANCEL_SOURCE_WORKFLOW = "cancelSourceWorkflow"
    RETRY_SOURCE_WORKFLOW = "retrySourceWorkflow"
    LIST_CRAWL_PREVIEW_PAGES = "listCrawlPreviewPages"
    SELECT_CRAWL_PREVIEW_PAGES = "selectCrawlPreviewPages"
    CRAWL_SOURCE = "crawlSource"
    LIST_SOURCE_PAGES = "listSourcePages"
    IMPORT_SOURCE_PAGES = "importSourcePages"
    LIST_SOURCE_FILES = "listSourceFiles"
    IMPORT_SOURCE_FILES = "importSourceFiles"
    CREATE_QUERY = "createQuery"
    RETRIEVE_EVIDENCE = "retrieveEvidence"
    CAPTURE_AGENT_KNOWLEDGE_INVESTIGATION = "captureAgentKnowledgeInvestigation"
    CAPTURE_WORKFLOW_FAILED_RETRIEVAL = "captureWorkflowFailedRetrieval"
    LIST_RESEARCH_TASKS = "listResearchTasks"
    CREATE_RESEARCH_TASK = "createResearchTask"
    PLAN_RESEARCH_TASK = "planResearchTask"
    GET_RESEARCH_TASK = "getResearchTask"
    LIST_RESEARCH_TASK_PARTIALS = "listResearchTaskPartials"
    CANCEL_RESEARCH_TASK = "cancelResearchTask"
    LIST_GOLDEN_QUESTIONS = "listGoldenQuestions"
    CREATE_GOLDEN_QUESTION = "createGoldenQuestion"
    MATCH_GOLDEN_QUESTION_EVIDENCE = "matchGoldenQuestionEvidence"
    BULK_IMPORT_GOLDEN_QUESTIONS = "bulkImportGoldenQuestions"
    UPDATE_GOLDEN_QUESTION = "updateGoldenQuestion"
    DELETE_GOLDEN_QUESTION = "deleteGoldenQuestion"
    LIST_QUALITY_BAD_CASES = "listQualityBadCases"
    CREATE_QUALITY_BAD_CASE = "createQualityBadCase"
    GET_QUALITY_BAD_CASE = "getQualityBadCase"
    UPDATE_QUALITY_BAD_CASE = "updateQualityBadCase"
    CREATE_QUALITY_REPLAY = "createQualityReplay"
    LIST_QUALITY_REPLAYS = "listQualityReplays"
    GET_QUALITY_REPLAY = "getQualityReplay"
    GET_QUALITY_BAD_CASE_TRACE_REFERENCE = "getQualityBadCaseTraceReference"
    LIST_TRACES = "listTraces"
    GET_TRACE = "getTrace"
    LIST_TRACE_EVIDENCE = "listTraceEvidence"
    LIST_TRACE_CONFLICTS = "listTraceConflicts"
    LIST_TRACE_MISSING = "listTraceMissing"
    CREATE_UPLOAD_SESSION = "createUploadSession"
    PRESIGN_UPLOAD_SESSION_PART = "presignUploadSessionPart"
    UPLOAD_SMALL_FILE = "uploadSmallFile"
    COMPLETE_UPLOAD_SESSION = "completeUploadSession"
    ABORT_UPLOAD_SESSION = "abortUploadSession"
    STREAM_RESEARCH_TASK = "streamResearchTask"
