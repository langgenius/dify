"""Canonical plugin provider identities, independent of provider loading and persistence."""

import re


class InvalidProviderIdError(ValueError):
    """A provider id is neither canonical nor shorthand. A ValueError, as callers have always caught."""


def normalize_provider_id(value: str) -> str:
    """Expand shorthand provider IDs; return canonical IDs or raise ValueError without I/O."""
    if re.fullmatch(r"^[a-z0-9_-]+\/[a-z0-9_-]+\/[a-z0-9_-]+$", value):
        return value
    if re.fullmatch(r"^[a-z0-9_-]+$", value):
        return f"langgenius/{value}/{value}"
    raise InvalidProviderIdError(f"Invalid plugin id {value}")


def normalize_tool_provider_id(value: str) -> str:
    """Normalize a provider ID with tool aliases; reject invalid IDs without loading providers."""
    organization, plugin_name, provider_name = normalize_provider_id(value).split("/")
    if organization == "langgenius" and provider_name in ("jina", "siliconflow", "stepfun", "gitee_ai"):
        plugin_name = f"{provider_name}_tool"
    return f"{organization}/{plugin_name}/{provider_name}"
