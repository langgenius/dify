import os
import time

import pytest

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.workflow.graph_config import WorkflowGraphConfigDict
from core.workflow.node_factory import DefaultWorkflowCodeExecutor, DifyNodeFactory
from core.workflow.node_runtime import build_knowledge_index_files
from core.workflow.system_variables import build_system_variables
from graphon.entities.graph_config import NodeConfigDict
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.graph import Graph
from graphon.node_events import NodeRunResult
from graphon.nodes.base.entities import VariableSelector
from graphon.nodes.code.code_node import CodeNode
from graphon.nodes.code.entities import CodeLanguage, CodeNodeData
from graphon.nodes.code.limits import CodeNodeLimits
from graphon.nodes.code.protocols import CodeExecutorProtocol
from graphon.nodes.start.entities import StartNodeData
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables.types import SegmentType
from tests.e2e_tests.middleware.workflow.nodes.__mock.code_executor import ADDITION_CODE, AdditionExecutor
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.workflow_test_utils import build_test_graph_init_params


@pytest.fixture
def setup_code_executor_mock() -> CodeExecutorProtocol:
    """Supply an isolated addition executor in offline mode and the sandbox adapter otherwise."""
    if os.getenv("MOCK_SWITCH") == "true":
        return AdditionExecutor()
    return DefaultWorkflowCodeExecutor()


def _init_code_node(executor: CodeExecutorProtocol, output_type: SegmentType) -> CodeNode:
    """Build a node that reads two upstream numbers and checks the declared result type."""
    data = CodeNodeData(
        type=BuiltinNodeTypes.CODE,
        title="Code",
        variables=[
            VariableSelector(variable="args1", value_selector=["1", "args1"]),
            VariableSelector(variable="args2", value_selector=["1", "args2"]),
        ],
        code_language=CodeLanguage.PYTHON3,
        code=ADDITION_CODE,
        outputs={"result": CodeNodeData.Output(type=output_type)},
    )
    graph_config = WorkflowGraphConfigDict(
        edges=[{"id": "start-source-code-target", "source": "1", "target": "code"}],
        nodes=[
            NodeConfigDict(id="1", data=StartNodeData(type=BuiltinNodeTypes.START, title="Start")),
            NodeConfigDict(id="code", data=data),
        ],
    )
    init_params = build_test_graph_init_params(
        workflow_id="1",
        graph_config=graph_config,
        tenant_id="1",
        app_id="1",
        user_id="1",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
    )
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(user_id="aaa", files=[]),
        user_inputs={},
        environment_variables=[],
        conversation_variables=[],
    )
    variable_pool.add(["1", "args1"], 1)
    variable_pool.add(["1", "args2"], 2)
    graph_runtime_state = RuntimeState(
        workflow_id="test-workflow", variable_pool=variable_pool, start_at=time.perf_counter()
    )
    node_factory = DifyNodeFactory(
        init_params=init_params,
        runtime_state=graph_runtime_state,
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_knowledge_index_files(),
    )
    Graph.init(graph_config=graph_config, node_factory=node_factory, root_node_id="1")
    return CodeNode(
        node_id="code",
        data=data,
        init_params=init_params,
        runtime_state=graph_runtime_state,
        code_executor=executor,
        code_limits=CodeNodeLimits(
            max_string_length=dify_config.CODE_MAX_STRING_LENGTH,
            max_number=dify_config.CODE_MAX_NUMBER,
            min_number=dify_config.CODE_MIN_NUMBER,
            max_precision=dify_config.CODE_MAX_PRECISION,
            max_depth=dify_config.CODE_MAX_DEPTH,
            max_number_array_length=dify_config.CODE_MAX_NUMBER_ARRAY_LENGTH,
            max_string_array_length=dify_config.CODE_MAX_STRING_ARRAY_LENGTH,
            max_object_array_length=dify_config.CODE_MAX_OBJECT_ARRAY_LENGTH,
        ),
    )


@pytest.mark.parametrize("setup_code_executor_mock", [["none"]], indirect=True)
def test_execute_code(setup_code_executor_mock: CodeExecutorProtocol) -> None:
    """The numeric output contains the sum of the selected inputs."""
    node = _init_code_node(setup_code_executor_mock, SegmentType.NUMBER)

    result = node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.inputs == {"args1": 1, "args2": 2}
    assert result.outputs == {"result": 3}
    assert result.error == ""


@pytest.mark.parametrize("setup_code_executor_mock", [["none"]], indirect=True)
def test_execute_code_output_validator(setup_code_executor_mock: CodeExecutorProtocol) -> None:
    """A string output rejects the same integer sum without publishing it."""
    node = _init_code_node(setup_code_executor_mock, SegmentType.STRING)

    result = node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.inputs == {"args1": 1, "args2": 2}
    assert result.outputs == {}
    assert result.error_type == "OutputValidationError"
    assert result.error == "Output result must be a string, got int instead."
