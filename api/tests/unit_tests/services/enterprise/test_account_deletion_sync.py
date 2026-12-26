"""Unit tests for account deletion synchronization.

Verifies enterprise account deletion sync functionality including
Redis queuing, error handling, and community vs enterprise behavior.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import pytest
from redis import RedisError

from enums import DeploymentEdition
from services.enterprise import account_deletion_sync
from services.enterprise.account_deletion_sync import (
    sync_account_deletion_memberships,
    sync_workspace_member_removal,
)


class _Queue:
    """Stores the pushed tasks and refuses those of the workspaces in ``failures``."""

    def __init__(self) -> None:
        self.tasks: list[dict[str, object]] = []
        self.failures: dict[str, Exception] = {}

    def lpush(self, name: str, value: str) -> int:
        assert name == "enterprise:member:sync:queue"
        task: dict[str, object] = json.loads(value)
        failure = self.failures.get(str(task["workspace_id"]))
        if failure is not None:
            raise failure
        self.tasks.append(task)
        return len(self.tasks)


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> _Queue:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    queue = _Queue()
    monkeypatch.setattr(account_deletion_sync, "redis_client", queue)
    return queue


def _identities(queue: _Queue) -> list[tuple[object, object, object]]:
    return [(task["workspace_id"], task["member_id"], task["source"]) for task in queue.tasks]


class TestSyncWorkspaceMemberRemoval:
    def test_enterprise_edition_queues_the_task(self, queue: _Queue) -> None:
        before = datetime.now(UTC)
        assert sync_workspace_member_removal(workspace_id="ws-1", member_id="member-1", source="removed") is True
        after = datetime.now(UTC)

        [task] = queue.tasks
        assert UUID(str(task.pop("task_id"))).version == 4
        created_at = datetime.fromisoformat(str(task.pop("created_at")))
        assert created_at.tzinfo is not None
        assert before <= created_at <= after
        assert task == {
            "workspace_id": "ws-1",
            "member_id": "member-1",
            "retry_count": 0,
            "source": "removed",
            "type": "sync_member_deletion_from_workspace",
        }

    def test_other_editions_queue_nothing(self, queue: _Queue, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

        assert sync_workspace_member_removal(workspace_id="ws-1", member_id="member-1", source="removed") is True

        assert not queue.tasks

    @pytest.mark.parametrize("error", [RedisError("Connection failed"), TypeError("Cannot serialize")])
    def test_queue_failure_is_logged_and_reported(
        self, queue: _Queue, caplog: pytest.LogCaptureFixture, error: Exception
    ) -> None:
        queue.failures["ws-2"] = error

        assert sync_workspace_member_removal(workspace_id="ws-2", member_id="member-2", source="left") is False

        assert caplog.record_tuples == [
            (
                "services.enterprise.account_deletion_sync",
                logging.ERROR,
                f"Failed to queue account deletion sync for workspace ws-2, member member-2: {error}",
            )
        ]


class TestSyncAccountDeletionMemberships:
    def test_queues_every_workspace(self, queue: _Queue) -> None:
        result = sync_account_deletion_memberships(
            account_id="account-1", workspace_ids=("workspace-1", "workspace-2"), source="account_deleted"
        )

        assert result is True
        assert _identities(queue) == [
            ("workspace-1", "account-1", "account_deleted"),
            ("workspace-2", "account-1", "account_deleted"),
        ]

    def test_continues_after_a_failed_workspace(self, queue: _Queue) -> None:
        queue.failures["workspace-1"] = RedisError("Connection failed")

        result = sync_account_deletion_memberships(
            account_id="account-1", workspace_ids=("workspace-1", "workspace-2"), source="account_deleted"
        )

        assert result is False
        assert _identities(queue) == [("workspace-2", "account-1", "account_deleted")]

    def test_other_editions_queue_nothing(self, queue: _Queue, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

        assert sync_account_deletion_memberships("account-1", ["workspace-1"], source="account_deleted") is True

        assert not queue.tasks
