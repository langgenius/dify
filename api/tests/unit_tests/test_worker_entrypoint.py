import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.helpers.unit.worker_entrypoint import worker_configuration


@pytest.fixture
def development_worker_configuration(tmp_path: Path) -> Callable[[dict[str, str]], subprocess.CompletedProcess[str]]:
    """Record the development launcher's Celery arguments without starting a worker."""
    executable = tmp_path / "uv"
    executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    executable.chmod(0o755)
    launcher = Path(__file__).resolve().parents[3] / "dev" / "start-worker"

    def configure(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(launcher)],
            env={"PATH": f"{tmp_path}{os.pathsep}{os.defpath}", **environment},
            capture_output=True,
            text=True,
            check=False,
        )

    return configure


@pytest.mark.parametrize("edition", ["COMMUNITY", "ENTERPRISE", "CLOUD"])
@pytest.mark.parametrize("launcher", ["docker", "development"])
def test_default_worker_queue_sets_consume_human_input_tasks(
    edition: str,
    launcher: str,
    development_worker_configuration: Callable[[dict[str, str]], subprocess.CompletedProcess[str]],
) -> None:
    configure = worker_configuration if launcher == "docker" else development_worker_configuration
    selected = configure({"DEPLOYMENT_EDITION": edition})
    assert selected.returncode == 0, selected.stderr
    assert {"human_input_delivery", "human_input_contact_sync"} <= set(selected.stdout.splitlines()[-1].split(","))


@pytest.mark.parametrize("edition", [None, "COMMUNITY", "ENTERPRISE", "CLOUD"])
@pytest.mark.parametrize("launcher", ["docker", "development"])
def test_default_knowledge_fs_queue_is_limited_to_enterprise_and_cloud(
    edition: str | None,
    launcher: str,
    development_worker_configuration: Callable[[dict[str, str]], subprocess.CompletedProcess[str]],
) -> None:
    """Resolve both launchers without a queue override and verify their edition-specific subscriptions."""
    configure = worker_configuration if launcher == "docker" else development_worker_configuration
    selected = configure({"DEPLOYMENT_EDITION": edition} if edition else {})
    assert selected.returncode == 0, selected.stderr
    queues = selected.stdout.splitlines()[-1].split(",")
    expected = ["knowledge_fs_lifecycle"] if edition in {"ENTERPRISE", "CLOUD"} else []
    assert [name for name in queues if name.startswith("knowledge_fs_")] == expected


@pytest.mark.parametrize("edition", ["COMMUNITY", "ENTERPRISE", "CLOUD"])
@pytest.mark.parametrize("queue", [None, "ops_trace", "tracing-upgrade"])
def test_default_worker_consumes_configured_trace_queue_without_legacy_queue(edition: str, queue: str | None) -> None:
    environment = {"DEPLOYMENT_EDITION": edition}
    if queue is not None:
        environment["OPS_TRACE_QUEUE"] = queue
    selected = worker_configuration(environment)
    assert selected.returncode == 0, selected.stderr
    queues = selected.stdout.splitlines()[-1].split(",")
    expected = queue or "ops_trace_v2"
    assert expected in queues
    if expected != "ops_trace":
        assert "ops_trace" not in queues


@pytest.mark.parametrize("enabled", ["false", "true"])
@pytest.mark.parametrize("queue", [None, "workspace-a.external-agents"])
def test_external_worker_uses_container_queue_and_preserves_shared_admission_flag(
    enabled: str,
    queue: str | None,
) -> None:
    environment = {
        "MODE": "external_agent_worker",
        "EXTERNAL_AGENTS_ENABLED": enabled,
        "CELERY_QUEUES": "generic-default",
        "CELERY_WORKER_POOL": "gevent",
        "CELERY_PREFETCH_MULTIPLIER": "8",
    }
    if queue is not None:
        environment["EXTERNAL_AGENTS_QUEUE"] = queue
    selected = worker_configuration(environment, include_worker_environment=True)
    assert selected.returncode == 0, selected.stderr
    assert selected.stdout.splitlines()[-5:] == ["worker", enabled, "prefork", "1", queue or "external_agents"]
    assert selected.stdout.splitlines()[-6] == "external_agent_celery_entrypoint.celery"


