from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Never

import pytest
from celery.exceptions import Retry
from flask import Flask
from pydantic import BaseModel, JsonValue

from services.knowledge_fs.product_dto import (
    KnowledgeFSSourceResponse,
    KnowledgeFSSourceSyncPolicyPayload,
    KnowledgeFSSourceSyncPolicyResponse,
    KnowledgeFSSourceUpdatePayload,
    KnowledgeFSSourceWorkflowResponse,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
    KnowledgeFSRemoteJSONRequest,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.source_imports.adapters import CeleryImportFinisher, RemoteSourceImportsGateway
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.source_imports.errors import SourceImportNotReadyError
from services.knowledge_fs.sources.adapters import RemoteSyncPolicyRevisions
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tasks import knowledge_fs_source_import_tasks as task_module
from tasks.knowledge_fs_source_import_tasks import finalize_source_import_once
from tests.helpers.unit.knowledge_fs_console import RecordingCapabilityIssuer
from tests.helpers.unit.tasks.knowledge_fs_task_fakes import (
    RecordingRetry,
    json_object,
    source_response,
    source_workflow_response,
)

type _Reply = BaseModel | Exception | None


@dataclass
class _ScriptedRemote:
    """Answers each KnowledgeFS operation with its scripted replies in order, and records the bodies sent."""

    replies: dict[str, list[_Reply]] = field(default_factory=dict)
    bodies: dict[str, list[JsonValue]] = field(default_factory=dict)

    def script(self, operation_id: str, *replies: _Reply) -> None:
        self.replies[operation_id] = list(replies)

    def call_count(self, operation_id: str) -> int:
        return len(self.bodies.get(operation_id, []))

    def payload[PayloadT: BaseModel](self, operation_id: str, payload_type: type[PayloadT]) -> PayloadT:
        return payload_type.model_validate(self.bodies[operation_id][-1])

    def execute_json(self, request: KnowledgeFSRemoteJSONRequest) -> JsonValue:
        operation_id = request.operation_id
        self.bodies.setdefault(operation_id, []).append(request.payload)
        queue = self.replies.get(operation_id, [])
        reply = queue.pop(0) if len(queue) > 1 else (queue[0] if queue else None)
        if isinstance(reply, Exception):
            raise reply
        return None if reply is None else reply.model_dump(mode="json")


def _source(*, status: Literal["active", "disabled", "error", "syncing"] = "syncing") -> KnowledgeFSSourceResponse:
    """Given a source status, return a complete source pending import, without I/O."""
    return source_response(
        metadata={
            "parameters": {"limit": 99},
            "preview": False,
            "pendingImport": {
                "kind": "crawl-preview-selection",
                "previewWorkflowId": "preview-1",
                "workflowId": "import-1",
                "syncPolicy": {"enabled": False, "mode": "manual"},
            },
        },
        status=status,
        version=4,
    )


def _completed_workflow() -> KnowledgeFSSourceWorkflowResponse:
    return source_workflow_response(workflow_id="import-1", state="completed")


def _facade(workflow: KnowledgeFSSourceWorkflowResponse) -> _ScriptedRemote:
    remote = _ScriptedRemote()
    remote.script("getSourceWorkflow", workflow)
    remote.script("getSourceSyncPolicy", KnowledgeFSProductResourceNotFoundError("missing"))
    remote.script("updateSourceSyncPolicy", _policy())
    return remote


def _policy() -> KnowledgeFSSourceSyncPolicyResponse:
    """The sync policy KnowledgeFS answers a replacement with."""
    return KnowledgeFSSourceSyncPolicyResponse(
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        enabled=False,
        expected_source_version=5,
        id="policy-1",
        knowledge_space_id="knowledge-space-1",
        mode="manual",
        revision=1,
        source_id="source-1",
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _run(remote: _ScriptedRemote) -> str:
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)
    service = SourceImportsService(
        space_access=CapabilitySpaceAccess(load_issuer=RecordingCapabilityIssuer),
        gateway=RemoteSourceImportsGateway(remote=calls),
        policy_revisions=RemoteSyncPolicyRevisions(remote=calls),
        finisher=CeleryImportFinisher(),
    )

    app = Flask(__name__)
    app.extensions["application_services"] = _Services(knowledge_fs=_KnowledgeFS(source_imports=service))
    with app.app_context():
        return finalize_source_import_once(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id="control-1",
            source_id="source-1",
            workflow_id="import-1",
        )


@dataclass(frozen=True)
class _KnowledgeFS:
    source_imports: SourceImportsService


@dataclass(frozen=True)
class _Services:
    """The slice of the application services the import task reads."""

    knowledge_fs: _KnowledgeFS


def _raise(error: Exception) -> Never:
    raise error


def test_finalize_source_import_waits_for_terminal_workflow() -> None:
    facade = _facade(source_workflow_response(workflow_id="import-1", state="importing"))

    with pytest.raises(SourceImportNotReadyError):
        _run(facade)

    assert facade.call_count("getSource") == 0


def test_finalize_source_import_activates_source_then_applies_policy_for_new_version() -> None:
    facade = _facade(_completed_workflow())
    facade.script("getSource", _source())
    facade.script(
        "updateSource",
        source_response(
            metadata={
                "lastImport": {
                    "kind": "crawl-preview-selection",
                    "previewWorkflowId": "preview-1",
                    "state": "completed",
                    "syncPolicy": {"enabled": False, "mode": "manual"},
                    "workflowId": "import-1",
                },
                "preview": False,
            },
            status="active",
            version=5,
        ),
    )

    assert _run(facade) == "import-1"

    policy = facade.payload("updateSourceSyncPolicy", KnowledgeFSSourceSyncPolicyPayload)
    assert policy.enabled is False
    assert policy.mode == "manual"
    assert policy.expected_revision == 0
    assert policy.expected_source_version == 5
    update = facade.payload("updateSource", KnowledgeFSSourceUpdatePayload)
    update_metadata = json_object(update.metadata)
    assert update.status == "active"
    assert "parameters" not in update_metadata
    assert update_metadata["pendingImport"] is None
    assert json_object(update_metadata["lastImport"])["state"] == "completed"
    assert json_object(update_metadata["lastImport"])["policyRevision"] == 0


def test_finalize_source_import_retries_policy_after_source_activation() -> None:
    facade = _facade(_completed_workflow())
    facade.script(
        "getSource",
        source_response(
            metadata={
                "lastImport": {
                    "kind": "crawl-preview-selection",
                    "previewWorkflowId": "preview-1",
                    "state": "completed",
                    "syncPolicy": {"enabled": True, "mode": "interval"},
                    "workflowId": "import-1",
                },
                "preview": False,
            },
            status="active",
            version=5,
        ),
    )

    assert _run(facade) == "import-1"

    assert facade.call_count("updateSource") == 0
    policy = facade.payload("updateSourceSyncPolicy", KnowledgeFSSourceSyncPolicyPayload)
    assert policy.expected_source_version == 5


def test_finalize_source_import_recovers_a_stale_failed_marker_after_workflow_completion() -> None:
    facade = _facade(_completed_workflow())
    facade.script(
        "getSource",
        source_response(
            metadata={
                "lastImport": {
                    "errorCode": "SOURCE_OPERATION_FAILED",
                    "errorMessage": "provider failed",
                    "kind": "crawl-preview-selection",
                    "previewWorkflowId": "preview-1",
                    "state": "failed",
                    "syncPolicy": {"enabled": False, "mode": "manual"},
                    "workflowId": "import-1",
                },
                "pendingImport": None,
                "preview": False,
            },
            status="error",
            version=5,
        ),
    )
    facade.script(
        "updateSource",
        source_response(
            metadata={
                "lastImport": {
                    "kind": "crawl-preview-selection",
                    "previewWorkflowId": "preview-1",
                    "state": "completed",
                    "syncPolicy": {"enabled": False, "mode": "manual"},
                    "workflowId": "import-1",
                },
                "pendingImport": None,
                "preview": False,
            },
            status="active",
            version=6,
        ),
    )

    assert _run(facade) == "import-1"

    update = facade.payload("updateSource", KnowledgeFSSourceUpdatePayload)

    update_metadata = json_object(update.metadata)
    assert update.status == "active"
    assert json_object(update_metadata["lastImport"])["state"] == "completed"
    assert update_metadata["pendingImport"] is None
    policy = facade.payload("updateSourceSyncPolicy", KnowledgeFSSourceSyncPolicyPayload)
    assert policy.expected_source_version == 6


def test_finalize_source_import_persists_failure_on_visible_source() -> None:
    """Given a failed import with a public error code, save its failure on the visible source."""
    facade = _facade(
        source_workflow_response(
            workflow_id="import-1",
            state="failed",
            failure_message="provider failed",
            last_error_code="SOURCE_PROVIDER_REJECTED",
        )
    )
    facade.script("getSource", _source())
    facade.script("updateSource", _source(status="error"))

    assert _run(facade) == "import-1"

    update = facade.payload("updateSource", KnowledgeFSSourceUpdatePayload)

    update_metadata = json_object(update.metadata)
    assert update.status == "error"
    assert "parameters" not in update_metadata
    assert update_metadata["lastImport"] == {
        "errorCode": "SOURCE_PROVIDER_REJECTED",
        # Parsing a workflow reply replaces a dependency failure's text with its public message.
        "errorMessage": "A service required by Agent Knowledge Base is temporarily unavailable.",
        "kind": "crawl-preview-selection",
        "previewWorkflowId": "preview-1",
        "state": "failed",
        "syncPolicy": {"enabled": False, "mode": "manual"},
        "workflowId": "import-1",
    }
    assert update_metadata["pendingImport"] is None
    assert facade.call_count("updateSourceSyncPolicy") == 0


def test_finalize_website_source_import_waits_for_policy_write_fence() -> None:
    facade = _facade(_completed_workflow())
    facade.script(
        "getSource",
        source_response(
            metadata={
                "lastImport": {
                    "kind": "website-crawl-import",
                    "state": "completed",
                    "syncPolicy": {"enabled": True, "mode": "interval"},
                    "workflowId": "import-1",
                },
                "preview": False,
            },
            status="active",
            version=5,
        ),
    )
    facade.script("updateSourceSyncPolicy", KnowledgeFSProductRequestRejectedError(status_code=400))

    with pytest.raises(SourceImportNotReadyError):
        _run(facade)


@pytest.mark.parametrize("import_kind", ["online-document-import", "online-drive-import"])
def test_finalize_non_website_source_import_does_not_reclassify_a_bad_request(import_kind: str) -> None:
    facade = _facade(_completed_workflow())
    facade.script(
        "getSource",
        source_response(
            metadata={
                "lastImport": {
                    "kind": import_kind,
                    "state": "completed",
                    "syncPolicy": {"enabled": True, "mode": "interval"},
                    "workflowId": "import-1",
                },
                "preview": False,
            },
            status="active",
            version=5,
        ),
    )
    rejection = KnowledgeFSProductRequestRejectedError(status_code=400)
    facade.script("updateSourceSyncPolicy", rejection)

    with pytest.raises(KnowledgeFSProductRequestRejectedError) as raised:
        _run(facade)

    assert raised.value.__cause__ is rejection
    assert raised.value.status_code == 400


def test_finalize_source_import_retries_a_source_revision_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    error = KnowledgeFSProductRequestRejectedError(status_code=409)
    monkeypatch.setattr(task_module, "finalize_source_import_once", lambda **_: _raise(error))
    retry = RecordingRetry()
    monkeypatch.setattr(task_module.finalize_source_import, "retry", retry)

    with pytest.raises(Retry):
        task_module.finalize_source_import.run(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id="control-1",
            source_id="source-1",
            workflow_id="import-1",
        )

    assert retry.calls == [{"exc": error}]


@pytest.mark.parametrize("status_code", [400, 422])
def test_finalize_source_import_does_not_retry_a_permanent_rejection(
    monkeypatch: pytest.MonkeyPatch, status_code: Literal[400, 422]
) -> None:
    error = KnowledgeFSProductRequestRejectedError(status_code=status_code)
    monkeypatch.setattr(task_module, "finalize_source_import_once", lambda **_: _raise(error))
    retry = RecordingRetry()
    monkeypatch.setattr(task_module.finalize_source_import, "retry", retry)

    with pytest.raises(KnowledgeFSProductRequestRejectedError) as raised:
        task_module.finalize_source_import.run(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id="control-1",
            source_id="source-1",
            workflow_id="import-1",
        )

    assert raised.value is error
    assert retry.calls == []


def _completed_source(*, policy_revision: int) -> KnowledgeFSSourceResponse:
    """A source whose import already completed and recorded the policy revision it may replace."""
    return source_response(
        metadata={
            "lastImport": {
                "kind": "crawl-preview-selection",
                "policyRevision": policy_revision,
                "previewWorkflowId": "preview-1",
                "state": "completed",
                "syncPolicy": {"enabled": True, "mode": "interval"},
                "workflowId": "import-1",
            },
            "preview": False,
        },
        status="active",
        version=5,
    )


def test_finalize_source_import_replaces_only_the_recorded_policy_revision() -> None:
    facade = _facade(_completed_workflow())
    facade.script("getSource", _completed_source(policy_revision=3))

    assert _run(facade) == "import-1"

    assert facade.call_count("getSourceSyncPolicy") == 0
    policy = facade.payload("updateSourceSyncPolicy", KnowledgeFSSourceSyncPolicyPayload)
    assert policy.expected_revision == 3


def test_a_repeated_finish_keeps_a_policy_changed_after_the_import() -> None:
    facade = _facade(_completed_workflow())
    facade.script("getSource", _completed_source(policy_revision=0))
    facade.script("updateSourceSyncPolicy", KnowledgeFSProductRequestRejectedError(status_code=409))
    facade.script("getSourceSyncPolicy", _policy())

    assert _run(facade) == "import-1"

    assert facade.call_count("updateSourceSyncPolicy") == 1


def test_a_conflict_at_the_recorded_policy_revision_is_raised_for_a_retry() -> None:
    facade = _facade(_completed_workflow())
    facade.script("getSource", _completed_source(policy_revision=1))
    conflict = KnowledgeFSProductRequestRejectedError(status_code=409)
    facade.script("updateSourceSyncPolicy", conflict)
    facade.script("getSourceSyncPolicy", _policy())

    with pytest.raises(KnowledgeFSProductRequestRejectedError) as raised:
        _run(facade)

    assert raised.value.__cause__ is conflict
    assert raised.value.status_code == 409
