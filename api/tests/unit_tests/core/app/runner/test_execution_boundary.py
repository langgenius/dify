"""Production API code may validate graphs and handle callbacks, but only Runner executes them."""

import ast
from pathlib import Path

API = Path(__file__).resolve().parents[5]
RETIRED = {
    "core.workflow.workflow_entry",
    "core.workflow.node_factory",
    "services.workflow_run_agg",
    "services.workflow_persistence",
    "adapters.app_runner.local_runtime",
    "adapters.app_runner.embedded_application",
    "tasks.app_generate.workflow_execute_task",
    "core.app.apps.workflow_app_runner",
    "core.app.apps.workflow.app_runner",
    "core.app.apps.advanced_chat.app_runner",
}


def test_api_has_no_graph_driver_or_node_implementations() -> None:
    violations = []
    for module in RETIRED:
        assert not API.joinpath(*module.split(".")).with_suffix(".py").exists(), module
    for package in ("adapters", "controllers", "core", "extensions", "repositories", "services", "tasks"):
        for path in (API / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if not any(key in text for key in ("graphon", "dify_runner", "tests.helpers", *RETIRED)):
                continue
            tree = ast.parse(text)
            imports = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    prefix = f"{node.module}." if isinstance(node, ast.ImportFrom) and node.module else ""
                    for alias in node.names:
                        symbol = prefix + alias.name
                        imports[alias.asname or alias.name] = symbol
                        if (
                            symbol.startswith(("tests.helpers.", "graphon.engine.layer.", "graphon.dsl.node_factory."))
                            or any(symbol == m or symbol.startswith(m + ".") for m in RETIRED)
                            or symbol
                            in {
                                "graphon.GraphEngine",
                                "graphon.engine.Engine",
                                "graphon.engine.engine.Engine",
                                "graphon.engine.command.RedisChannel",
                                "dify_runner_core.node_factory.RunnerNodeFactory",
                                "graphon.engine.GraphEngine",
                                "graphon.graph.Graph",
                                "dify_runner_core.node_factory.create_node",
                                "dify_runner_core.node_factory.chat_engine",
                                "dify_runner_core.node_factory.restore_engine",
                            }
                        ):
                            violations.append((path.relative_to(API), node.lineno, symbol))
            for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
                for base in cls.bases:
                    name = ast.unparse(base.value if isinstance(base, ast.Subscript) else base)
                    root, _, rest = name.partition(".")
                    qualified = ".".join(filter(None, (imports.get(root, root), rest)))
                    if qualified.startswith("graphon.") and qualified.endswith("Node"):
                        violations.append((path.relative_to(API), cls.lineno, cls.name))
    assert not violations, violations