@pytest.mark.parametrize(
    ("control_queue", "worker_queues", "expected"),
    [
        ("", None, "external_agents"),
        (" \t ", None, "external_agents"),
        ("external_agents", None, "external_agents"),
        (" \texternal_agents_control  ", None, "external_agents_control,external_agents"),
        ("external_agents_control", "external_agents", "external_agents"),
        ("external_agents_control", "external_agents_control", "external_agents_control"),
        (
            "external_agents_control",
            " external_agents ,\texternal_agents_control\n,external_agents, external_agents_control ",
            "external_agents,external_agents_control",
        ),
    ],
)
def test_external_worker_resolves_control_and_execution_queues(
    control_queue: str, worker_queues: str | None, expected: str
) -> None:
    environment = {"MODE": "external_agent_worker", "EXTERNAL_AGENTS_CONTROL_QUEUE": control_queue}
    if worker_queues is not None:
        environment["CELERY_WORKER_QUEUES"] = worker_queues
    selected = worker_configuration(environment)
    assert selected.returncode == 0, selected.stderr
    assert selected.stdout.splitlines()[-1] == expected


@pytest.mark.parametrize(
    "worker_queues",
    [
        "dataset",
        "external_agents,dataset",
        "",
        ",external_agents",
        "external_agents,",
        "external_agents, ,external_agents",
    ],
)
def test_external_worker_rejects_queues_outside_its_task_catalog(worker_queues: str) -> None:
    selected = worker_configuration(
        {
            "MODE": "external_agent_worker",
            "EXTERNAL_AGENTS_CONTROL_QUEUE": "external_agents_control",
            "CELERY_WORKER_QUEUES": worker_queues,
        }
    )
    assert selected.returncode == 1
    assert "Invalid CELERY_WORKER_QUEUES entry" in selected.stderr
    assert "Use only external_agents_control or external_agents" in selected.stderr


def test_ordinary_worker_keeps_existing_celery_application_bootstrap() -> None:
    """The dedicated isolation profile cannot change ordinary worker startup."""
    selected = worker_configuration(
        {"MODE": "worker", "EXTERNAL_AGENTS_ENABLED": "false"}, include_worker_environment=True
    )
    assert selected.returncode == 0, selected.stderr
    assert selected.stdout.splitlines()[-6] == "celery_entrypoint.celery"


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, ["2000", "--max-memory-per-child", "1048576"]),
        ({"MAX_TASKS_PER_CHILD": "17"}, ["17", "--max-memory-per-child", "1048576"]),
        (
            {
                "MAX_TASKS_PER_CHILD": "17",
                "EXTERNAL_AGENTS_MAX_TASKS_PER_CHILD": "123",
                "EXTERNAL_AGENTS_MAX_MEMORY_PER_CHILD": "900000",
            },
            ["123", "--max-memory-per-child", "900000"],
        ),
        ({"EXTERNAL_AGENTS_MAX_MEMORY_PER_CHILD": "0"}, ["2000"]),
    ],
)
def test_external_worker_recycling_policy(environment: dict[str, str], expected: list[str]) -> None:
    """Empty scanners cannot exhaust the generic 50-task recycle limit."""
    result = worker_configuration({"MODE": "external_agent_worker", **environment}, include_recycling=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-len(expected) :] == expected


@pytest.mark.parametrize("variable", ["EXTERNAL_AGENTS_MAX_TASKS_PER_CHILD", "EXTERNAL_AGENTS_MAX_MEMORY_PER_CHILD"])
@pytest.mark.parametrize("value", ["-1", "abc", "1.5"])
def test_external_worker_rejects_invalid_recycle_limits(variable: str, value: str) -> None:
    result = worker_configuration({"MODE": "external_agent_worker", variable: value}, include_recycling=True)
    assert result.returncode != 0
    assert "External Agent max" in result.stderr


