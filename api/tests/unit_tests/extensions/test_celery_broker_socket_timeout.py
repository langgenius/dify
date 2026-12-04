import pytest

from extensions.ext_celery import get_celery_broker_transport_options
from tests.unit_tests.config_override import config_overrides_context


@pytest.mark.parametrize("sentinel", [False, True])
@pytest.mark.parametrize("timeout", [None, 5.0])
def test_broker_socket_timeout(sentinel: bool, timeout: float | None) -> None:
    with config_overrides_context(CELERY_USE_SENTINEL=sentinel, CELERY_BROKER_SOCKET_TIMEOUT=timeout):
        options = get_celery_broker_transport_options()
        if timeout is None:
            assert "socket_timeout" not in options
        else:
            assert options["socket_timeout"] == timeout
