"""Date and date-range coercion for Dify tool parameters.

The API casts these values in ``api/core/plugin/entities/parameters.py`` before
dispatching to a plugin daemon. Dify Agent mirrors the same conversions so
model-supplied values reach the daemon in the shape it already expects.
"""

from datetime import date
import json


def validate_date(value: object, name: str = "date") -> str:
    """Return a strict ``YYYY-MM-DD`` string or raise the API's ``ValueError``."""
    if not isinstance(value, str):
        raise ValueError(f"The {name} parameter must be a string in YYYY-MM-DD format.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"The {name} parameter must be a valid date in YYYY-MM-DD format.") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"The {name} parameter must use YYYY-MM-DD format.")
    return value


def cast_date_value(value: object) -> str:
    """Return the daemon-facing value for a ``date`` parameter."""
    if value is None or value == "":
        return ""
    return validate_date(value)


def cast_date_range_value(value: object) -> dict[str, str]:
    """Return the daemon-facing value for a ``date-range`` parameter."""
    if value is None or value == "":
        return {}
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for key in ("start", "end"):
            if key not in value or value[key] is None or value[key] == "":
                continue
            out[key] = validate_date(value[key], f"date-range {key}")
        if out.get("start") and out.get("end") and out["start"] > out["end"]:
            raise ValueError("The date-range start date must not be after the end date.")
        return out
    if isinstance(value, str):
        try:
            parsed_value = json.loads(value)
        except json.JSONDecodeError:
            parsed_value = None
        if isinstance(parsed_value, dict):
            return cast_date_range_value(parsed_value)
        stripped = value.strip()
        if not stripped:
            return {}
        return {"start": validate_date(stripped, "date-range start")}
    raise ValueError("The date-range parameter must be a JSON object, JSON string, or empty.")
