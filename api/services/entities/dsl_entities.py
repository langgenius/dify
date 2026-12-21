from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, Self, TypedDict
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from constants.dsl_version import CURRENT_APP_DSL_VERSION, UNVERSIONED_DSL_VERSION
from core.plugin.entities.plugin import PluginDependency
from core.tools.entities.tool_entities import EmojiIconDict, WorkflowToolParameterConfiguration
from graphon.model_runtime.utils.encoders import jsonable_encoder
from libs.helper import alphanumeric, uuid_value
from models.model import App, AppMode, IconType
from services.dsl_version import check_version_compatibility
from services.entities.app_list_entities import AppListMode, app_list_mode_includes
from services.entities.dsl_import_status import ImportStatus
from services.errors.app import AppImportListModeMismatchError

if TYPE_CHECKING:
    from services.workflow.contracts import WorkflowSnapshot


@dataclass(frozen=True, slots=True)
class AppDslOverwriteTarget:
    """Persistence-neutral overwrite facts; ``workflow=None`` means the App has no draft.

    Workflow variables remain encrypted so loading a target never requires key I/O.
    """

    mode: AppMode
    workflow: WorkflowSnapshot | None


class AppDslOverwriteStore(Protocol):
    def snapshot(
        self, *, tenant_id: str, account_id: str, app_id: str, rbac_allowed: bool
    ) -> AppDslOverwriteTarget | None:
        """Authorize the target and materialize its encrypted draft in a short read session."""
        ...

    def load(self, *, tenant_id: str, account_id: str, app_id: str, rbac_allowed: bool) -> AppDslOverwriteTarget | None:
        """Recheck the scoped target using the supplied RBAC verdict in the enclosing import transaction.

        Return immutable facts, or None for a missing/non-normal App in the tenant; raise
        NoPermissionError if neither RBAC nor maintainership permits overwriting. ORM state
        stays inside the repository, and this read never commits or rolls back the import.
        """
        ...


def dsl_app_mode(data: object) -> AppMode | None:
    """The ``app.mode`` a parsed DSL declares; None when it declares none. An unknown mode raises ValueError."""
    app_data = data.get("app") if isinstance(data, Mapping) else None
    mode = app_data.get("mode") if isinstance(app_data, Mapping) else None
    return AppMode(mode) if isinstance(mode, str) else None


def ensure_import_listed(list_mode: AppListMode | None, app_mode: AppMode | None) -> None:
    """Reject an app the list filtered by ``list_mode`` does not show.

    Without a list mode or an app mode nothing is checked: the import's own validation reports a DSL without
    a mode.
    """
    if list_mode is not None and app_mode is not None and not app_list_mode_includes(list_mode, app_mode):
        raise AppImportListModeMismatchError(list_mode=list_mode, app_mode=app_mode)


class AppImportParams(BaseModel):
    mode: str = Field(..., description="Import mode")
    list_mode: AppListMode | None = Field(
        default=None,
        description="Import only an app that the app list filtered by this mode shows: 'all' rejects Agents, "
        "'agent' accepts only Agents. Omitted, any app type is imported.",
    )
    template_id: UUID | None = None
    version_id: UUID | None = None
    package_url: str | None = None
    yaml_content: str | None = None
    yaml_url: str | None = None
    name: str | None = None
    description: str | None = None
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    app_id: str | None = None


class DraftGuardedImportParams(AppImportParams):
    """An overwrite that saves only while the draft's ``draft_token`` still equals ``draft_hash``."""

    draft_hash: str | None = None


@dataclass(frozen=True, slots=True)
class AppDslExportData:
    """Materialized export input; remote dependencies can be resolved after closing the read transaction."""

    tenant_id: str
    data: dict[str, Any]
    dependency_identifiers: list[str]


