import unittest
from datetime import UTC, datetime, timedelta
from typing import override
from zoneinfo import ZoneInfo

import pytest
from croniter import CroniterBadCronError

from libs.schedule_utils import calculate_next_run_at, convert_12h_to_24h

"""
Enhanced cron syntax compatibility tests for croniter backend.

This test suite mirrors the frontend cron-parser tests to ensure
complete compatibility between frontend and backend cron processing.
"""


class TestCronCompatibility(unittest.TestCase):
    """Test enhanced cron syntax compatibility with frontend."""

    @override
    def setUp(self) -> None:
        """Set up test environment with fixed time."""
        self.base_time = datetime(2024, 1, 15, 10, 0, 0, tzinfo=UTC)

    def test_invalid_enhanced_syntax(self) -> None:
        """Test that invalid enhanced syntax is properly rejected."""
        invalid_expressions = [
            "0 12 * JANUARY *",  # Full month name (not supported)
            "0 12 * * MONDAY",  # Full day name (not supported)
            "0 12 32 JAN *",  # Invalid day with valid month
            "15 10 1 * 8",  # Invalid day of week
            "15 10 1 INVALID *",  # Invalid month abbreviation
            "15 10 1 * INVALID",  # Invalid day abbreviation
            "@invalid",  # Invalid predefined expression
        ]

        for expr in invalid_expressions:
            with self.subTest(expr=expr):
                with pytest.raises((CroniterBadCronError, ValueError)):
                    calculate_next_run_at(expr, "UTC", self.base_time)


class TestTimezoneCompatibility(unittest.TestCase):
    """Test timezone compatibility between frontend and backend."""

    @override
    def setUp(self) -> None:
        """Set up test environment."""
        self.base_time = datetime(2024, 1, 15, 10, 0, 0, tzinfo=UTC)

    def test_timezone_consistency(self) -> None:
        """Test that calculations are consistent across different timezones."""
        timezones = [
            "UTC",
            "America/New_York",
            "Europe/London",
            "Asia/Tokyo",
            "Asia/Kolkata",
            "Australia/Sydney",
        ]

        expression = "0 12 * * *"  # Daily at noon

        for timezone in timezones:
            with self.subTest(timezone=timezone):
                next_time = calculate_next_run_at(expression, timezone, self.base_time)
                assert next_time is not None

                # Convert back to the target timezone to verify it's noon
                tz = ZoneInfo(timezone)
                local_time = next_time.astimezone(tz)
                assert local_time.hour == 12
                assert local_time.minute == 0

    def test_invalid_timezone_handling(self) -> None:
        """Unknown timezone names raise the documented ValueError."""
        expression = "0 12 * * *"

        for invalid_timezone in ("Invalid/Timezone", "America/NewYork", "GMT+8"):
            with pytest.raises(ValueError, match="Invalid timezone"):
                calculate_next_run_at(expression, invalid_timezone, self.base_time)


class TestFrontendBackendIntegration(unittest.TestCase):
    """Test integration patterns that mirror frontend usage."""

    @override
    def setUp(self) -> None:
        """Set up test environment."""
        self.base_time = datetime(2024, 1, 15, 10, 0, 0, tzinfo=UTC)

    def test_execution_time_calculator_pattern(self) -> None:
        """Test the pattern used by execution-time-calculator.ts."""
        # This mirrors the exact usage from execution-time-calculator.ts:47
        test_data = {
            "cron_expression": "30 14 * * 1-5",  # 2:30 PM weekdays
            "timezone": "America/New_York",
        }

        # Get next 5 execution times (like the frontend does)
        execution_times = []
        current_base = self.base_time

        for _ in range(5):
            next_time = calculate_next_run_at(test_data["cron_expression"], test_data["timezone"], current_base)
            assert next_time is not None
            execution_times.append(next_time)
            current_base = next_time + timedelta(seconds=1)  # Move slightly forward

        assert len(execution_times) == 5

        # Validate each execution time
        for exec_time in execution_times:
            # Convert to local timezone
            tz = ZoneInfo(test_data["timezone"])
            local_time = exec_time.astimezone(tz)

            # Should be weekdays (1-5)
            assert local_time.weekday() in [0, 1, 2, 3, 4]  # Mon-Fri in Python weekday

            # Should be 2:30 PM in local time
            assert local_time.hour == 14
            assert local_time.minute == 30
            assert local_time.second == 0

    def test_error_handling_consistency(self) -> None:
        """Test that error handling matches frontend expectations."""
        invalid_expressions = [
            "60 10 1 * *",  # Invalid minute
            "15 25 1 * *",  # Invalid hour
            "15 10 32 * *",  # Invalid day
            "15 10 1 13 *",  # Invalid month
            "15 10 1",  # Too few fields
            "15 10 1 * * *",  # 6 fields (not supported in frontend)
            "0 15 10 1 * * *",  # 7 fields (not supported in frontend)
            "invalid expression",  # Completely invalid
        ]

        for expr in invalid_expressions:
            with self.subTest(expr=repr(expr)):
                with pytest.raises((CroniterBadCronError, ValueError, Exception)):
                    calculate_next_run_at(expr, "UTC", self.base_time)

        # Note: Empty/whitespace expressions are not tested here as they are
        # not expected in normal usage due to database constraints (nullable=False)


