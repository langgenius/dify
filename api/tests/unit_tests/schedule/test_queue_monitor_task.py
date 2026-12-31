import importlib.util
import ssl
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from redis.connection import Connection, SSLConnection

from configs import dify_config


class _CeleryStub:
    def task(self, *_args: object, **_kwargs: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
        def decorator(func: Callable[..., object]) -> Callable[..., object]:
            return func

        return decorator


class _AppStub(ModuleType):
    celery = _CeleryStub()


def _load_queue_monitor_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # The broker client is built at import time, so load a private copy after the config is set.
    path = Path(__file__).resolve().parents[3] / "schedule" / "queue_monitor_task.py"
    spec = importlib.util.spec_from_file_location("_test_queue_monitor_task", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "app", _AppStub("app"))
        spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("cert_reqs", "expected"),
    [
        ("CERT_NONE", ssl.CERT_NONE),
        ("CERT_OPTIONAL", ssl.CERT_OPTIONAL),
        ("CERT_REQUIRED", ssl.CERT_REQUIRED),
    ],
)
def test_tls_broker_connection_accepts_configured_cert_reqs(
    monkeypatch: pytest.MonkeyPatch, cert_reqs: str, expected: ssl.VerifyMode
) -> None:
    monkeypatch.setattr(dify_config, "CELERY_BROKER_URL", "rediss://:secret@redis.example:6380/2")
    monkeypatch.setattr(dify_config, "REDIS_SSL_CERT_REQS", cert_reqs)

    module = _load_queue_monitor_module(monkeypatch)
    connection = module.celery_redis.connection_pool.make_connection()

    assert isinstance(connection, SSLConnection)
    assert connection.cert_reqs == expected
    assert connection.host == "redis.example"
    assert connection.port == 6380
    assert connection.db == 2


def test_plain_broker_connection_does_not_use_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dify_config, "CELERY_BROKER_URL", "redis://redis.example:6379/1")

    module = _load_queue_monitor_module(monkeypatch)
    connection = module.celery_redis.connection_pool.make_connection()

    assert type(connection) is Connection
