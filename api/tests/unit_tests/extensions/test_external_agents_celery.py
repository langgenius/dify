"""Exercise External Agent Beat modes and isolated task routing with Celery."""

from datetime import timedelta
from queue import Empty

import pytest
from celery.contrib.testing.app import TestApp, setup_default_app
from kombu.message import Message
from kombu.simple import SimpleQueue

from dify_app import DifyApp
from extensions.ext_celery import init_app
from tests.helpers.unit.config_override import config_overrides_context


@pytest.mark.parametrize(
    ("enabled", "drain_while_disabled", "command_interval"),
    [
        pytest.param(False, False, None, id="disabled"),
        pytest.param(True, False, 1, id="enabled"),
        pytest.param(False, True, 5, id="drain-only"),
    ],
)
def test_external_agent_beat_modes_and_isolated_delivery_routes(
    enabled: bool, drain_while_disabled: bool, command_interval: int | None
) -> None:
    """Exercise both timers and confirm existing task routes survive any Beat mode."""
    with (
        setup_default_app(TestApp()),
        config_overrides_context(
            CELERY_BROKER_URL="memory://",
            CELERY_BACKEND="disabled",
            DISABLE_TELEMETRY=True,
            EXTERNAL_AGENTS_ENABLED=enabled,
            EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED=drain_while_disabled,
            EXTERNAL_AGENTS_SWEEP_SECONDS=47,
            EXTERNAL_AGENTS_QUEUE="external-agents-test-runtime",
            OPS_TRACE_QUEUE="external-agents-test-export",
        ),
    ):
        app = init_app(DifyApp(__name__))
        try:
            schedule = app.conf.beat_schedule
            runtime_queue = "external-agents-test-runtime"
            export_queue = "external-agents-test-export"
            if command_interval is None:
                assert "external_agent_commands" not in schedule
                assert "external_agent_maintenance" not in schedule
            else:
                assert schedule["external_agent_commands"] == {
                    "task": "tasks.external_agent_task.drain_external_commands",
                    "schedule": timedelta(seconds=command_interval),
                    "options": {"queue": runtime_queue, "expires": 30},
                }
                assert schedule["external_agent_maintenance"] == {
                    "task": "tasks.external_agent_task.maintain_external_agents",
                    "schedule": timedelta(seconds=47),
                    "options": {"queue": runtime_queue, "expires": 60},
                }
            with app.connection_for_write() as connection:
                # A real old cleanup envelope stays queued while BYOA publishes
                # and consumes its own commands. No worker executes either here.
                legacy_name = "schedule.clean_messages.clean_messages"
                with SimpleQueue(connection, "retention") as legacy:
                    before = legacy.qsize()
                    retained_id = app.send_task(legacy_name, args=(), queue="retention").id
                    runtime_names = (
                        "tasks.external_agent_task.drain_external_commands",
                        "tasks.external_agent_task.maintain_external_agents",
                        "tasks.external_agent_task.execute_external_command",
                    )
                    for name in runtime_names:
                        app.send_task(name, args=())
                    export_name = "tasks.external_agent_task.execute_external_trace_delivery"
                    app.send_task(export_name, args=())
                    assert legacy.qsize() == before + 1
                    preserved: list[Message] = []
                    for _ in range(legacy.qsize()):
                        message = legacy.get(block=False)
                        if message.headers["id"] == retained_id:
                            assert message.headers["task"] == legacy_name
                            message.ack()
                        else:
                            preserved.append(message)
                    for message in reversed(preserved):
                        message.reject(requeue=True)
                for queue, names in ((runtime_queue, runtime_names), (export_queue, (export_name,))):
                    with SimpleQueue(connection, queue) as inbox:
                        for name in names:
                            message = inbox.get(block=False)
                            assert message.headers["task"] == name
                            message.ack()
                        with pytest.raises(Empty):
                            inbox.get(block=False)
        finally:
            app.close()
