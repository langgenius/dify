from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _runtime_dependency_bootstrap() -> list[str]:
    """Isolate import checks from optional runtime dependencies without testing their behavior."""
    return [
        "import importlib.util",
        "import types",
        "if importlib.util.find_spec('opentelemetry.sdk') is None:",
        "    sdk_module = types.ModuleType('opentelemetry.sdk')",
        "    sdk_trace_module = types.ModuleType('opentelemetry.sdk.trace')",
        "    sdk_trace_module.ReadableSpan = type('ReadableSpan', (), {})",
        "    sdk_module.trace = sdk_trace_module",
        "    sys.modules['opentelemetry.sdk'] = sdk_module",
        "    sys.modules['opentelemetry.sdk.trace'] = sdk_trace_module",
        "if 'graphon.model_runtime.entities.llm_entities' not in sys.modules:",
        "    graphon_module = types.ModuleType('graphon')",
        "    model_runtime_module = types.ModuleType('graphon.model_runtime')",
        "    entities_module = types.ModuleType('graphon.model_runtime.entities')",
        "    llm_entities_module = types.ModuleType('graphon.model_runtime.entities.llm_entities')",
        "    message_entities_module = types.ModuleType('graphon.model_runtime.entities.message_entities')",
        "    llm_entities_module.LLMResultChunk = type('LLMResultChunk', (), {})",
        "    llm_entities_module.LLMUsage = type('LLMUsage', (), {})",
        "    for name in ('AssistantPromptMessage', 'AudioPromptMessageContent', 'DocumentPromptMessageContent', 'ImagePromptMessageContent', 'PromptMessage', 'PromptMessageContentUnionTypes', 'PromptMessageTool', 'SystemPromptMessage', 'TextPromptMessageContent', 'ToolPromptMessage', 'UserPromptMessage', 'VideoPromptMessageContent'):",
        "        setattr(message_entities_module, name, type(name, (), {}))",
        "    model_providers_module = types.ModuleType('graphon.model_runtime.model_providers')",
        "    model_providers_base_module = types.ModuleType('graphon.model_runtime.model_providers.base')",
        "    llm_provider_module = types.ModuleType('graphon.model_runtime.model_providers.base.large_language_model')",
        "    llm_provider_module.LLMResultAccumulator = type('LLMResultAccumulator', (), {})",
        "    sys.modules['graphon'] = graphon_module",
        "    sys.modules['graphon.model_runtime'] = model_runtime_module",
        "    sys.modules['graphon.model_runtime.entities'] = entities_module",
        "    sys.modules['graphon.model_runtime.entities.llm_entities'] = llm_entities_module",
        "    sys.modules['graphon.model_runtime.entities.message_entities'] = message_entities_module",
        "    sys.modules['graphon.model_runtime.model_providers'] = model_providers_module",
        "    sys.modules['graphon.model_runtime.model_providers.base'] = model_providers_base_module",
        "    sys.modules['graphon.model_runtime.model_providers.base.large_language_model'] = llm_provider_module",
        "    graphon_module.model_runtime = model_runtime_module",
        "    model_runtime_module.entities = entities_module",
        "    model_runtime_module.model_providers = model_providers_module",
        "    entities_module.llm_entities = llm_entities_module",
        "    entities_module.message_entities = message_entities_module",
        "    model_providers_module.base = model_providers_base_module",
        "    model_providers_base_module.large_language_model = llm_provider_module",
        "if 'jsonschema' not in sys.modules:",
        "    jsonschema_module = types.ModuleType('jsonschema')",
        "    jsonschema_exceptions_module = types.ModuleType('jsonschema.exceptions')",
        "    jsonschema_protocols_module = types.ModuleType('jsonschema.protocols')",
        "    jsonschema_validators_module = types.ModuleType('jsonschema.validators')",
        "    class _SchemaError(Exception):",
        "        pass",
        "    class _ValidationError(Exception):",
        "        path = ()",
        "    class _Validator:",
        "        @staticmethod",
        "        def check_schema(schema):",
        "            return None",
        "        def __init__(self, schema):",
        "            self.schema = schema",
        "        def iter_errors(self, value):",
        "            return iter(())",
        "    def _extend(validator, *_args, **_kwargs):",
        "        return validator",
        "    def _validator_for(schema):",
        "        return _Validator",
        "    jsonschema_module.SchemaError = _SchemaError",
        "    jsonschema_exceptions_module.ValidationError = _ValidationError",
        "    jsonschema_protocols_module.Validator = _Validator",
        "    jsonschema_validators_module.extend = _extend",
        "    jsonschema_validators_module.validator_for = _validator_for",
        "    sys.modules['jsonschema'] = jsonschema_module",
        "    sys.modules['jsonschema.exceptions'] = jsonschema_exceptions_module",
        "    sys.modules['jsonschema.protocols'] = jsonschema_protocols_module",
        "    sys.modules['jsonschema.validators'] = jsonschema_validators_module",
    ]