def test_external_worker_rejects_zero_task_recycle_limit() -> None:
    result = worker_configuration(
        {"MODE": "external_agent_worker", "EXTERNAL_AGENTS_MAX_TASKS_PER_CHILD": "0"},
        include_recycling=True,
    )
    assert result.returncode != 0
    assert "max tasks per child must be a positive integer" in result.stderr


def test_ordinary_worker_recycling_remains_unchanged() -> None:
    result = worker_configuration(
        {
            "MODE": "worker",
            "EXTERNAL_AGENTS_MAX_TASKS_PER_CHILD": "200",
            "EXTERNAL_AGENTS_MAX_MEMORY_PER_CHILD": "2000",
        },
        include_recycling=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "50"


@pytest.mark.parametrize("configured_path", [None, "/configured/package:/another/package"])
def test_external_worker_exec_exports_api_import_root_for_spawn(tmp_path: Path, configured_path: str | None) -> None:
    """The real shipped shell exports a persistent import root to its CLI process."""
    shell = shutil.which("bash")
    assert shell is not None
    major = subprocess.check_output([shell, "-c", 'printf "%s" "${BASH_VERSINFO[0]}"'], text=True)
    if int(major) < 4:
        pytest.skip("The shipped Linux entrypoint requires Bash 4+; this host provides Bash 3.")
    binary = tmp_path / "celery"
    binary.write_text('#!/bin/bash\nprintf "BYOA-PYTHONPATH:%s\\n" "$PYTHONPATH"\nprintf "BYOA-ARG:%s\\n" "$@"\n')
    binary.chmod(0o700)
    api_root = Path(__file__).parents[2]
    environment = {
        "PATH": str(tmp_path) + os.pathsep + "/usr/bin:/bin",
        "MODE": "external_agent_worker",
        "EXTERNAL_AGENTS_ENABLED": "false",
        "EXTERNAL_AGENTS_QUEUE": "isolated-probe-queue",
        "CELERY_WORKER_CONCURRENCY": "2",
    }
    if configured_path is not None:
        environment["PYTHONPATH"] = configured_path
    result = subprocess.run(
        [shell, str(api_root / "docker/entrypoint.sh")],
        cwd=api_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    import_root = str(api_root) + (os.pathsep + configured_path if configured_path else "")
    assert "BYOA-PYTHONPATH:" + import_root in result.stdout.splitlines()
    arguments = [line.removeprefix("BYOA-ARG:") for line in result.stdout.splitlines() if line.startswith("BYOA-ARG:")]
    assert arguments[:5] == ["-A", "external_agent_celery_entrypoint.celery", "worker", "-P", "prefork"]
    assert arguments[arguments.index("-Q") + 1] == "isolated-probe-queue"
    assert arguments[arguments.index("-c") + 1] == "2"
    assert arguments[arguments.index("--max-tasks-per-child") + 1] == "2000"
    assert arguments[arguments.index("--max-memory-per-child") + 1] == "1048576"


def test_ordinary_worker_preserves_its_existing_import_path() -> None:
    """Cold-spawn import setup is restricted to the dedicated External role."""
    result = worker_configuration(
        {"MODE": "worker", "EXTERNAL_AGENTS_ENABLED": "false", "PYTHONPATH": "/configured/ordinary"},
        include_worker_environment=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-7] == "/configured/ordinary"


@pytest.mark.parametrize("configured_path", [None, "/configured/package:/another/package"])
def test_external_worker_path_selection_preserves_existing_imports(configured_path: str | None) -> None:
    """Portable profile selection keeps the API root and each configured path."""
    environment = {"MODE": "external_agent_worker", "EXTERNAL_AGENTS_ENABLED": "false"}
    if configured_path is not None:
        environment["PYTHONPATH"] = configured_path
    result = worker_configuration(environment, include_worker_environment=True)
    assert result.returncode == 0, result.stderr
    expected = str(Path.cwd()) + (os.pathsep + configured_path if configured_path else "")
    assert result.stdout.splitlines()[-7] == expected
