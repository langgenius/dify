import importlib.util
import ssl
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from redis.connection import Connection, SSLConnection

from tests.helpers.unit.config_override import config_overrides_context


class _CeleryStub:
    def task(self, *_args: object, **_kwargs: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
        def decorator(func: Callable[..., object]) -> Callable[..., object]:
            return func

        return decorator


class _AppStub(ModuleType):
    celery = _CeleryStub()


def _load_queue_monitor_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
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
    ("configured", "expected"),
    [
        ("CERT_NONE", ssl.CERT_NONE),
        ("CERT_REQUIRED", ssl.CERT_REQUIRED),
    ],
)
def test_queue_monitor_passes_redis_py_valid_ssl_cert_reqs(
    monkeypatch: pytest.MonkeyPatch, configured: str, expected: ssl.VerifyMode
) -> None:
    with config_overrides_context(
        CELERY_BROKER_URL="rediss://redis.example.com:6380/0",
        REDIS_SSL_CERT_REQS=configured,
    ):
        module = _load_queue_monitor_module(monkeypatch)
        pool = module.celery_redis.connection_pool

        assert pool.connection_class is SSLConnection
        connection = pool.connection_class(**pool.connection_kwargs)
        assert connection.cert_reqs == expected


def test_queue_monitor_rejects_invalid_ssl_cert_reqs(monkeypatch: pytest.MonkeyPatch) -> None:
    with config_overrides_context(
        CELERY_BROKER_URL="rediss://redis.example.com:6380/0",
        REDIS_SSL_CERT_REQS="cert_required",
    ):
        with pytest.raises(ValueError, match="REDIS_SSL_CERT_REQS"):
            _load_queue_monitor_module(monkeypatch)


def test_queue_monitor_keeps_plain_redis_broker_unencrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    with config_overrides_context(
        CELERY_BROKER_URL="redis://redis.example.com:6379/0",
        REDIS_SSL_CERT_REQS="CERT_REQUIRED",
    ):
        module = _load_queue_monitor_module(monkeypatch)
        pool = module.celery_redis.connection_pool

        assert pool.connection_class is Connection
        assert pool.connection_kwargs.get("ssl_cert_reqs") is None
