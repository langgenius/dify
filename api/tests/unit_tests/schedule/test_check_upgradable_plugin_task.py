from unittest.mock import MagicMock

import pytest

from schedule import check_upgradable_plugin_task as schedule


def test_dispatch_paces_batches_without_sleeping(monkeypatch: pytest.MonkeyPatch) -> None:
    strategies = [MagicMock() for _ in range(3)]
    db = MagicMock()
    db.session.scalars.return_value.all.return_value = strategies
    monkeypatch.setattr(schedule, "db", db)
    monkeypatch.setattr(schedule, "MAX_CONCURRENT_CHECK_TASKS", 2)
    monkeypatch.setattr(schedule, "fetch_global_plugin_manifest", lambda *_: 1)
    clock = MagicMock()
    clock.time.return_value = 3600
    clock.perf_counter.side_effect = [1, 10, 10, 11, 12, 13]
    monkeypatch.setattr(schedule, "time", clock)
    task = MagicMock()
    monkeypatch.setattr(schedule.check_task, "process_tenant_plugin_autoupgrade_check_task", task)

    schedule.check_upgradable_plugin_task.run()

    calls = task.apply_async.call_args_list
    assert [call.kwargs["countdown"] for call in calls] == [0, 0, 448]
    assert [call.kwargs["args"][0] for call in calls] == [strategy.tenant_id for strategy in strategies]
    clock.sleep.assert_not_called()
