"""Date parameter coercion mirrors the API-side tool parameter contract."""

import pytest

from dify_agent.layers.dify_plugin.date_parameters import cast_date_range_value, cast_date_value


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, ""), ("", ""), ("2024-02-29", "2024-02-29")],
)
def test_cast_date_value_accepts_empty_and_iso_dates(value: object, expected: str) -> None:
    assert cast_date_value(value) == expected


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (20240229, "The date parameter must be a string in YYYY-MM-DD format."),
        ("2024-02-30", "The date parameter must be a valid date in YYYY-MM-DD format."),
        ("20240229", "The date parameter must use YYYY-MM-DD format."),
    ],
)
def test_cast_date_value_rejects_non_canonical_dates(value: object, message: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        cast_date_value(value)
    assert str(exc_info.value) == message


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, {}),
        ("", {}),
        ("   ", {}),
        ({"start": "2024-01-01", "end": "2024-01-31"}, {"start": "2024-01-01", "end": "2024-01-31"}),
        ({"start": "2024-01-15", "end": "2024-01-15"}, {"start": "2024-01-15", "end": "2024-01-15"}),
        ({"end": "2024-01-31"}, {"end": "2024-01-31"}),
        ({"start": None, "end": ""}, {}),
        ({"start": "2024-01-01", "extra": "ignored"}, {"start": "2024-01-01"}),
        ('{"start": "2024-01-01", "end": "2024-01-31"}', {"start": "2024-01-01", "end": "2024-01-31"}),
        ("2024-01-01", {"start": "2024-01-01"}),
        ("  2024-01-01  ", {"start": "2024-01-01"}),
    ],
)
def test_cast_date_range_value_accepts_api_date_range_inputs(value: object, expected: dict[str, str]) -> None:
    assert cast_date_range_value(value) == expected


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (
            {"start": "2024-01-02", "end": "2024-01-01"},
            "The date-range start date must not be after the end date.",
        ),
        (
            '{"start": "2024-01-02", "end": "2024-01-01"}',
            "The date-range start date must not be after the end date.",
        ),
        (
            {"start": "2024-13-01"},
            "The date-range start parameter must be a valid date in YYYY-MM-DD format.",
        ),
        (
            {"end": 20240131},
            "The date-range end parameter must be a string in YYYY-MM-DD format.",
        ),
        (123, "The date-range parameter must be a JSON object, JSON string, or empty."),
        ("not-a-date", "The date-range start parameter must be a valid date in YYYY-MM-DD format."),
        ("20240229", "The date-range start parameter must use YYYY-MM-DD format."),
    ],
)
def test_cast_date_range_value_rejects_invalid_inputs(value: object, message: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        cast_date_range_value(value)
    assert str(exc_info.value) == message
