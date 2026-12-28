"""Draft-variable use cases over in-memory ports, for each kind of owner."""

import pytest

from domain.workflow.draft_variables import DraftOwnerKind, DraftVariableGroup
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import (
    DraftVariableDetail,
    DraftVariablePatch,
    DraftVariableScope,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.errors import (
    DraftVariableNotFoundError,
    DraftWorkflowMissingError,
    ReservedNodeIdError,
)
from services.workflow.draft_variables.service import DraftVariableService
from tests.helpers.unit.services.draft_variable_fakes import (
    InMemoryDraftOwners,
    InMemoryDraftVariables,
    OwnerNotFoundError,
)

CONTEXT = RequestContext("request", None, "account-1", "workspace-1")
SCOPE = DraftVariableScope(workspace_id="workspace-1", owner_id="owner-1", user_id="account-1")
SNIPPET_SCOPE = DraftVariableScope(
    workspace_id="workspace-1",
    owner_id="owner-1",
    user_id="account-1",
    hidden_groups=frozenset({DraftVariableGroup.SYSTEM, DraftVariableGroup.CONVERSATION}),
)
_each_kind = pytest.mark.parametrize("kind", list(DraftOwnerKind))


def _variable(variable_id: str, group: DraftVariableGroup = DraftVariableGroup.NODE) -> DraftVariableDetail:
    return DraftVariableDetail(
        id=variable_id,
        type=group,
        name="text",
        description="",
        selector=("llm", "text"),
        value_type="string",
        edited=False,
        visible=True,
        is_truncated=False,
        value="value",
        full_content=None,
    )


def _owners(workflow_id: str | None = "workflow-1") -> InMemoryDraftOwners:
    return InMemoryDraftOwners({("workspace-1", "owner-1"): workflow_id})


def _service(
    kind: DraftOwnerKind = DraftOwnerKind.APP, *, workflow_id: str | None = "workflow-1"
) -> tuple[DraftVariableService, InMemoryDraftVariables]:
    variables = InMemoryDraftVariables()
    return DraftVariableService(owner_kind=kind, owners=_owners(workflow_id), variables=variables), variables


def test_the_scope_is_the_admitted_member_inside_the_resolved_owner() -> None:
    service, variables = _service()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")

    page = service.page(CONTEXT, "owner-1", page=2, limit=5)

    assert [item.id for item in page.items] == ["variable-1"]
    assert variables.paged == [(SCOPE, 2, 5)]


def test_a_snippet_scope_carries_its_hidden_groups() -> None:
    service, variables = _service(DraftOwnerKind.SNIPPET)

    service.delete_all(CONTEXT, "owner-1")

    assert variables.deleted_scopes == [SNIPPET_SCOPE]


@_each_kind
def test_an_owner_outside_the_workspace_is_reported_by_the_owner_reader(kind: DraftOwnerKind) -> None:
    service, _ = _service(kind)

    with pytest.raises(OwnerNotFoundError):
        service.get(CONTEXT, "owner-2", "variable-1")
    with pytest.raises(OwnerNotFoundError):
        service.get(RequestContext("request", None, "account-1", "workspace-2"), "owner-1", "variable-1")


def test_page_reset_and_environment_variables_need_a_draft_workflow() -> None:
    service, variables = _service(workflow_id=None)

    with pytest.raises(DraftWorkflowMissingError):
        service.page(CONTEXT, "owner-1", page=1, limit=20)
    with pytest.raises(DraftWorkflowMissingError):
        service.reset(CONTEXT, "owner-1", "variable-1")
    with pytest.raises(DraftWorkflowMissingError):
        service.environment_variables(CONTEXT, "owner-1")
    assert variables.paged == []
    assert variables.resets == []


def test_other_operations_work_without_a_draft_workflow() -> None:
    service, variables = _service(DraftOwnerKind.PIPELINE, workflow_id=None)
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")

    assert service.get(CONTEXT, "owner-1", "variable-1").id == "variable-1"
    assert [item.id for item in service.list_node(CONTEXT, "owner-1", "llm")] == ["variable-1"]
    assert service.list_conversation(CONTEXT, "owner-1") == ()
    service.delete(CONTEXT, "owner-1", "variable-1")
    assert variables.variables == {}


@pytest.mark.parametrize("node_id", ["sys", "conversation"])
def test_node_operations_reject_the_reserved_node_identifiers(node_id: str) -> None:
    service, variables = _service()

    with pytest.raises(ReservedNodeIdError):
        service.list_node(CONTEXT, "owner-1", node_id)
    with pytest.raises(ReservedNodeIdError):
        service.delete_node(CONTEXT, "owner-1", node_id)
    assert variables.deleted_nodes == []


def test_delete_node_removes_the_variables_of_a_canvas_node() -> None:
    service, variables = _service()

    service.delete_node(CONTEXT, "owner-1", "llm")

    assert variables.deleted_nodes == [(SCOPE, "llm")]


def test_system_and_conversation_listings_read_their_reserved_nodes() -> None:
    service, variables = _service(DraftOwnerKind.PIPELINE)
    variables.add(SCOPE, _variable("system-1", DraftVariableGroup.SYSTEM), node_id="sys")
    variables.add(SCOPE, _variable("conversation-1", DraftVariableGroup.CONVERSATION), node_id="conversation")
    variables.add(SCOPE, _variable("node-1"), node_id="llm")

    assert [item.id for item in service.list_system(CONTEXT, "owner-1")] == ["system-1"]
    assert [item.id for item in service.list_conversation(CONTEXT, "owner-1")] == ["conversation-1"]
    assert variables.filled == []


def test_a_snippet_lists_no_system_or_conversation_variables() -> None:
    service, variables = _service(DraftOwnerKind.SNIPPET)
    variables.add(SNIPPET_SCOPE, _variable("system-1", DraftVariableGroup.SYSTEM), node_id="sys")
    variables.add(SNIPPET_SCOPE, _variable("conversation-1", DraftVariableGroup.CONVERSATION), node_id="conversation")

    assert service.list_system(CONTEXT, "owner-1") == ()
    assert service.list_conversation(CONTEXT, "owner-1") == ()
    assert variables.filled == []


def test_an_app_gives_defined_conversation_variables_a_draft_value_before_listing() -> None:
    service, variables = _service(DraftOwnerKind.APP)
    variables.add(SCOPE, _variable("conversation-1", DraftVariableGroup.CONVERSATION), node_id="conversation")

    listed = service.list_conversation(CONTEXT, "owner-1")

    assert variables.filled == [(SCOPE, "workflow-1")]
    assert [item.id for item in listed] == ["conversation-1"]


def test_an_app_without_a_draft_workflow_cannot_list_conversation_variables() -> None:
    service, variables = _service(DraftOwnerKind.APP, workflow_id=None)

    with pytest.raises(DraftWorkflowMissingError):
        service.list_conversation(CONTEXT, "owner-1")
    assert variables.filled == []


def test_environment_variables_come_from_the_owner_draft_in_the_workspace() -> None:
    service, variables = _service()
    view = EnvironmentVariableView(
        id="environment-1",
        type="env",
        name="region",
        description="",
        selector=("env", "region"),
        value_type="string",
        value="eu",
        edited=False,
        visible=True,
        editable=True,
    )
    variables.environment[("workspace-1", "workflow-1")] = (view,)

    assert service.environment_variables(CONTEXT, "owner-1") == (view,)
    assert variables.environment_reads == [("workspace-1", "workflow-1", False)]


@pytest.mark.parametrize(
    ("kind", "stored_number_types"),
    [(DraftOwnerKind.APP, False), (DraftOwnerKind.SNIPPET, False), (DraftOwnerKind.PIPELINE, True)],
)
def test_only_a_pipeline_asks_for_stored_number_types(kind: DraftOwnerKind, stored_number_types: bool) -> None:
    service, variables = _service(kind)

    service.environment_variables(CONTEXT, "owner-1")

    assert variables.environment_reads == [("workspace-1", "workflow-1", stored_number_types)]


def test_an_update_edits_without_reading_the_variable_first() -> None:
    service, variables = _service()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")
    patch = DraftVariablePatch(name="renamed", value=None)

    updated = service.update(CONTEXT, "owner-1", "variable-1", patch)

    assert updated.name == "renamed"
    assert variables.updates == [("variable-1", patch)]


@pytest.mark.parametrize("patch", [DraftVariablePatch(name=None, value=0), DraftVariablePatch(name=None, value="")])
def test_a_falsy_value_is_still_an_edit(patch: DraftVariablePatch) -> None:
    service, variables = _service()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")

    service.update(CONTEXT, "owner-1", "variable-1", patch)

    assert variables.updates == [("variable-1", patch)]


def test_a_patch_that_changes_nothing_returns_the_variable_without_writing() -> None:
    service, variables = _service()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")

    unchanged = service.update(CONTEXT, "owner-1", "variable-1", DraftVariablePatch(name=None, value=None))

    assert unchanged == _variable("variable-1")
    assert variables.updates == []


def test_an_update_of_a_missing_variable_is_not_found_before_any_write() -> None:
    service, variables = _service()

    with pytest.raises(DraftVariableNotFoundError):
        service.update(CONTEXT, "owner-1", "missing", DraftVariablePatch(name="renamed", value=None))
    assert variables.updates == []


def test_reset_uses_the_owner_draft_workflow() -> None:
    service, variables = _service()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")

    restored = service.reset(CONTEXT, "owner-1", "variable-1")

    assert restored == _variable("variable-1")
    assert variables.resets == [(SCOPE, "variable-1", "workflow-1")]


def test_reset_reports_a_removed_variable_as_none() -> None:
    service, _ = _service()

    assert service.reset(CONTEXT, "owner-1", "removed") is None


def test_each_operation_resolves_the_owner_once_and_the_draft_workflow_only_when_needed() -> None:
    owners = _owners()
    variables = InMemoryDraftVariables()
    variables.add(SCOPE, _variable("variable-1"), node_id="llm")
    service = DraftVariableService(owner_kind=DraftOwnerKind.APP, owners=owners, variables=variables)

    service.get(CONTEXT, "owner-1", "variable-1")
    service.list_node(CONTEXT, "owner-1", "llm")
    service.list_system(CONTEXT, "owner-1")
    service.update(CONTEXT, "owner-1", "variable-1", DraftVariablePatch(name="renamed", value=None))
    service.delete_node(CONTEXT, "owner-1", "llm")
    service.delete_all(CONTEXT, "owner-1")
    assert owners.lookups == ["owner"] * 6

    owners.lookups.clear()
    service.page(CONTEXT, "owner-1", page=1, limit=20)
    service.reset(CONTEXT, "owner-1", "variable-1")
    service.environment_variables(CONTEXT, "owner-1")
    service.list_conversation(CONTEXT, "owner-1")
    assert owners.lookups == ["owner and draft workflow"] * 4