"""
Enhanced schedule_utils tests for new cron syntax support.

These tests verify that the backend schedule_utils functions properly support
the enhanced cron syntax introduced in the frontend, ensuring full compatibility.
"""


class TestEnhancedCronSyntax(unittest.TestCase):
    """Test enhanced cron syntax in calculate_next_run_at."""

    @override
    def setUp(self) -> None:
        """Set up test with fixed time."""
        # Monday, January 15, 2024, 10:00 AM UTC
        self.base_time = datetime(2024, 1, 15, 10, 0, 0, tzinfo=UTC)

    def test_sunday_dual_representation(self) -> None:
        """Test Sunday as both 0 and 7."""
        base_time = datetime(2024, 1, 14, 10, 0, 0, tzinfo=UTC)  # Sunday

        # Both should give the same next Sunday
        result_0 = calculate_next_run_at("0 10 * * 0", "UTC", base_time)
        result_7 = calculate_next_run_at("0 10 * * 7", "UTC", base_time)
        result_sun = calculate_next_run_at("0 10 * * SUN", "UTC", base_time)

        assert result_0 is not None
        assert result_7 is not None
        assert result_sun is not None

        # All should be Sundays
        assert result_0.weekday() == 6  # Sunday = 6 in weekday()
        assert result_7.weekday() == 6
        assert result_sun.weekday() == 6

        # Times should be identical
        assert result_0 == result_7
        assert result_0 == result_sun

    def test_predefined_expressions(self) -> None:
        """Test predefined expressions (@daily, @weekly, etc.)."""
        test_cases = [
            ("@yearly", lambda dt: dt.month == 1 and dt.day == 1 and dt.hour == 0 and dt.minute == 0),
            ("@annually", lambda dt: dt.month == 1 and dt.day == 1 and dt.hour == 0 and dt.minute == 0),
            ("@monthly", lambda dt: dt.day == 1 and dt.hour == 0 and dt.minute == 0),
            ("@weekly", lambda dt: dt.weekday() == 6 and dt.hour == 0 and dt.minute == 0),  # Sunday
            ("@daily", lambda dt: dt.hour == 0 and dt.minute == 0),
            ("@midnight", lambda dt: dt.hour == 0 and dt.minute == 0),
            ("@hourly", lambda dt: dt.minute == 0),
        ]

        for expr, validator in test_cases:
            with self.subTest(expr=expr):
                result = calculate_next_run_at(expr, "UTC", self.base_time)
                assert result is not None, f"Failed to parse: {expr}"
                assert validator(result), f"Validator failed for {expr}: {result}"

    def test_question_mark_wildcard(self) -> None:
        """Test ? wildcard character."""
        # ? in day position with specific weekday
        result_question = calculate_next_run_at("0 9 ? * 1", "UTC", self.base_time)  # Monday
        result_star = calculate_next_run_at("0 9 * * 1", "UTC", self.base_time)  # Monday

        assert result_question is not None
        assert result_star is not None

        # Both should return Mondays at 9:00
        assert result_question.weekday() == 0  # Monday
        assert result_star.weekday() == 0
        assert result_question.hour == 9
        assert result_star.hour == 9

        # Results should be identical
        assert result_question == result_star

    def test_last_day_of_month(self) -> None:
        """Test 'L' for last day of month."""
        expr = "0 12 L * *"  # Last day of month at noon

        # Test for February (28 days in 2024 - not a leap year check)
        feb_base = datetime(2024, 2, 15, 10, 0, 0, tzinfo=UTC)
        result = calculate_next_run_at(expr, "UTC", feb_base)
        assert result is not None
        assert result.month == 2
        assert result.day == 29  # 2024 is a leap year
        assert result.hour == 12

    def test_list_with_abbreviations(self) -> None:
        """Test lists using abbreviations."""
        test_cases = [
            ("0 9 * * SUN,WED,FRI", [6, 2, 4]),  # Specific weekdays
            ("0 12 1 JAN,JUN,DEC *", [1, 6, 12]),  # Specific months
        ]

        for expr, expected_values in test_cases:
            with self.subTest(expr=expr):
                result = calculate_next_run_at(expr, "UTC", self.base_time)
                assert result is not None, f"Failed to parse list expression: {expr}"

                if "* *" in expr:  # Weekday test
                    assert result.weekday() in expected_values
                else:  # Month test
                    assert result.month in expected_values


