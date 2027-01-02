"""Scope a Workflow Agent node's file outputs to the original runtime and delivery grants."""

from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from core.app.entities.app_invoke_entities import DifyRunContext
from core.app.file_access import FileAccessScope, get_current_file_access_scope
from core.app.file_access.scope import publish_workflow_tool_file_access
from core.workflow.file_reference import is_canonical_file_reference, resolve_file_record_id
from graphon.file import File, FileTransferMethod
from graphon.variables.segments import ArrayFileSegment, FileSegment
from services.agent_calls.contracts import ParentScope
from services.agent_calls.files import RunFileOwner

type LegacyOutputGrants = Callable[[str, frozenset[str]], frozenset[str]]


class WorkflowOutputFileAuthority(Protocol):
    def __call__(self, scope: ParentScope, native_run_id: str, candidates: frozenset[str]) -> frozenset[str]: ...


class _BareFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    id: str


class _ToolFileReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    transfer_method: Literal[FileTransferMethod.TOOL_FILE]
    reference: str


_OUTPUT_FILE = TypeAdapter(_BareFile | _ToolFileReference)


def _tool_id(value: object) -> str | None:
    """Validate exact output file shapes. Invalid values never produce a candidate grant."""
    if not isinstance(value, Mapping):
        return None
    try:
        file = _OUTPUT_FILE.validate_python(value)
    except ValidationError:
        return None
    if isinstance(file, _BareFile):
        file_id = file.id
    elif is_canonical_file_reference(file.reference):
        file_id = resolve_file_record_id(file.reference)
    else:
        return None
    if file_id is None:
        return None
    try:
        return str(UUID(file_id))
    except ValueError:
        return None


def workflow_output_file_scope(
    context: DifyRunContext,
    output: object,
    parent: ParentScope | None,
    native_run_id: str,
    authority: WorkflowOutputFileAuthority | None,
    legacy_output_grants: LegacyOutputGrants,
) -> tuple[FileAccessScope, frozenset[str]]:
    """Compute temporary output grants from the admitted Parent and the run's actual output candidates."""
    values = output.values() if isinstance(output, Mapping) else ()
    candidates = frozenset(
        file_id
        for value in values
        for item in (value if isinstance(value, list) else (value,))
        if (file_id := _tool_id(item)) is not None
    )
    current = get_current_file_access_scope()
    if current is None or current.tenant_id != context.tenant_id:
        current = FileAccessScope(context.tenant_id, context.user_id, context.user_from, context.invoke_from)
    authorized = (
        authority(parent, native_run_id, candidates)
        if authority is not None and parent is not None and parent.tenant_id == context.tenant_id and candidates
        else frozenset()
    )
    legacy = legacy_output_grants(context.tenant_id, current.granted_tool_file_ids & candidates)
    return current.for_tool_output(authorized | legacy), authorized


def grant_published_tool_files(
    outputs: Mapping[str, Any], authorized: frozenset[str], parent: ParentScope | None, native_run_id: str
) -> None:
    """Grant only resolved protected files exported by the successful node to the rest of this execution."""
    if not authorized or parent is None:
        return
    published = (
        file
        for value in outputs.values()
        for file in (
            value.value
            if isinstance(value, ArrayFileSegment)
            else (value.value,)
            if isinstance(value, FileSegment)
            else (value,)
            if isinstance(value, File)
            else ()
        )
    )
    published_ids = (
        str(file.related_id)
        for file in published
        if file.transfer_method == FileTransferMethod.TOOL_FILE and str(file.related_id) in authorized
    )
    publish_workflow_tool_file_access(published_ids, RunFileOwner(parent, str(UUID(native_run_id))))
