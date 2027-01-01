from __future__ import annotations

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field, replace
from threading import Lock

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access.run_grants import FileAccessRunGrants
from services.agent_calls.files import RunFileOwner
from services.entities.file_access import FileAccessScopeView

_current_file_access_scope: ContextVar[FileAccessScope | None] = ContextVar(
    "current_file_access_scope",
    default=None,
)
_current_file_access_run_grants: ContextVar[FileAccessRunGrants | None] = ContextVar(
    "current_file_access_run_grants",
    default=None,
)


class _WorkflowToolFilePublications:
    """Share verified file publications across workers of one captured Workflow scope."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._owners: dict[str, RunFileOwner] = {}

    def publish(self, ids: Iterable[str], owner: RunFileOwner) -> None:
        with self._lock:
            for file_id in ids:
                self._owners.setdefault(file_id, owner)

    def ids(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._owners)

    def owner(self, file_id: str) -> RunFileOwner | None:
        with self._lock:
            return self._owners.get(file_id)


@dataclass(frozen=True, slots=True)
class FileAccessScope:
    """Request-scoped ownership context used by workflow-layer file lookups.

    ``granted_upload_file_ids`` is execution-local: callers may add upload files
    that were returned by trusted retrieval paths without changing persistent
    ownership markers.

    ``granted_tool_file_ids`` is the same pattern for ToolFile records created
    during this run (plugin downloads, workflow-as-tool outputs). Those files
    may be owned by a different user_id than the chatting end user, which is
    why later LLM nodes otherwise drop them.

    ``granted_retriever_segment_ids`` gates lazy attachment loading by segment
    ID, so user-provided context cannot make a later LLM node load arbitrary
    same-tenant knowledge attachments.
    """

    tenant_id: str
    user_id: str
    user_from: UserFrom
    invoke_from: InvokeFrom
    granted_upload_file_ids: frozenset[str] = field(default_factory=frozenset)
    granted_retriever_segment_ids: frozenset[str] = field(default_factory=frozenset)
    granted_tool_file_ids: frozenset[str] = field(default_factory=frozenset)
    _workflow_tool_file_publications: _WorkflowToolFilePublications | None = field(
        default_factory=_WorkflowToolFilePublications, repr=False, compare=False
    )

    def for_tool_output(self, granted_tool_file_ids: frozenset[str]) -> FileAccessScope:
        """Use only reauthorized tool grants while validating one node's produced values."""
        return replace(self, granted_tool_file_ids=granted_tool_file_ids, _workflow_tool_file_publications=None)

    @property
    def requires_user_ownership(self) -> bool:
        return self.user_from == UserFrom.END_USER


def get_current_file_access_scope() -> FileAccessScope | None:
    scope = _current_file_access_scope.get()
    if scope is None or scope._workflow_tool_file_publications is None:
        return scope
    published = scope._workflow_tool_file_publications.ids()
    if published <= scope.granted_tool_file_ids:
        return scope
    return replace(scope, granted_tool_file_ids=scope.granted_tool_file_ids | published)


def publish_workflow_tool_file_access(tool_file_ids: Iterable[str], owner: RunFileOwner) -> None:
    """Retain an already-validated file's Workflow receiver for subsequent worker activations."""
    scope = _current_file_access_scope.get()
    if scope is not None and scope.tenant_id == owner.scope.tenant_id:
        publications = scope._workflow_tool_file_publications
        if publications is not None:
            publications.publish(tool_file_ids, owner)


def workflow_tool_file_owner(file_id: str) -> RunFileOwner | None:
    """Read the verified receiver for a ToolFile actually exported in this execution."""
    scope = _current_file_access_scope.get()
    if scope is None or scope._workflow_tool_file_publications is None:
        return None
    return scope._workflow_tool_file_publications.owner(file_id)


def get_current_file_access_run_grants() -> FileAccessRunGrants | None:
    return _current_file_access_run_grants.get()


def bind_file_access_run_grants(run_grants: FileAccessRunGrants | None) -> Token[FileAccessRunGrants | None]:
    return _current_file_access_run_grants.set(run_grants)


def reset_file_access_run_grants(token: Token[FileAccessRunGrants | None]) -> None:
    _current_file_access_run_grants.reset(token)


def get_effective_granted_upload_file_ids(scope: FileAccessScopeView | None) -> frozenset[str]:
    scope_ids = scope.granted_upload_file_ids if scope is not None else frozenset()
    run_grants = _current_file_access_run_grants.get()
    if run_grants is None:
        return scope_ids
    return scope_ids | run_grants.granted_upload_file_ids()


def grant_upload_file_access(upload_file_ids: Iterable[str]) -> None:
    granted_upload_file_ids = frozenset(str(file_id) for file_id in upload_file_ids if file_id)
    if not granted_upload_file_ids:
        return

    run_grants = _current_file_access_run_grants.get()
    if run_grants is not None:
        run_grants.grant_upload_files(granted_upload_file_ids)
        return

    scope = _current_file_access_scope.get()
    if scope is None:
        return

    _current_file_access_scope.set(
        replace(
            scope,
            granted_upload_file_ids=scope.granted_upload_file_ids | granted_upload_file_ids,
        )
    )


def grant_tool_file_access(tool_file_ids: Iterable[str]) -> None:
    """Allow this execution to read ToolFile records it just produced."""
    scope = _current_file_access_scope.get()
    if scope is None:
        return

    granted_tool_file_ids = frozenset(str(file_id) for file_id in tool_file_ids if file_id)
    if not granted_tool_file_ids:
        return

    _current_file_access_scope.set(
        replace(
            scope,
            granted_tool_file_ids=scope.granted_tool_file_ids | granted_tool_file_ids,
        )
    )


def grant_retriever_segment_access(segment_ids: Iterable[str]) -> None:
    granted_segment_ids = frozenset(str(segment_id) for segment_id in segment_ids if segment_id)
    if not granted_segment_ids:
        return

    run_grants = _current_file_access_run_grants.get()
    if run_grants is not None:
        run_grants.grant_retriever_segments(granted_segment_ids)
        return

    scope = _current_file_access_scope.get()
    if scope is None:
        return

    _current_file_access_scope.set(
        replace(
            scope,
            granted_retriever_segment_ids=scope.granted_retriever_segment_ids | granted_segment_ids,
        )
    )


def is_retriever_segment_access_granted(segment_id: str) -> bool:
    scope = _current_file_access_scope.get()
    if scope is None or not scope.requires_user_ownership:
        return True

    run_grants = _current_file_access_run_grants.get()
    if run_grants is not None:
        return run_grants.is_retriever_segment_granted(segment_id)

    return str(segment_id) in scope.granted_retriever_segment_ids


@contextmanager
def bind_file_access_scope(scope: FileAccessScope) -> Generator[None]:
    token = _current_file_access_scope.set(scope)
    try:
        yield
    finally:
        _current_file_access_scope.reset(token)
