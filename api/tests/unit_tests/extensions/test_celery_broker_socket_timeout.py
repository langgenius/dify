import pytest

from configs import dify_config
from dify_app import DifyApp
from extensions.ext_celery import init_app


@pytest.mark.parametrize("sentinel", [False, True])
@pytest.mark.parametrize("timeout", [None, 5.0])
def test_broker_socket_timeout(monkeypatch, sentinel, timeout):
    monkeypatch.setattr(dify_config, "CELERY_USE_SENTINEL", sentinel)
    monkeypatch.setattr(dify_config, "CELERY_BROKER_SOCKET_TIMEOUT", timeout)
    options = init_app(DifyApp(__name__)).conf.broker_transport_options
    if timeout is None:
        assert "socket_timeout" not in options
    else:
        assert options["socket_timeout"] == timeout
