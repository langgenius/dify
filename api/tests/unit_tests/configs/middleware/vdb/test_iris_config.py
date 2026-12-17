import pytest
from pydantic import ValidationError

from configs.middleware.vdb.iris_config import IrisVectorConfig
from tests.helpers.unit.configs._isolated_settings import InitSettingsOnly


class _IsolatedIrisVectorConfig(InitSettingsOnly, IrisVectorConfig):
    pass


def test_connection_pool_bounds_default() -> None:
    config = _IsolatedIrisVectorConfig()

    assert config.IRIS_MIN_CONNECTION == 1
    assert config.IRIS_MAX_CONNECTION == 3


@pytest.mark.parametrize(
    ("min_connection", "max_connection", "expected"),
    [
        ("3", "10", (3, 10)),
        ("2", "2", (2, 2)),
        (3, 10, (3, 10)),
    ],
)
def test_connection_pool_bounds_compared_as_integers(
    min_connection: str | int, max_connection: str | int, expected: tuple[int, int]
) -> None:
    config = _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION=min_connection, IRIS_MAX_CONNECTION=max_connection)

    assert expected == (config.IRIS_MIN_CONNECTION, config.IRIS_MAX_CONNECTION)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"IRIS_MIN_CONNECTION": "2"}, (2, 3)),
        ({"IRIS_MAX_CONNECTION": "10"}, (1, 10)),
    ],
)
def test_single_connection_pool_bound_uses_other_default(overrides: dict[str, str], expected: tuple[int, int]) -> None:
    config = _IsolatedIrisVectorConfig(**overrides)

    assert expected == (config.IRIS_MIN_CONNECTION, config.IRIS_MAX_CONNECTION)


_INVERTED_BOUNDS_MESSAGE = "IRIS_MIN_CONNECTION must be less than or equal to IRIS_MAX_CONNECTION"


@pytest.mark.parametrize(
    ("min_connection", "max_connection"),
    [
        ("10", "3"),
        (10, 3),
    ],
)
def test_minimum_above_maximum_is_rejected(min_connection: str | int, max_connection: str | int) -> None:
    with pytest.raises(ValidationError, match=_INVERTED_BOUNDS_MESSAGE):
        _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION=min_connection, IRIS_MAX_CONNECTION=max_connection)


def test_minimum_above_default_maximum_is_rejected() -> None:
    with pytest.raises(ValidationError, match=_INVERTED_BOUNDS_MESSAGE):
        _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION="5")


def test_connection_pool_bounds_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IRIS_MIN_CONNECTION", "3")
    monkeypatch.setenv("IRIS_MAX_CONNECTION", "10")

    config = IrisVectorConfig()

    assert (config.IRIS_MIN_CONNECTION, config.IRIS_MAX_CONNECTION) == (3, 10)
