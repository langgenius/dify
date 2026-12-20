"""Source mode and outcome status shared by every DSL import flow.

The module imports nothing from the application so that framework-neutral slices can use these enums
without pulling in the App DSL entities next to them.
"""

from enum import StrEnum


class ImportMode(StrEnum):
    YAML_CONTENT = "yaml-content"
    YAML_URL = "yaml-url"


class ImportStatus(StrEnum):
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed-with-warnings"
    PENDING = "pending"
    FAILED = "failed"
