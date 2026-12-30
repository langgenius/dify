"""External node contracts use real typed variable segments and graph DTOs."""

import pytest

from adapters.external_agents.workflow_node import (
    ExternalAgentNodeData,
    ensure_supported_workflow_owner,
    task_parts,
)
from core.app.entities.app_invoke_entities import DifyRunContext
from core.workflow.file_reference import build_file_reference
from graphon.enums import BuiltinNodeTypes
from graphon.file import File
from graphon.file.enums import FileTransferMethod
from graphon.runtime import VariablePool
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, load_into_variable_pool
from services.external_agents.io_contracts import ExternalIOError
from services.external_agents.runtime_contracts import RuntimeError
from tests.helpers.external_agent_node import ExternalAgentNode
from tests.helpers.node_factory import resolve_workflow_node_class
from tests.helpers.workflow_entry import WorkflowEntry


@pytest.mark.parametrize("fully_qualified", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_single_step_task_uses_editor_input_instead_of_cached_value(fully_qualified: bool, cached: bool) -> None:
    node_id = "1794901182883"
    source_id = "1794901172081"
    task = f"把 {{{{#{source_id}.input#}}}} 翻译成英文"
    data = ExternalAgentNodeData(agent_task=task)
    mapping = ExternalAgentNode.extract_variable_selector_to_variable_mapping(
        graph_config={}, config={"id": node_id, "data": data}
    )
    input_key = f"{node_id}.#{source_id}.input#" if fully_qualified else f"#{source_id}.input#"
    inputs = {input_key: "四项接口反馈已完成源码修复"}
    pool = VariablePool()
    if cached:
        pool.add((source_id, "input"), "旧输入")

    load_into_variable_pool(DUMMY_VARIABLE_LOADER, pool, mapping, inputs)
    WorkflowEntry.mapping_user_inputs_to_variable_pool(
        variable_mapping=mapping, user_inputs=inputs, variable_pool=pool, tenant_id="tenant"
    )

    assert task_parts(task, pool) == (
        {"text": "把 "},
        {"text": "四项接口反馈已完成源码修复"},
        {"text": " 翻译成英文"},
    )


@pytest.mark.parametrize("fully_qualified", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_single_step_nested_task_input_preserves_cached_siblings(fully_qualified: bool, cached: bool) -> None:
    task = "Translate {{#source.payload.message#}}"
    data = ExternalAgentNodeData(agent_task=task)
    mapping = ExternalAgentNode.extract_variable_selector_to_variable_mapping(
        graph_config={}, config={"id": "agent", "data": data}
    )
    input_key = "agent.#source.payload.message#" if fully_qualified else "#source.payload.message#"
    inputs = {input_key: "新输入"}
    pool = VariablePool()
    if cached:
        pool.add(("source", "payload"), {"message": "旧输入", "sibling": "preserved"})

    load_into_variable_pool(DUMMY_VARIABLE_LOADER, pool, mapping, inputs)
    WorkflowEntry.mapping_user_inputs_to_variable_pool(
        variable_mapping=mapping, user_inputs=inputs, variable_pool=pool, tenant_id="tenant"
    )

    assert task_parts(task, pool) == ({"text": "Translate "}, {"text": "新输入"})
    payload = pool.get(("source", "payload"))
    assert payload is not None
    assert payload.value == {"message": "新输入", **({"sibling": "preserved"} if cached else {})}


def test_single_step_task_without_editor_input_or_cached_value_still_fails() -> None:
    task = "Translate {{#source.input#}}"
    data = ExternalAgentNodeData(agent_task=task)
    mapping = ExternalAgentNode.extract_variable_selector_to_variable_mapping(
        graph_config={}, config={"id": "agent", "data": data}
    )
    pool = VariablePool()
    load_into_variable_pool(DUMMY_VARIABLE_LOADER, pool, mapping, {})

    with pytest.raises(ValueError, match="not found in user inputs"):
        WorkflowEntry.mapping_user_inputs_to_variable_pool(
            variable_mapping=mapping, user_inputs={}, variable_pool=pool, tenant_id="tenant"
        )
    assert pool.get(("source", "input")) is None
    with pytest.raises(RuntimeError) as failure:
        task_parts(task, pool)
    assert failure.value.code == "input_variable_missing"


def test_task_rendering_preserves_typed_files_array_order_and_json_text() -> None:
    pool = VariablePool()
    first = File(type="document", transfer_method=FileTransferMethod.LOCAL_FILE, related_id="first", filename="a.pdf")
    second = File(
        type="document",
        transfer_method=FileTransferMethod.REMOTE_URL,
        reference=build_file_reference(record_id="second"),
        filename="b.txt",
        remote_url="https://example.com/b.txt",
    )
    pool.add(("source", "documents"), [first, second, first])
    pool.add(("source", "flags"), {"enabled": False, "values": [0, ""]})
    assert task_parts("Read {{#source.documents#}} {{#source.flags#}}", pool) == (
        {"text": "Read "},
        {"fileRef": {"file_id": "first", "kind": "upload"}},
        {"fileRef": {"file_id": "second", "kind": "upload"}},
        {"fileRef": {"file_id": "first", "kind": "upload"}},
        {"text": " "},
        {"text": '{"enabled":false,"values":[0,""]}'},
    )


def test_task_rejects_a_link_file_without_a_stored_reference() -> None:
    pool = VariablePool()
    pool.add(
        ("source", "document"),
        File(
            type="document",
            transfer_method=FileTransferMethod.REMOTE_URL,
            remote_url="https://example.com/unmaterialized.txt",
        ),
    )

    with pytest.raises(RuntimeError) as failure:
        task_parts("Read {{#source.document#}}", pool)

    assert failure.value.code == "invalid_file_reference"


def test_nested_file_dict_and_nonfinite_cannot_be_rendered_as_task_text() -> None:
    pool = VariablePool()
    pool.add(("source", "object"), {"nested": [{"dify_model_identity": "__dify__file__", "url": "secret"}]})
    with pytest.raises(ExternalIOError, match="explicit typed"):
        task_parts("{{#source.object#}}", pool)
    pool.add(("source", "number"), float("nan"))
    with pytest.raises(ExternalIOError, match="finite"):
        task_parts("{{#source.number#}}", pool)


def test_external_kind_never_falls_back_to_v1_and_unknown_kind_is_rejected() -> None:
    data = ExternalAgentNodeData(type="agent", version="2", agent_node_kind="external_a2a")
    assert (
        resolve_workflow_node_class(node_type=BuiltinNodeTypes.AGENT, node_version="2", node_data=data)
        is ExternalAgentNode
    )
    with pytest.raises(ValueError, match="Unsupported Agent"):
        resolve_workflow_node_class(
            node_type=BuiltinNodeTypes.AGENT, node_version="2", node_data={"agent_node_kind": "future_unknown"}
        )


def test_external_generic_retry_and_typed_default_coercion_are_rejected() -> None:
    with pytest.raises(ValueError, match="generic node retries"):
        ExternalAgentNodeData(agent_task="Task", retry_config={"retry_enabled": True})
    with pytest.raises(ValueError, match="does not match"):
        ExternalAgentNodeData(
            agent_declared_outputs=[{"name": "count", "type": "number"}],
            default_value=[{"key": "count", "type": "number", "value": "1"}],
        )
    with pytest.raises(ValueError, match="non-file"):
        ExternalAgentNodeData(
            agent_declared_outputs=[{"name": "report", "type": "file"}],
            default_value=[{"key": "report", "type": "string", "value": "https://example.com"}],
        )
    data = ExternalAgentNodeData(
        agent_declared_outputs=[{"name": "accepted", "type": "boolean"}],
        default_value=[{"key": "accepted", "type": "boolean", "value": False}],
    )
    assert data.default_value_dict == {"accepted": False}


def test_cross_app_workflow_tool_fails_as_unsupported_profile_before_any_io() -> None:
    from tests.workflow_test_utils import build_test_run_context

    context = DifyRunContext.model_validate(build_test_run_context(app_id="source")["_dify"])
    tool = context.model_copy(update={"workflow_tool_invocation_id": "server-created-frame"})
    with pytest.raises(RuntimeError) as failure:
        ensure_supported_workflow_owner(tool, "root-app")
    assert failure.value.code == "unsupported_profile"
    ensure_supported_workflow_owner(context, "root-app")  # ordinary Workflow/Chatflow is unaffected
    ensure_supported_workflow_owner(tool, "source")