class TestDstTransitionRegression(unittest.TestCase):
    """Regression tests for DST transitions crashing next-run calculation.

    See https://github.com/langgenius/dify/issues/42955 - strict localization
    of ambiguous or non-existent local times around clock changes crashed the
    schedule poller for zones such as Europe/Dublin, Africa/Casablanca and
    Africa/El_Aaiun.
    """

    def test_fall_back_ambiguous_times_do_not_crash(self) -> None:
        """Zones with a fall-back clock change must not raise."""
        # Europe/Dublin falls back on 2026-10-25: 01:00 local occurs twice.
        # Africa/Casablanca and Africa/El_Aaiun change clocks on 2026-03-29.
        test_cases = [
            ("*/10 * * * *", "Europe/Dublin", datetime(2026, 10, 24, 23, 50, 5, tzinfo=UTC)),
            ("30 1 * * *", "Europe/Dublin", datetime(2026, 10, 24, 0, 30, 5, tzinfo=UTC)),
            ("30 1 * * *", "Africa/Casablanca", datetime(2026, 3, 26, 0, 30, 5, tzinfo=UTC)),
            ("30 1 * * *", "Africa/El_Aaiun", datetime(2026, 3, 26, 0, 30, 5, tzinfo=UTC)),
        ]

        for expr, timezone, base_time in test_cases:
            with self.subTest(timezone=timezone, expr=expr):
                result = calculate_next_run_at(expr, timezone, base_time)
                assert result is not None
                assert result.tzinfo is not None
                assert result > base_time

    def test_spring_forward_nonexistent_times_do_not_crash(self) -> None:
        """A cron time that does not exist locally must be skipped, not raise."""
        # Europe/Dublin springs forward on 2026-03-29: 01:30 local does not
        # exist. The next run is shifted to the first existing time (02:00).
        result = calculate_next_run_at("30 1 * * *", "Europe/Dublin", datetime(2026, 3, 28, 23, 0, 5, tzinfo=UTC))
        assert result is not None
        assert result > datetime(2026, 3, 28, 23, 0, 5, tzinfo=UTC)
        local_time = result.astimezone(ZoneInfo("Europe/Dublin"))
        assert (local_time.hour, local_time.minute) == (2, 0)


@pytest.mark.parametrize(
    ("expression", "expected_days"),
    [
        ("0 22 * * 5L", ["2027-01-29", "2027-02-26", "2027-03-26"]),
        ("0 22 ? * FRIL", ["2027-01-29", "2027-02-26", "2027-03-26"]),
        ("0 22 * * 0L", ["2026-12-27", "2027-01-31", "2027-02-28"]),
        ("0 22 * * 7L", ["2026-12-27", "2027-01-31", "2027-02-28"]),
        ("0 22 * * 1L,5L", ["2026-12-28", "2027-01-25", "2027-01-29"]),
    ],
)
# spec: trigger-schedules/last-weekday-of-the-month-runs-once-a-month
def test_last_weekday_of_month(expression: str, expected_days: list[str]) -> None:
    run_at = datetime(2026, 12, 26, tzinfo=UTC)
    runs: list[datetime] = []
    for _ in expected_days:
        run_at = calculate_next_run_at(expression, "UTC", run_at)
        runs.append(run_at)

    assert runs == [datetime.fromisoformat(f"{day}T22:00:00+00:00") for day in expected_days]


@pytest.mark.parametrize(
    ("expression", "expected_days"),
    [
        ("0 22 * * 5L,5", ["2027-01-01", "2027-01-08", "2027-01-15"]),
        ("0 22 * * 1,5L", ["2027-01-18", "2027-01-25", "2027-01-29"]),
        ("0 22 1 * 5L", ["2027-01-29", "2027-02-01", "2027-02-26"]),
        ("0 22 L * 5L", ["2027-01-29", "2027-01-31", "2027-02-26"]),
        ("0 22 15 * 1,5L", ["2027-01-15", "2027-01-18", "2027-01-25", "2027-01-29"]),
    ],
)
# spec: trigger-schedules/last-weekday-combines-with-other-days
def test_last_weekday_combined_with_other_days(expression: str, expected_days: list[str]) -> None:
    run_at = datetime.fromisoformat(f"{expected_days[0]}T00:00:00+00:00")
    runs: list[datetime] = []
    for _ in expected_days:
        run_at = calculate_next_run_at(expression, "UTC", run_at)
        runs.append(run_at)

    assert runs == [datetime.fromisoformat(f"{day}T22:00:00+00:00") for day in expected_days]


@pytest.mark.parametrize(
    "expression",
    [
        "0 22 * * 8L",
        "0 22 * * 1-5L",
        "0 22 * * MONDAYL",
        "0 22 * * 5L,8",
        "0 22 * * 5L,",
        "0 22 1 * 5L,",
        "0 22 1 * 5L,*",
        "0 22 32 * 5L",
    ],
)
def test_malformed_last_weekday_is_rejected(expression: str) -> None:
    with pytest.raises(CroniterBadCronError):
        calculate_next_run_at(expression, "UTC", datetime(2026, 12, 26, tzinfo=UTC))


def test_convert_12h_to_24h_accepts_the_smallest_hour() -> None:
    assert convert_12h_to_24h("1:30 AM") == (1, 30)
