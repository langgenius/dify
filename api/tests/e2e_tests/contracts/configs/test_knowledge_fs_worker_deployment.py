"""Check the shipped Compose consumer wiring against the real entrypoint queue selection."""

from pathlib import Path

import pytest
import yaml

from tests.helpers.unit.worker_entrypoint import worker_configuration

_ROOT = Path(__file__).resolve().parents[5]


@pytest.mark.parametrize("filename", ["docker-compose-template.yaml", "docker-compose.yaml"])
def test_community_compose_omits_knowledge_fs_services_and_queues(filename: str) -> None:
    """Read the Community Compose bundle and check its default worker without launching services."""
    manifest = (_ROOT / "docker" / filename).read_text(encoding="utf-8")
    assert "envs/knowledge-fs-vectorstores/" not in manifest
    assert "KNOWLEDGE_TIDB_" not in manifest
    compose = yaml.safe_load(manifest)
    services = compose["services"]
    assert "unstructured" in services
    assert not any("knowledge_fs" in name for name in services)
    assert not any(
        profile.startswith("knowledge-fs") for service in services.values() for profile in service.get("profiles", [])
    )
    selected = worker_configuration(services["worker"]["environment"])
    assert selected.returncode == 0, selected.stderr
    queues = selected.stdout.splitlines()[-1].split(",")
    assert "dataset" in queues
    assert not any(queue.startswith("knowledge_fs_") for queue in queues)


def test_upgrade_worker_enforces_prefork_for_checkpoint_recovery() -> None:
    """Select the explicit upgrade queue used outside Community and verify the required process pool."""
    selected = worker_configuration({"CELERY_WORKER_QUEUES": "knowledge_fs_upgrade", "CELERY_WORKER_POOL": "prefork"})
    assert selected.returncode == 0, selected.stderr
    assert selected.stdout.splitlines()[-1] == "knowledge_fs_upgrade"
    rejected = worker_configuration({"CELERY_WORKER_QUEUES": "knowledge_fs_upgrade", "CELERY_WORKER_POOL": "gevent"})
    assert rejected.returncode != 0
    assert "require CELERY_WORKER_POOL=prefork" in rejected.stderr


@pytest.mark.parametrize("edition", ["COMMUNITY", "ENTERPRISE", "CLOUD"])
@pytest.mark.parametrize("setting", ["CELERY_QUEUES", "CELERY_WORKER_QUEUES"])
def test_explicit_operator_queues_remain_authoritative(edition: str, setting: str) -> None:
    """An explicit queue list replaces edition defaults without implicitly adding a lifecycle queue."""
    selected = worker_configuration({"DEPLOYMENT_EDITION": edition, setting: "dataset,mail"})
    assert selected.returncode == 0, selected.stderr
    assert selected.stdout.splitlines()[-1] == "dataset,mail"
