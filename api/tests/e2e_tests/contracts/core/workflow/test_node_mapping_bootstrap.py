import os
import subprocess
import sys
import textwrap
from pathlib import Path


def test_moved_core_nodes_resolve_after_importing_production_entrypoints() -> None:
    api_root = Path(__file__).resolve().parents[5]

    # `PYTHONSAFEPATH=1` enables Python's safe-path mode, which suppresses the
    # usual implicit insertion of the working directory into `sys.path`.
    # Set `PYTHONPATH` explicitly so this subprocess test stays deterministic in
    # both CI and local shells that may export `PYTHONSAFEPATH`.
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(api_root) if not existing_pythonpath else os.pathsep.join([str(api_root), existing_pythonpath])
    )
    env["PYTHONSAFEPATH"] = "1"
    script = textwrap.dedent(
        """
        import sys
        from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
        from services.workflow.node_schemas import (
            get_node_type_classes_mapping,
            resolve_workflow_node_class,
        )
        from core.workflow.nodes.agent.authoring import AgentSchema
        from core.workflow.nodes.agent_v2.authoring import DifyAgentSchema
        from graphon.enums import BuiltinNodeTypes
        from graphon.nodes.base.node import Node
        from services import workflow_service
        from services.rag_pipeline import rag_pipeline

        catalog = get_node_type_classes_mapping()
        assert "tests.helpers.node_factory" not in sys.modules

        expected = (
            BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL,
            KNOWLEDGE_INDEX_NODE_TYPE,
            BuiltinNodeTypes.DATASOURCE,
        )

        for node_type in expected:
            assert node_type in catalog, node_type
            resolved = resolve_workflow_node_class(node_type=node_type, node_version="1")
            assert not issubclass(resolved, Node)

        assert resolve_workflow_node_class(
            node_type=BuiltinNodeTypes.AGENT,
            node_version="2",
        ) is DifyAgentSchema
        assert resolve_workflow_node_class(
            node_type=BuiltinNodeTypes.AGENT,
            node_version="2",
            node_data={"type": "agent", "version": "2"},
        ) is AgentSchema
        assert resolve_workflow_node_class(
            node_type=BuiltinNodeTypes.AGENT,
            node_version="2",
            node_data={"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
        ) is DifyAgentSchema
        """
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=api_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
