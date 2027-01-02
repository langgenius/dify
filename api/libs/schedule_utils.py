import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

_WEEKDAY_NAMES = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
_LAST_WEEKDAY = re.compile(rf"([0-7]|{'|'.join(_WEEKDAY_NAMES)})L", re.IGNORECASE)


def _split_last_weekdays(cron_expression: str) -> list[str]:
    """Split an expression into croniter expressions that together cover its runs.

    croniter spells ``5L`` or ``FRIL`` as ``L5`` and cannot combine it with ordinary
    weekdays or a day of the month. Cron runs when any of those match, so the last
    weekdays become one expression and the remaining days another. Expressions
    without a last weekday, or that list ``*`` beside one, are returned unchanged for
    croniter to validate.
    """
    fields = cron_expression.split()
    if len(fields) != 5:
        return [cron_expression]

    minute, hour, day_of_month, month, day_of_week = fields
    last_weekdays: list[str] = []
    weekdays: list[str] = []
    for item in day_of_week.split(","):
        match = _LAST_WEEKDAY.fullmatch(item)
        if match is None:
            weekdays.append(item)
            continue
        weekday = match[1].upper()
        last_weekdays.append(f"L{_WEEKDAY_NAMES.index(weekday) if weekday in _WEEKDAY_NAMES else weekday}")

    if not last_weekdays or "*" in weekdays:
        return [cron_expression]

    expressions = [f"{minute} {hour} * {month} {','.join(last_weekdays)}"]
    if weekdays or day_of_month not in ("*", "?"):
        expressions.append(f"{minute} {hour} {day_of_month} {month} {','.join(weekdays) if weekdays else '*'}")
    return expressions


def calculate_next_run_at(
    cron_expression: str,
    timezone: str,
    base_time: datetime | None = None,
) -> datetime:
    """
    Calculate the next run time for a cron expression in a specific timezone.

    Args:
        cron_expression: Standard 5-field cron expression or predefined expression
        timezone: Timezone string (e.g., 'UTC', 'America/New_York')
        base_time: Base time to calculate from (defaults to current UTC time)

    Returns:
        Next run time in UTC

    Note:
        Supports enhanced cron syntax including:
        - Month abbreviations: JAN, FEB, MAR-JUN, JAN,JUN,DEC
        - Day abbreviations: MON, TUE, MON-FRI, SUN,WED,FRI
        - Predefined expressions: @daily, @weekly, @monthly, @yearly, @hourly
        - Special characters: ? wildcard, L (last day), 5L or FRIL (last Friday), Sunday as 7
        - Standard 5-field format only (minute hour day month dayOfWeek)
    """
    # Validate cron expression format to match frontend behavior
    parts = cron_expression.strip().split()

    # Support both 5-field format and predefined expressions (matching frontend)
    if len(parts) != 5 and not cron_expression.startswith("@"):
        raise ValueError(
            f"Cron expression must have exactly 5 fields or be a predefined expression "
            f"(@daily, @weekly, etc.). Got {len(parts)} fields: '{cron_expression}'"
        )

    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(f"Invalid timezone: {timezone!r}") from None

    if base_time is None:
        base_time = datetime.now(UTC)

    base_time_tz = base_time.astimezone(tz)
    return min(
        croniter(expression, base_time_tz).get_next(datetime).astimezone(UTC)
        for expression in _split_last_weekdays(cron_expression)
    )


def convert_12h_to_24h(time_str: str) -> tuple[int, int]:
    """
    Parse 12-hour time format to 24-hour format for cron compatibility.

    Args:
        time_str: Time string in format "HH:MM AM/PM" (e.g., "12:30 PM")

    Returns:
        Tuple of (hour, minute) in 24-hour format

    Raises:
        ValueError: If time string format is invalid or values are out of range

    Examples:
        - "12:00 AM" -> (0, 0)    # Midnight
        - "12:00 PM" -> (12, 0)   # Noon
        - "1:30 PM"  -> (13, 30)
        - "11:59 PM" -> (23, 59)
    """
    if not time_str or not time_str.strip():
        raise ValueError("Time string cannot be empty")

    parts = time_str.strip().split()
    if len(parts) != 2:
        raise ValueError(f"Invalid time format: '{time_str}'. Expected 'HH:MM AM/PM'")

    time_part, period = parts
    period = period.upper()

    if period not in ["AM", "PM"]:
        raise ValueError(f"Invalid period: '{period}'. Must be 'AM' or 'PM'")

    time_parts = time_part.split(":")
    if len(time_parts) != 2:
        raise ValueError(f"Invalid time format: '{time_part}'. Expected 'HH:MM'")

    try:
        hour = int(time_parts[0])
        minute = int(time_parts[1])
    except ValueError as e:
        raise ValueError(f"Invalid time values: {e}") from e

    if hour < 1 or hour > 12:
        raise ValueError(f"Invalid hour: {hour}. Must be between 1 and 12")

    if minute < 0 or minute > 59:
        raise ValueError(f"Invalid minute: {minute}. Must be between 0 and 59")

    # Handle 12-hour to 24-hour edge cases
    if period == "PM" and hour != 12:
        hour += 12
    elif period == "AM" and hour == 12:
        hour = 0

    return hour, minute
