from collections.abc import Callable, Generator
from unittest.mock import MagicMock, patch

import pytest

from core.app.features.rate_limiting.rate_limit import RateLimit


@pytest.fixture
def sample_generator() -> Callable[[bool], Generator[str]]:
    """Sample generator for testing RateLimitGenerator."""

    def _create_generator(raise_error: bool) -> Generator[str]:
        items = ["item1", "item2", "item3"]
        for item in items:
            if raise_error and item == "item2":
                raise ValueError("Test error")
            yield item

    return _create_generator


@pytest.fixture
def sample_mapping() -> dict[str, str]:
    """Sample mapping for testing RateLimitGenerator."""
    return {"key1": "value1", "key2": "value2"}


@pytest.fixture(autouse=True)
def reset_rate_limit_instances() -> Generator[None]:
    """Clear RateLimit singleton instances between tests."""
    RateLimit._instance_dict.clear()
    yield
    RateLimit._instance_dict.clear()


@pytest.fixture
def redis_patch() -> Generator[MagicMock]:
    """Patch redis_client globally for rate limit tests, starting without stored keys."""
    with patch("core.app.features.rate_limiting.rate_limit.redis_client") as mock:
        mock.exists.return_value = False
        yield mock