class PendingImportOwner(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    tenant_id: str
    account_id: str

    def is_accessible_by(self, *, tenant_id: str | None, account_id: str) -> bool:
        return tenant_id is not None and (self.tenant_id, self.account_id) == (tenant_id, account_id)


OLDER_DSL_VERSION_WARNING_CODE: Final = "dsl_version_older"


class DslImportWarning(BaseModel):
    """Something an import could not carry over as written, such as a reference missing in the target workspace."""

    code: str
    path: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def older_version(cls, declared_version: str | None, current_version: str) -> Self:
        """Why an import of an older minor DSL version completes with warnings.

        ``declared_version`` is ``None`` for a DSL without a version, which is read as the first version.
        """
        stated = (
            f"The DSL is version {declared_version}"
            if declared_version
            else f"The DSL has no version, so it was read as {UNVERSIONED_DSL_VERSION}"
        )
        return cls(
            code=OLDER_DSL_VERSION_WARNING_CODE,
            path="version",
            message=(
                f"{stated}, older than this server's {current_version}. "
                "It was imported as is; check the result before publishing."
            ),
            details={"imported_version": declared_version, "current_version": current_version},
        )


def check_declared_version(
    declared_version: str | None, current_version: str
) -> tuple[ImportStatus, list[DslImportWarning]]:
    """The import status for a DSL's ``version`` value, with the warning that explains a warnings status."""
    status = check_version_compatibility(declared_version or UNVERSIONED_DSL_VERSION, current_version)
    if status != ImportStatus.COMPLETED_WITH_WARNINGS:
        return status, []
    return status, [DslImportWarning.older_version(declared_version or None, current_version)]


class PackagedWorkflowTool(BaseModel):
    """A workflow the packaged App calls through a Workflow Tool, stored as a nested single-App archive.

    ``provider_id`` is the tool's id in the exporting workspace, which the packaged DSLs still reference.
    """

    model_config = ConfigDict(extra="ignore")

    id: str = Field(pattern=r"^w_[0-9]{6}$")
    path: str
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    label: str = Field(max_length=255)
    icon: EmojiIconDict
    description: str
    parameters: list[WorkflowToolParameterConfiguration]
    labels: list[str]
    privacy_policy: str

    @field_validator("provider_id")
    @classmethod
    def validate_provider_id(cls, value: str) -> str:
        uuid_value(value)
        return value

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return alphanumeric(value)

    @model_validator(mode="after")
    def validate_path(self) -> Self:
        if self.path != f"{self.id}.ifpkg":
            raise ValueError("workflow tool path must be the resource id with an .ifpkg extension")
        return self


class AppImportPackage(Protocol):
    """Validated App archive used by import orchestration and resource materialization."""

    dsl: str
    workflow_tools: list[PackagedWorkflowTool]

    @property
    def has_resources(self) -> bool: ...

    def materialize_icons(self, *, data: dict[str, Any], tenant_id: str, account_id: str) -> None: ...

    def materialize_agents(
        self, *, tenant_id: str, account_id: str
    ) -> tuple[dict[str, Any], list[DslImportWarning]]: ...

    def open_workflow_tool(self, tool: PackagedWorkflowTool) -> AppImportPackage: ...

    def close(self) -> None: ...


class Import(BaseModel):
    id: str
    status: ImportStatus
    app_id: str | None = None
    app_mode: AppMode | None = None
    app_created: bool = Field(default=False, exclude=True)
    permission_keys: list[str] = Field(default_factory=list)
    current_dsl_version: str = CURRENT_APP_DSL_VERSION
    imported_dsl_version: str = ""
    error: str = ""
    warnings: list[DslImportWarning] = Field(default_factory=list)

    @property
    def created_app_id(self) -> str | None:
        """The app id when the import completed by creating a new app; None for overwrites and unfinished imports."""
        if self.app_created and self.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}:
            return self.app_id
        return None


class CheckDependenciesResult(BaseModel):
    leaked_dependencies: list[PluginDependency] = Field(default_factory=list)


class AppDslMetadata(TypedDict):
    """Fixed App fields projected by DSL exports."""

    name: str
    mode: str
    icon: str | None
    icon_type: str | None
    icon_background: str | None
    description: str
    use_icon_as_answer_icon: bool


class AppDslHeader(TypedDict):
    """Detached version, kind and App metadata shared across export formats."""

    version: str
    kind: Literal["app"]
    app: AppDslMetadata


def make_app_dsl(app: App) -> AppDslHeader:
    """Project an admitted App into the detached DSL header for export."""
    return {
        "version": CURRENT_APP_DSL_VERSION,
        "kind": "app",
        "app": {
            "name": app.name,
            "mode": app.mode.value if isinstance(app.mode, AppMode) else app.mode,
            "icon": app.icon,
            "icon_type": app.icon_type.value if isinstance(app.icon_type, IconType) else app.icon_type,
            "icon_background": app.icon_background,
            "description": app.description,
            "use_icon_as_answer_icon": app.use_icon_as_answer_icon,
        },
    }


def serialize_app_dsl(data: Mapping[str, Any], dependencies: Sequence[PluginDependency]) -> str:
    """Serialize standalone DSL data and resolved dependencies without mutating the input."""
    export_data = dict(data)
    export_data["dependencies"] = [jsonable_encoder(item.model_dump()) for item in dependencies]
    return yaml.dump(export_data, allow_unicode=True)
