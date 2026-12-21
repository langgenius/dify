import json
from dataclasses import replace
from datetime import datetime

import pytest

from constants import DEFAULT_FILE_NUMBER_LIMITS
from enums import WorkflowKind
from errors.workflow import NodeNotFoundError, WorkflowDataError
from graphon.enums import BuiltinNodeTypes
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.variable_contracts import conversation_variable_values, environment_variable_values


@pytest.fixture
def snapshot() -> WorkflowSnapshot:
    created = datetime(2026, 1, 1)
    return WorkflowSnapshot(
        id="workflow",
        tenant_id="tenant",
        app_id="app",
        version="draft",
        graph="",
        type="workflow",
        kind=None,
        version_number=None,
        marked_name="",
        marked_comment="",
        hash="",
        features="",
        environment_variables="",
        conversation_variables="",
        rag_pipeline_variables="",
        created_by="account",
        created_at=created,
        updated_by=None,
        updated_at=created,
    )


@pytest.mark.parametrize("kind", list(WorkflowKind))
def test_snapshot_reads_all_persisted_workflow_kinds(snapshot: WorkflowSnapshot, kind: WorkflowKind) -> None:
    assert replace(snapshot, kind=kind.value).kind_or_standard == kind.value
    assert snapshot.kind_or_standard == WorkflowKind.STANDARD.value


@pytest.mark.parametrize("invalid", ["", "pipeline"])
def test_snapshot_rejects_invalid_persisted_kind(snapshot: WorkflowSnapshot, invalid: str) -> None:
    with pytest.raises(ValueError, match="invalid workflow kind"):
        _ = replace(snapshot, kind=invalid).kind_or_standard


def test_snapshot_upgrades_legacy_upload_settings_without_rewriting_storage(snapshot: WorkflowSnapshot) -> None:
    legacy = {"file_upload": {"image": {"enabled": True}}, "opening_statement": "Welcome"}
    workflow = replace(snapshot, features=json.dumps(legacy))

    assert workflow.features_dict == {
        "file_upload": {
            "enabled": True,
            "number_limits": DEFAULT_FILE_NUMBER_LIMITS,
            "allowed_file_upload_methods": ["remote_url", "local_file"],
            "allowed_file_types": ["image"],
            "allowed_file_extensions": [],
        },
        "opening_statement": "Welcome",
    }
    assert json.loads(workflow.features) == legacy


@pytest.mark.parametrize(
    "features", [{"file_upload": {"image": {"enabled": False}}}, {"file_upload": {"enabled": True}}, {"other": True}]
)
def test_snapshot_preserves_unrelated_feature_settings(snapshot: WorkflowSnapshot, features: dict[str, object]) -> None:
    assert replace(snapshot, features=json.dumps(features)).features_dict == features
    assert snapshot.features_dict == {}


def test_snapshot_reads_inputs_and_nested_nodes_from_the_saved_graph(snapshot: WorkflowSnapshot) -> None:
    variable = {"type": "text-input", "variable": "topic", "label": "Topic"}
    start = {"id": "start", "data": {"type": "start", "variables": [variable]}}
    nested = {"id": "nested", "isInLoop": True, "loop_id": "loop", "data": {"type": "code"}}
    workflow = replace(snapshot, graph=json.dumps({"nodes": [None, {"id": 7}, start, nested]}))

    assert workflow.user_input_form() == [variable]
    assert workflow.user_input_form(to_old_structure=True) == [{"text-input": variable}]
    assert list(workflow.walk_nodes()) == [("start", start["data"]), ("nested", nested["data"])]
    assert list(workflow.walk_nodes(BuiltinNodeTypes.CODE)) == [("nested", nested["data"])]
    assert workflow.get_enclosing_node_type_and_id(workflow.get_node_config_by_id("nested")) == (
        BuiltinNodeTypes.LOOP,
        "loop",
    )
    assert workflow.get_enclosing_node_type_and_id(start) is None
    with pytest.raises(NodeNotFoundError):
        workflow.get_node_config_by_id("deleted")


@pytest.mark.parametrize(
    "graph",
    [
        "",
        "{}",
        '{"nodes":[]}',
        '{"nodes":[{"data":{"type":"end"}}]}',
        '{"nodes":[{"data":{"type":"start","variables":{}}}]}',
    ],
)
def test_snapshot_missing_start_inputs_produce_an_empty_form(snapshot: WorkflowSnapshot, graph: str) -> None:
    assert replace(snapshot, graph=graph).user_input_form() == []


def test_snapshot_reports_an_unreadable_graph_before_node_lookup(snapshot: WorkflowSnapshot) -> None:
    with pytest.raises(WorkflowDataError, match="workflow graph not found"):
        snapshot.get_node_config_by_id("start")
    with pytest.raises(WorkflowDataError, match="nodes not found"):
        replace(snapshot, graph='{"edges":[]}').get_node_config_by_id("start")
    with pytest.raises(WorkflowDataError, match="nodes not found"):
        list(snapshot.walk_nodes())


def test_snapshot_distinguishes_an_iteration_child_from_a_broken_parent_reference() -> None:
    assert WorkflowSnapshot.get_enclosing_node_type_and_id({"isInIteration": True, "iteration_id": "iter"}) == (
        BuiltinNodeTypes.ITERATION,
        "iter",
    )
    for node in [{"isInLoop": True}, {"isInIteration": True, "iteration_id": 7}]:
        with pytest.raises(WorkflowDataError, match="invalid graph"):
            WorkflowSnapshot.get_enclosing_node_type_and_id(node)


def test_snapshot_decodes_variables_in_their_original_namespace(snapshot: WorkflowSnapshot) -> None:
    stored = json.dumps({"v": {"name": "topic", "value_type": "string", "value": "science"}})
    pipeline_input = {"variable": "source", "type": "text-input", "label": "Source", "belong_to_node_id": "shared"}
    workflow = replace(
        snapshot,
        environment_variables=stored,
        conversation_variables=stored,
        rag_pipeline_variables=json.dumps({"source": pipeline_input}),
    )

    (environment,) = environment_variable_values(workflow)
    (conversation,) = conversation_variable_values(workflow)
    assert (list(environment.selector), environment.value) == (["env", "topic"], "science")
    assert (list(conversation.selector), conversation.value) == (["conversation", "topic"], "science")
    (pipeline,) = workflow.rag_pipeline_variable_values
    assert {key: pipeline[key] for key in pipeline_input} == pipeline_input
    assert environment_variable_values(snapshot) == []
    assert conversation_variable_values(snapshot) == []
    assert snapshot.rag_pipeline_variable_values == []
