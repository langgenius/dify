"""Observe post-commit resume notifications in form fixtures without a Runner."""

from collections.abc import Callable

import pytest


def observe_dispatch(monkeypatch: pytest.MonkeyPatch, callback: Callable) -> None:
    def record(run_id: str, *_args, **_kwargs) -> None:
        callback(kwargs={"payload": {"workflow_run_id": run_id}})

    monkeypatch.setattr("extensions.application_services.app_runner.dispatch_settled", record)
