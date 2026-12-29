import pytest

from tasks.log_deletion_tasks import CeleryLogDeletionDispatcher, execute_log_deletion_task, recover_log_deletion_tasks
from tests.helpers.unit.tasks.task_options import task_options


def test_gray_deletion_dispatch_keeps_initial_and_retry_deliveries_out_of_retention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deliveries: list[tuple[object, object]] = []

    def capture(*_args: object, **options: object) -> None:
        deliveries.append((options["queue"], options["countdown"]))

    monkeypatch.setattr(execute_log_deletion_task.app, "send_task", capture)
    dispatcher = CeleryLogDeletionDispatcher()
    for delay in (0, 5):
        dispatcher.dispatch(tenant_id="tenant", app_id="app", task_id="task", countdown=delay)

    assert deliveries == [("log_deletion_gray", 0), ("log_deletion_gray", 5)]
    assert task_options(recover_log_deletion_tasks)["queue"] == "log_deletion_gray"
