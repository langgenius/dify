import pytest

from core.plugin.entities.parameters import PluginParameterType, cast_parameter_value


def test_cast_date_accepts_only_canonical_calendar_dates() -> None:
    assert cast_parameter_value(PluginParameterType.DATE, None) == ""
    assert cast_parameter_value(PluginParameterType.DATE, "") == ""
    assert cast_parameter_value(PluginParameterType.DATE, "2024-02-29") == "2024-02-29"

    for value in ("a", "2024-02-30", "20240229", 20240229):
        with pytest.raises(
            ValueError,
            match=(
                "(?:The date parameter must be a string in YYYY\\-MM\\-DD format\\.|"
                "The date parameter must be a valid date in YYYY\\-MM\\-DD format\\.|"
                "The date parameter must use YYYY\\-MM\\-DD format\\.)"
            ),
        ):
            cast_parameter_value(PluginParameterType.DATE, value)


def test_cast_date_range_validates_optional_range() -> None:
    assert cast_parameter_value(PluginParameterType.DATE_RANGE, "") == {}
    assert cast_parameter_value(PluginParameterType.DATE_RANGE, {}) == {}
    assert cast_parameter_value(PluginParameterType.DATE_RANGE, "2024-01-01") == {"start": "2024-01-01"}
    assert cast_parameter_value(PluginParameterType.DATE_RANGE, {"end": "2024-01-02"}) == {"end": "2024-01-02"}
    assert cast_parameter_value(
        PluginParameterType.DATE_RANGE,
        '{"start":"2024-01-01","end":"2024-01-02"}',
    ) == {"start": "2024-01-01", "end": "2024-01-02"}

    for value in (
        "a",
        {"start": "a"},
        {"start": "2024-02-30"},
        {"start": 20240101},
        {"start": "2024-01-02", "end": "2024-01-01"},
        '{"start":"2024-01-02","end":"2024-01-01"}',
    ):
        with pytest.raises(
            ValueError,
            match=(
                "(?:The date\\-range start date must not be after the end date\\.|The "
                "date\\-range start parameter must be a string in YYYY\\-MM\\-DD "
                "format\\.|The date\\-range start parameter must be a valid date in "
                "YYYY\\-MM\\-DD format\\.)"
            ),
        ):
            cast_parameter_value(PluginParameterType.DATE_RANGE, value)
