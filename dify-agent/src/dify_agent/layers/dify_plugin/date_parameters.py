"""Internal stdlib-only date and date-range coercion for Dify tool parameters.

Mirrors the ``date`` and ``date-range`` casting rules and ``ValueError``
diagnostics in ``api/core/plugin/entities/parameters.py``. This module stays
internal to ``dify_agent.layers`` (not re-exported in
``dify_agent.layers.dify_plugin.__all__``) and is shared by two callers:

- ``dify_agent.layers.dify_plugin.tools_layer`` normalizes model-supplied,
  hidden ``runtime_parameters``, and default values before plugin-daemon
  dispatch.
- ``dify_agent.layers.tool_call_limits`` projects declared core-tool values
  for pre-quota validation mirroring API ``Tool.invoke``.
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
    """Normalize a ``date`` value to ``""`` or a strict ``YYYY-MM-DD`` string.

    ``None`` and ``""`` normalize to ``""``; all other values are validated via
    :func:`validate_date` and raise ``ValueError`` on invalid type, calendar
    date, or non-canonical formatting.
    """
    if value is None or value == "":
        return ""
    return validate_date(value)


def cast_date_range_value(value: object) -> dict[str, str]:
    """Normalize a ``date-range`` value to a dict of ``start``/``end`` dates.

    ``None``, ``""``, and whitespace-only strings normalize to ``{}``. Dicts
    retain only non-empty ``"start"`` and ``"end"`` entries (dropping
    unrecognized keys), validate each endpoint as ``YYYY-MM-DD``, and enforce
    ``start <= end``. Strings are parsed as JSON and validated as a dict when
    the decoded value is a JSON object; otherwise non-empty trimmed strings are
    validated as a single ``"start"`` date. Invalid inputs or reversed ranges
    raise ``ValueError`` with the API's diagnostics.
    """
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
