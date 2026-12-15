import pytest
from configs.middleware.vdb.iris_config import IrisVectorConfig
from tests.helpers.unit.configs._isolated_settings import InitSettingsOnly


class _IsolatedIrisVectorConfig(InitSettingsOnly, IrisVectorConfig):
    pass


def test_pool_bounds_accept_numeric_strings() -> None:
    """Bounds arriving as environment strings are compared as integers."""
    config = _IsolatedIrisVectorConfig(
        IRIS_MIN_CONNECTION="3", IRIS_MAX_CONNECTION="10"
    )

    assert config.IRIS_MIN_CONNECTION == 3
    assert config.IRIS_MAX_CONNECTION == 10


def test_pool_bounds_reject_invalid_range() -> None:
    """A minimum greater than the maximum is rejected after coercion."""
    with pytest.raises(
        ValueError,
        match="IRIS_MIN_CONNECTION must be less than or equal to IRIS_MAX_CONNECTION",
    ):
        _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION="10", IRIS_MAX_CONNECTION="3")


@pytest.mark.parametrize(
    ("overrides", "expected_min", "expected_max"),
    [
        ({"IRIS_MIN_CONNECTION": "2"}, 2, 3),
        ({"IRIS_MAX_CONNECTION": "10"}, 1, 10),
        ({"IRIS_MIN_CONNECTION": "5", "IRIS_MAX_CONNECTION": "5"}, 5, 5),
        ({}, 1, 3),
    ],
)
def test_pool_bounds_with_defaults(
    overrides: dict[str, str], expected_min: int, expected_max: int
) -> None:
    """Partially configured or default bounds validate without a type error."""
    config = _IsolatedIrisVectorConfig(**overrides)

    assert config.IRIS_MIN_CONNECTION == expected_min
    assert config.IRIS_MAX_CONNECTION == expected_max
