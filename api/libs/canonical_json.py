"""Compare JSON values by what they say, not by how Python compares them."""

import json


def canonical(value: object) -> str:
    """A text form in which equal values are equal and ``True`` differs from ``1``."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=repr)


def same_value(first: object, second: object) -> bool:
    return canonical(first) == canonical(second)