def _run_import_check(
    *,
    blocked_imports: list[str],
    imports: list[str],
    assertions: list[str],
    bootstrap: list[str] | None = None,
) -> None:
    python_path = os.pathsep.join([str(PROJECT_ROOT / "src"), os.environ.get("PYTHONPATH", "")])
    module_aliases = {module_name: module_name.replace(".", "_") for module_name in imports}
    script = "\n".join(
        [
            "import builtins",
            "import importlib",
            "import sys",
            f"blocked_imports = {blocked_imports!r}",
            f"imports = {imports!r}",
            f"module_aliases = {module_aliases!r}",
            f"assertions = {assertions!r}",
            "original_import = builtins.__import__",
            "def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):",
            "    for blocked in blocked_imports:",
            "        if name == blocked or name.startswith(f'{blocked}.'):",
            "            raise ModuleNotFoundError(f'blocked import: {name}')",
            "    return original_import(name, globals, locals, fromlist, level)",
            "builtins.__import__ = guarded_import",
            *(bootstrap or []),
            "namespace = {}",
            "for module_name in imports:",
            "    namespace[module_aliases[module_name]] = importlib.import_module(module_name)",
            "for statement in assertions:",
            "    exec(statement, namespace)",
        ]
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = python_path

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=PROJECT_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def _run_python_script(script: str) -> None:
    python_path = os.pathsep.join([str(PROJECT_ROOT / "src"), os.environ.get("PYTHONPATH", "")])
    env = os.environ.copy()
    env["PYTHONPATH"] = python_path

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=PROJECT_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_dify_agent_root_import_is_client_safe() -> None:
    _run_import_check(
        blocked_imports=[
            "anthropic",
            "dify_agent.adapters.llm",
            "dify_agent.runtime",
            "dify_agent.server",
            "fastapi",
            "google",
            "graphon",
            "openai",
            "pydantic_settings",
            "redis",
        ],
        imports=["dify_agent"],
        assertions=[
            "from dify_agent import Client",
            "assert dify_agent.Client is Client",
            "assert 'Client' in dify_agent.__all__",
        ],
    )


def test_protocol_and_dify_plugin_exports_do_not_import_server_only_modules() -> None:
    _run_import_check(
        blocked_imports=[
            "anthropic",
            "dify_agent.adapters.llm",
            "dify_agent.layers.execution_context.layer",
            "dify_agent.layers.dify_plugin.llm_layer",
            "dify_agent.layers.dify_plugin.tools_layer",
            "dify_agent.layers.knowledge.client",
            "dify_agent.layers.knowledge.layer",
            "dify_agent.layers.output.output_layer",
            "dify_agent.layers.shell.layer",
            "dify_agent.runtime",
            "dify_agent.server",
            "fastapi",
            "google",
            "graphon",
            "openai",
            "pydantic_settings",
            "redis",
            "shellctl.client",
        ],
        imports=[
            "dify_agent.protocol",
            "dify_agent.layers.execution_context",
            "dify_agent.layers.dify_plugin",
            "dify_agent.layers.knowledge",
            "dify_agent.layers.output",
            "dify_agent.layers.shell",
        ],
        assertions=[
            "assert hasattr(dify_agent_protocol, 'CreateRunRequest')",
            "assert hasattr(dify_agent_layers_execution_context, 'DifyExecutionContextLayerConfig')",
            "assert hasattr(dify_agent_layers_dify_plugin, 'DifyPluginLLMLayerConfig')",
            "assert hasattr(dify_agent_layers_knowledge, 'DifyKnowledgeBaseLayerConfig')",
            "assert hasattr(dify_agent_layers_output, 'DifyOutputLayerConfig')",
            "assert hasattr(dify_agent_layers_shell, 'DifyShellLayerConfig')",
        ],
    )


def test_plugin_tools_and_agent_stub_protocol_are_core_only() -> None:
    _run_import_check(
        blocked_imports=[
            "dify_agent.agent_stub.server",
            "dify_agent.server",
            "fastapi",
            "jwcrypto",
            "graphon",
            "jsonschema",
            "pydantic_settings",
            "redis",
        ],
        imports=[
            "dify_agent.agent_stub.protocol.agent_stub",
            "dify_agent.layers.dify_plugin.tools_layer",
        ],
        assertions=[
            "assert dify_agent_agent_stub_protocol_agent_stub.is_safe_dify_file_uri('/files/upload?sign=1')",
            "assert hasattr(dify_agent_layers_dify_plugin_tools_layer, 'Toolset')",
        ],
    )


def test_runtime_does_not_import_agent_stub_server_dependencies() -> None:
    _run_import_check(
        blocked_imports=[
            "dify_agent.agent_stub.server",
            "dify_agent.server",
            "fastapi",
            "jwcrypto",
        ],
        imports=["dify_agent.runtime.modules"],
        assertions=["assert 'tools' in dify_agent_runtime_modules.REGISTRY"],
        bootstrap=_runtime_dependency_bootstrap(),
    )


def test_agent_cli_help_import_is_client_safe() -> None:
    _run_import_check(
        blocked_imports=[
            "dify_agent.server",
            "dify_agent.agent_stub.server",
            "fastapi",
            "jwcrypto",
            "pydantic_settings",
            "redis",
        ],
        imports=[
            "dify_agent.agent_stub.protocol",
            "dify_agent.layers._agent_cli_help",
            "dify_agent.agent_stub.shell_env",
            "dify_agent.layers.shell.layer",
        ],
        assertions=[
            "assert hasattr(dify_agent_agent_stub_protocol, 'AgentStubConnectRequest')",
            "assert hasattr(dify_agent_layers__agent_cli_help, 'render_agent_stub_cli_help')",
            "assert hasattr(dify_agent_agent_stub_shell_env, 'build_shell_agent_stub_env')",
            "assert hasattr(dify_agent_layers_shell_layer, 'Capability')",
        ],
        bootstrap=_runtime_dependency_bootstrap(),
    )


def test_agent_cli_help_render_does_not_load_server_or_cli_modules() -> None:
    blocked_modules = [
        "dify_agent.server",
        "dify_agent.agent_stub.server",
        "fastapi",
        "jwcrypto",
        "pydantic_settings",
        "redis",
    ]
    script = "\n".join(
        [
            "import importlib",
            "import sys",
            f"blocked_modules = {blocked_modules!r}",
            'module = importlib.import_module("dify_agent.layers._agent_cli_help")',
            'help_text = module.render_agent_stub_cli_help(("config",))',
            'assert "Inspect or update Agent Soul-backed config assets" in help_text',
            'assert "typer" not in sys.modules',
            'assert "click" not in sys.modules',
            "loaded_blocked = sorted(",
            "    name",
            "    for name in sys.modules",
            '    if any(name == blocked or name.startswith(f"{blocked}.") for blocked in blocked_modules)',
            ")",
            "assert loaded_blocked == [], loaded_blocked",
        ]
    )
    _run_python_script(script)


def test_shellctl_client_imports_do_not_import_server_modules() -> None:
    _run_import_check(
        blocked_imports=[
            "aiosqlite",
            "fastapi",
            "sqlalchemy",
            "sqlmodel",
            "uvicorn",
        ],
        imports=["shellctl", "shellctl.client", "shellctl.shared"],
        assertions=[
            "assert hasattr(shellctl, 'ShellctlClient')",
            "assert hasattr(shellctl_client, 'ShellctlClient')",
            "assert hasattr(shellctl_shared, 'JobResult')",
        ],
    )


def test_server_settings_import_does_not_import_agent_stub_app() -> None:
    try:
        __import__("pydantic_settings")
        __import__("jwcrypto")
    except ModuleNotFoundError:
        pytest.skip("server extras are not installed in this environment")

    _run_import_check(
        blocked_imports=["dify_agent.agent_stub.server.app"],
        imports=["dify_agent.server.settings"],
        assertions=["assert hasattr(dify_agent_server_settings, 'ServerSettings')"],
    )
