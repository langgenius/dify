"""Canonical plugin provider identities, independent of provider loading and persistence."""

import re


class InvalidProviderIdError(ValueError):
    """A provider id is neither canonical nor shorthand. A ValueError, as callers have always caught."""


def normalize_provider_id(value: str) -> str:
    """Expand shorthand provider IDs to canonical IDs without I/O.

    Preconditions: value is a provider ID string.
    Postconditions: returns the canonical organization/plugin/provider ID when the whole value
    matches the shorthand or canonical pattern; raises InvalidProviderIdError otherwise. The
    whole value must match, so trailing newlines are rejected.
    """
    if re.fullmatch(r"[a-z0-9_-]+/[a-z0-9_-]+/[a-z0-9_-]+", value):
        return value
    if re.fullmatch(r"[a-z0-9_-]+", value):
        return f"langgenius/{value}/{value}"
    raise InvalidProviderIdError(f"Invalid plugin id {value}")


def normalize_tool_provider_id(value: str) -> str:
    """Normalize a provider ID with tool aliases without loading providers.

    Preconditions: value is a provider ID string.
    Postconditions: returns the canonical ID with tool alias mapping applied; raises
    InvalidProviderIdError when normalize_provider_id rejects the value.
    """
    organization, plugin_name, provider_name = normalize_provider_id(value).split("/")
    if organization == "langgenius" and provider_name in ("jina", "siliconflow", "stepfun", "gitee_ai"):
        plugin_name = f"{provider_name}_tool"
    return f"{organization}/{plugin_name}/{provider_name}"
