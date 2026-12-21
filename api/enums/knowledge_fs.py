"""Agent Knowledge Base (KnowledgeFS) values shared by more than one capability."""

from enum import StrEnum


class KnowledgeFSRetrievalMode(StrEnum):
    """How deep a retrieval run searches a knowledge base."""

    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSTraceMode(StrEnum):
    """The retrieval mode a run was asked with; ``auto`` left the choice to KnowledgeFS."""

    AUTO = "auto"
    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


# The retrieval stage a knowledge base's score threshold applies to.
class KnowledgeFSScoreThresholdStage(StrEnum):
    MODE_FINAL = "mode-final"
    RERANK = "rerank"


class KnowledgeFSDocumentRevisionState(StrEnum):
    """Where one uploaded version of a document stands: only the ``active`` one is searched."""

    ACTIVE = "active"
    CANDIDATE = "candidate"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class KnowledgeFSStagedUploadStatus(StrEnum):
    """Where a file staged in the workspace stands on its way into one knowledge base.

    ``uploaded`` waits for a claim; ``claiming`` is a claim under way; ``claimed`` is final once
    KnowledgeFS accepted the file; ``failed`` waits for a retried claim; ``aborted`` and
    ``expired`` are final and no longer hold the file.
    """

    UPLOADED = "uploaded"
    CLAIMING = "claiming"
    CLAIMED = "claimed"
    FAILED = "failed"
    ABORTED = "aborted"
    EXPIRED = "expired"


class KnowledgeFSSourceType(StrEnum):
    """Where a source's content comes from."""

    CONNECTOR = "connector"
    OBJECT_STORAGE = "object-storage"
    UPLOAD = "upload"
    WEB = "web"


class KnowledgeFSSourceStatus(StrEnum):
    """Where a source stands: ``error`` means its last import or sync failed."""

    ACTIVE = "active"
    DISABLED = "disabled"
    ERROR = "error"
    SYNCING = "syncing"


class KnowledgeFSSyncPolicyMode(StrEnum):
    """When a source syncs: only on request, on KnowledgeFS's interval, or on its own interval."""

    MANUAL = "manual"
    INTERVAL = "interval"
    CUSTOM = "custom"


class KnowledgeFSControlSpaceVisibility(StrEnum):
    """Who in the workspace sees a knowledge base besides its owner."""

    ONLY_ME = "only_me"
    ALL_TEAM_MEMBERS = "all_team_members"
    PARTIAL_MEMBERS = "partial_members"


class KnowledgeFSControlSpaceState(StrEnum):
    """Where Dify's record of a knowledge base stands; only ``active`` ones are bound to KnowledgeFS."""

    PROVISIONING = "provisioning"
    ACTIVE = "active"
    DELETING = "deleting"
    DELETED = "deleted"
    ERROR = "error"


class KnowledgeFSControlSpacePermissionRole(StrEnum):
    """A member's role on one knowledge base."""

    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class KnowledgeFSAppSpaceJoinType(StrEnum):
    """Which kind of app reads the knowledge base."""

    AGENT = "agent"
    WORKFLOW = "workflow"


class KnowledgeFSAppSpaceJoinStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class KnowledgeFSUpgradeJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class KnowledgeFSUpgradeStage(StrEnum):
    VALIDATING = "validating"
    WAITING_FOR_SPACE = "waiting_for_space"
    CREATING_SOURCES = "creating_sources"
    SUBMITTING_DOCUMENTS = "submitting_documents"
    MIGRATING_ACCESS = "migrating_access"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
