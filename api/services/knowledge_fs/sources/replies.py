"""KnowledgeFS replies that describe a source, its sync policy and its runs.

Both source slices read them: sources directly, and source imports while it marks a source.
"""

from datetime import datetime
from typing import Self

from pydantic import Field, JsonValue, TypeAdapter, model_validator

from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType, KnowledgeFSSyncPolicyMode
from services.knowledge_fs.remote_replies import KnowledgeFSReply, read_reply
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicErrorCode, KnowledgeFSPublicFailureResponse
from services.knowledge_fs.sources.contracts import Source, SourceSyncPolicy, SourceWorkflow

_FAILED_WORKFLOW_STATE = "failed"
_SUBJECT = "sources"


class _SyncPolicyReply(KnowledgeFSReply):
    created_at: datetime
    custom_interval_seconds: int | None = None
    enabled: bool
    expected_source_version: int = Field(ge=1)
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSSyncPolicyMode
    next_run_at: datetime | None = None
    revision: int = Field(ge=1)
    source_id: str
    updated_at: datetime


class _WorkflowReply(KnowledgeFSReply):
    canceled_at: datetime | None = None
    checkpoint: str
    completed_at: datetime | None = None
    created_at: datetime
    cursor: str | None = None
    execution_attempts: int = Field(ge=0)
    failure: KnowledgeFSPublicFailureResponse | None = None
    id: str
    knowledge_space_id: str
    kind: str
    last_error_code: KnowledgeFSPublicErrorCode | None = None
    max_execution_attempts: int = Field(ge=1)
    progress_completed: int = Field(ge=0)
    progress_failed: int = Field(ge=0)
    progress_skipped: int = Field(ge=0)
    progress_total: int | None = Field(default=None, ge=0)
    source_id: str | None = None
    state: str
    updated_at: datetime

    @model_validator(mode="after")
    def show_failure_of_failed_run(self) -> Self:
        # Only a failed run shows its failure, and its error code is the failure's.
        if self.state == _FAILED_WORKFLOW_STATE and self.failure is not None:
            self.last_error_code = self.failure.code
        else:
            self.failure = None
            self.last_error_code = None
        return self


class SourceReply(KnowledgeFSReply):
    sync_workflow: _WorkflowReply | None = None
    id: str
    connection_id: str | None = None
    credential_configured: bool | None = None
    created_at: datetime
    knowledge_space_id: str
    last_synced_at: datetime | None = None
    metadata: dict[str, object]
    name: str
    permission_scope: list[str]
    status: KnowledgeFSSourceStatus
    sync_policy: _SyncPolicyReply | None = None
    type: KnowledgeFSSourceType
    updated_at: datetime
    uri: str
    version: int = Field(ge=1)


_SOURCE = TypeAdapter(Source)
_SYNC_POLICY = TypeAdapter(SourceSyncPolicy)
_WORKFLOW = TypeAdapter(SourceWorkflow)


def read_source(reply: JsonValue) -> Source:
    """A source, read from a KnowledgeFS reply.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` when the reply is not a source.
    """
    return read_reply(SourceReply, _SOURCE, reply, subject=_SUBJECT)


def read_sync_policy(reply: JsonValue) -> SourceSyncPolicy:
    """A source's sync policy, read from a KnowledgeFS reply.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` when the reply is not a sync policy.
    """
    return read_reply(_SyncPolicyReply, _SYNC_POLICY, reply, subject=_SUBJECT)


def read_source_workflow(reply: JsonValue) -> SourceWorkflow:
    """A source import or sync run, read from a KnowledgeFS reply.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` when the reply is not a run.
    """
    return read_reply(_WorkflowReply, _WORKFLOW, reply, subject=_SUBJECT)
