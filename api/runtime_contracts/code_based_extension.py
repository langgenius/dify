"""Contracts shared by deployment extensions and their catalog."""

from enum import StrEnum, auto
from typing import Any

from pydantic import BaseModel


class ExtensionModule(StrEnum):
    MODERATION = auto()
    EXTERNAL_DATA_TOOL = auto()


class ExtensionMetadata(BaseModel, frozen=True):
    """Only registry facts are shared. Missing labels and form schemas remain absent."""

    name: str
    builtin: bool
    label: dict[str, Any] | None = None
    form_schema: list[dict[str, Any]] | None = None


class Extensible:
    """Common runtime state for moderation and external data tool implementations."""

    module: ExtensionModule
    name: str
    tenant_id: str
    config: dict[str, Any] | None = None

    def __init__(self, tenant_id: str, config: dict[str, Any] | None = None):
        """Bind the caller's tenant and optional configuration without loading external state."""
        self.tenant_id = tenant_id
        self.config = config
