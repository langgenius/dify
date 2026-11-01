from __future__ import annotations

import tomllib
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]

CLIENT_SHARED_DTO_DEPENDENCIES = {
    "httpx==0.28.1",
    "httpx2>=2.5.0,<3.0.0",
    "pydantic>=2.12.5,<2.13; python_version < '3.15'",
    "pydantic>=2.14,<2.15; python_version >= '3.15'",
    "pydantic-ai-harness>=0.78.0,<0.79.0",
    "pydantic-ai-slim==2.78.0",
    "typing-extensions>=4.12.2,<5.0.0",
}

SERVER_RUNTIME_DEPENDENCIES = {
    "browser-use>=0.13.6,<0.13.10; python_version < '3.15'",
    "e2b>=2.55.1,<3.0.0",
    "fastapi==0.136.0",
    "graphon==0.9.0",
    "grpcio>=1.60.0,<2.0.0",
    "h2>=4.0.0,<5.0.0",
    "jsonschema>=4.23.0,<5.0.0",
    "jwcrypto>=1.5.6,<2",
    "logfire[fastapi,httpx,redis]>=4.37.0,<5.0.0",
    "openshell>=0.1.3,<0.2.0",
    "pillow>=13.0.0,<14",
    "pydantic-ai-harness[browser-use]>=0.78.0,<0.79.0; python_version < '3.15'",
    "pydantic-ai-slim[anthropic,google,openai]==2.78.0",
    "pydantic-settings>=2.12.0,<3.0.0",
    "redis>=7.4.0,<8.0.0",
    "referencing>=0.37.0,<0.38.0",
    "uvicorn[standard]==0.46.0",
    "websockets>=15.0,<17.0",
}

DEV_DEPENDENCIES = {
    "coverage[toml]>=7.10.7",
    "fakeredis[lua]>=2.31.0",
    "pyrefly>=1.2.0",
    "pytest>=9.0.3",
    "pytest-examples>=0.0.18",
    "pytest-mock>=3.14.0",
    "ruff>=0.15.11",
    "types-grpcio>=1.60.0",
    "types-protobuf>=4.25.0",
}

# browser-use 0.13.x hard-pins LLM SDKs and pillow 12.x that contradict the
# pydantic-ai-slim[anthropic,google,openai] 2.78.0 floors and the pillow CVE
# floor; these overrides lift the pins (see pyproject [tool.uv] comments).
# Dropping any of them makes the server extra unresolvable.
UV_OVERRIDE_DEPENDENCIES = {
    "anthropic>=1.9.0",
    "google-auth>=2.56.0",
    "google-genai>=2.25.0",
    "openai>=3.19.0",
    "pillow>=13.0.0",
    "pypdf>=6.21.2",
}


def _read_pyproject():
    return tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_project_dependencies_split_client_and_server_requirements() -> None:
    pyproject = _read_pyproject()
    project = pyproject["project"]

    assert set(project["dependencies"]) == CLIENT_SHARED_DTO_DEPENDENCIES
    assert set(project["optional-dependencies"]["server"]) == SERVER_RUNTIME_DEPENDENCIES
    assert set(pyproject["dependency-groups"]["dev"]) == DEV_DEPENDENCIES
    assert set(pyproject["tool"]["uv"]["override-dependencies"]) == UV_OVERRIDE_DEPENDENCIES


def test_default_package_discovery_excludes_example_packages() -> None:
    pyproject = _read_pyproject()
    find_config = pyproject["tool"]["setuptools"]["packages"]["find"]

    assert find_config["where"] == ["src"]
    assert "shellctl*" in find_config["include"]
    assert "shellctl_runtime*" not in find_config["include"]
    assert "agenton_examples*" not in find_config["include"]
    assert "dify_agent_examples*" not in find_config["include"]


def test_project_declares_console_scripts() -> None:
    pyproject = _read_pyproject()
    scripts = pyproject["project"]["scripts"]

    assert scripts["dify-agent-stub-server"] == "dify_agent.agent_stub.server.cli:main"
    assert "dify-agent" not in scripts
    assert "shellctl" not in scripts
    assert "shellctl-sanitize-pty" not in scripts
    assert "shellctl-runner-exit" not in scripts
