import io
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, TypedDict

from flask import request, send_file
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, RootModel
from sqlalchemy.orm import Session
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import Forbidden

from configs import dify_config
from controllers.common.errors import InvalidArgumentError
from controllers.common.fields import BinaryFileResponse, SuccessResponse
from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import (
    query_params_from_model,
    register_enum_models,
    register_response_schema_models,
    register_schema_models,
)
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace import plugin_permission_required
from controllers.console.workspace.error import PluginOperationError
from controllers.console.wraps import (
    RBACPermission,
    account_initialization_required,
    local_plugin_package_paid_plan_required,
    model_validate,
    plugin_debugging_paid_plan_required,
    rbac_permission_required,
    setup_required,
    with_current_tenant_id,
    with_current_user,
    with_current_user_id,
)
from core.helper.position_helper import is_filtered
from core.plugin.entities.bundle import PluginBundleDependency
from core.plugin.entities.parameters import PluginParameterOption
from core.plugin.entities.plugin import (
    PluginCategory,
    PluginDeclaration,
    PluginEntity,
    PluginInstallationSource,
)
from core.plugin.entities.plugin_daemon import (
    PluginDaemonInnerError,
    PluginDecodeResponse,
    PluginInstallTask,
    PluginInstallTaskStartResponse,
)
from core.plugin.impl.exc import PluginDaemonClientSideError
from core.plugin.plugin_service import PluginService
from core.tools.builtin_tool.providers._positions import BuiltinToolProviderSort
from core.tools.entities.api_entities import ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from core.tools.tool_manager import ToolManager
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from graphon.model_runtime.utils.encoders import jsonable_encoder
from libs.external_api import error_responses
from libs.flask_restx_compat import BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY
from libs.helper import dump_response
from libs.login import login_required
from machinery.context import RequestContext
from models.account import (
    Account,
    TenantAccountRole,
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategy,
    TenantPluginAutoUpgradeStrategySetting,
    TenantPluginDebugPermission,
    TenantPluginInstallPermission,
)
from models.provider_ids import ToolProviderID
from services.entities.model_provider_entities import ProviderEntityResponse
from services.plugin.plugin_auto_upgrade_service import PluginAutoUpgradeService
from services.plugin.plugin_permission_service import PluginPermissionService
from services.tools.tools_transform_service import ToolTransformService

_PLUGIN_PACKAGE_UPLOAD_PARAMS = {
    "pkg": {
        "description": "Plugin package to upload",
        "in": "formData",
        "type": "file",
        "required": True,
    }
}

_PLUGIN_BUNDLE_UPLOAD_PARAMS = {
    "bundle": {
        "description": "Plugin bundle to upload",
        "in": "formData",
        "type": "file",
        "required": True,
    }
}


class AutoUpgradeSettingsResponse(TypedDict):
    strategy_setting: TenantPluginAutoUpgradeStrategySetting
    upgrade_time_of_day: int
    upgrade_mode: TenantPluginAutoUpgradeMode
    exclude_plugins: list[str]
    include_plugins: list[str]


def _parse_parameter_values_query(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError("parameter_values must be valid JSON") from e
    if not isinstance(data, dict):
        raise ValueError("parameter_values must be a JSON object")
    return data


class ParserList(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number")
    page_size: int = Field(default=256, ge=1, le=256, description="Page size (1-256)")


type PluginCategoryListLanguage = Literal["en_US", "zh_Hans", "ja_JP", "pt_BR"]


class PluginCategoryListQuery(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number")
    page_size: int = Field(default=256, ge=1, le=256, description="Page size (1-256)")
    query: str = Field(default="", max_length=256, description="Case-insensitive search query")
    tags: list[str] = Field(default_factory=list, max_length=128, description="Match any plugin tag")
    language: Literal["en_US", "zh_Hans", "ja_JP", "pt_BR"] = Field(
        default="en_US", description="Language used for localized label and description search"
    )


class PluginInstalledIdsQuery(BaseModel):
    category: PluginCategory = Field(description="Plugin category to include")


class ParserLatest(BaseModel):
    plugin_ids: list[str]


class ParserIcon(BaseModel):
    tenant_id: str
    filename: str


class ParserAsset(BaseModel):
    plugin_unique_identifier: str
    file_name: str


class ParserGithubUpload(BaseModel):
    repo: str
    version: str
    package: str


class ParserPluginIdentifiers(BaseModel):
    plugin_unique_identifiers: list[str]


class ParserGithubInstall(BaseModel):
    plugin_unique_identifier: str
    repo: str
    version: str
    package: str


class ParserPluginIdentifierQuery(BaseModel):
    plugin_unique_identifier: str


class ParserTasks(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number")
    page_size: int = Field(default=256, ge=1, le=256, description="Page size (1-256)")


class ParserMarketplaceUpgrade(BaseModel):
    original_plugin_unique_identifier: str
    new_plugin_unique_identifier: str


class ParserGithubUpgrade(BaseModel):
    original_plugin_unique_identifier: str
    new_plugin_unique_identifier: str
    repo: str
    version: str
    package: str


class ParserUninstall(BaseModel):
    plugin_installation_id: str
    preserve_credentials: bool = False


class ParserPermissionChange(BaseModel):
    install_permission: TenantPluginInstallPermission = TenantPluginInstallPermission.EVERYONE
    debug_permission: TenantPluginDebugPermission = TenantPluginDebugPermission.EVERYONE


class ParserDynamicOptions(BaseModel):
    plugin_id: str
    provider: str
    action: str
    parameter: str
    credential_id: str | None = None
    provider_type: Literal["tool", "trigger"]
    parameter_values: str | None = None


class ParserDynamicOptionsWithCredentials(BaseModel):
    plugin_id: str
    provider: str
    action: str
    parameter: str
    credential_id: str
    credentials: Mapping[str, Any]
    parameter_values: Mapping[str, Any] | None = None


class PluginDynamicTreeOptionsQuery(BaseModel):
    plugin_id: str
    provider: str
    action: str
    parameter: str
    credential_id: str | None = None
    parameter_values: str | None = None


class PluginPermissionSettingsPayload(BaseModel):
    install_permission: TenantPluginInstallPermission = TenantPluginInstallPermission.EVERYONE
    debug_permission: TenantPluginDebugPermission = TenantPluginDebugPermission.EVERYONE


class PluginAutoUpgradeSettingsPayload(BaseModel):
    strategy_setting: TenantPluginAutoUpgradeStrategySetting = TenantPluginAutoUpgradeStrategySetting.FIX_ONLY
    upgrade_time_of_day: int = 0
    upgrade_mode: TenantPluginAutoUpgradeMode = TenantPluginAutoUpgradeMode.EXCLUDE
    exclude_plugins: list[str] = Field(default_factory=list)
    include_plugins: list[str] = Field(default_factory=list)


class PluginAutoUpgradeChangeResponse(ResponseModel):
    success: bool
    message: str | None = None


class PluginAutoUpgradeSettingsResponseModel(ResponseModel):
    strategy_setting: TenantPluginAutoUpgradeStrategySetting
    upgrade_time_of_day: int
    upgrade_mode: TenantPluginAutoUpgradeMode
    exclude_plugins: list[str]
    include_plugins: list[str]


class PluginAutoUpgradeFetchResponse(ResponseModel):
    category: TenantPluginAutoUpgradeCategory
    auto_upgrade: PluginAutoUpgradeSettingsResponseModel


class PluginDeclarationResponse(ResponseModel):
    version: str
    author: str | None
    name: str
    description: I18nObject
    icon: str
    icon_dark: str | None = None
    label: I18nObject
    category: PluginCategory
    created_at: datetime
    resource: Mapping[str, Any]
    plugins: Mapping[str, list[str] | None]
    tags: list[str] = Field(default_factory=list)
    repo: str | None = None
    verified: bool = False
    tool: Mapping[str, Any] | None = None
    model: ProviderEntityResponse | None = None
    endpoint: Mapping[str, Any] | None = None
    agent_strategy: Mapping[str, Any] | None = None
    datasource: Mapping[str, Any] | None = None
    trigger: Mapping[str, Any] | None = None
    meta: Mapping[str, Any]


class ParserAutoUpgradeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: TenantPluginAutoUpgradeCategory
    auto_upgrade: PluginAutoUpgradeSettingsPayload


class ParserAutoUpgradeFetch(BaseModel):
    category: TenantPluginAutoUpgradeCategory


class ParserExcludePlugin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin_id: str
    category: TenantPluginAutoUpgradeCategory


class ParserReadme(BaseModel):
    plugin_unique_identifier: str
    language: str = Field(default="en-US")


class PluginDebuggingKeyResponse(ResponseModel):
    key: str
    host: str
    port: int


class PluginCategoryInstalledPluginResponse(ResponseModel):
    id: str
    name: str
    tenant_id: str
    plugin_id: str
    plugin_unique_identifier: str
    endpoints_active: int
    endpoints_setups: int
    installation_id: str
    declaration: PluginDeclarationResponse
    runtime_type: str
    version: str
    created_at: datetime
    updated_at: datetime
    source: PluginInstallationSource
    checksum: str
    meta: Mapping[str, Any]


class PluginCategoryBuiltinToolResponse(ResponseModel):
    model_config = ConfigDict(extra="allow")

    author: str
    name: str
    label: I18nObject
    description: I18nObject
    parameters: list[Mapping[str, Any]] | None = None
    labels: list[str]
    output_schema: Mapping[str, object]


class PluginCategoryBuiltinToolProviderResponse(ResponseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    author: str
    name: str
    plugin_id: str | None
    plugin_unique_identifier: str | None
    description: I18nObject
    icon: str | Mapping[str, str]
    icon_dark: str | Mapping[str, str] | None
    label: I18nObject
    type: ToolProviderType
    team_credentials: Mapping[str, object]
    is_team_authorization: bool
    allow_delete: bool
    tools: list[PluginCategoryBuiltinToolResponse]
    labels: list[str]


class PluginCategoryListResponse(ResponseModel):
    plugins: list[PluginCategoryInstalledPluginResponse]
    builtin_tools: list[PluginCategoryBuiltinToolProviderResponse]
    has_more: bool


class PluginBundleUploadResponse(RootModel[list[PluginBundleDependency]]):
    pass


class PluginListResponse(ResponseModel):
    plugins: list[PluginEntity]
    total: int


class PluginInstalledIdsResponse(ResponseModel):
    plugin_ids: list[str]


class PluginVersionsResponse(ResponseModel):
    versions: Mapping[str, PluginService.LatestPluginCache | None]


class PluginInstallationItemResponse(ResponseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    tenant_id: str
    endpoints_setups: int
    endpoints_active: int
    runtime_type: str
    source: PluginInstallationSource
    meta: Mapping[str, Any]
    plugin_id: str
    plugin_unique_identifier: str
    version: str
    checksum: str
    declaration: PluginDeclarationResponse


class PluginInstallationsResponse(ResponseModel):
    plugins: list[PluginInstallationItemResponse]


class PluginManifestResponse(ResponseModel):
    manifest: PluginDeclaration


class PluginTasksResponse(ResponseModel):
    tasks: list[PluginInstallTask]


class PluginTaskResponse(ResponseModel):
    task: PluginInstallTask


class PluginPermissionResponse(ResponseModel):
    install_permission: TenantPluginInstallPermission
    debug_permission: TenantPluginDebugPermission


class PluginDynamicOptionsResponse(ResponseModel):
    options: list[PluginParameterOption]


class PluginOperationSuccessResponse(ResponseModel):
    success: bool
    message: str | None = None


class PluginReadmeResponse(ResponseModel):
    readme: str


register_schema_models(
    console_ns,
    ParserList,
    PluginCategoryListQuery,
    PluginInstalledIdsQuery,
    PluginAutoUpgradeSettingsPayload,
    PluginPermissionSettingsPayload,
    ParserLatest,
    ParserIcon,
    ParserAsset,
    ParserGithubUpload,
    ParserPluginIdentifiers,
    ParserGithubInstall,
    ParserPluginIdentifierQuery,
    ParserTasks,
    ParserMarketplaceUpgrade,
    ParserGithubUpgrade,
    ParserUninstall,
    ParserPermissionChange,
    ParserDynamicOptions,
    ParserDynamicOptionsWithCredentials,
    PluginDynamicTreeOptionsQuery,
    ParserAutoUpgradeChange,
    ParserAutoUpgradeFetch,
    ParserExcludePlugin,
    ParserReadme,
)
register_response_schema_models(
    console_ns,
    PluginAutoUpgradeChangeResponse,
    PluginAutoUpgradeFetchResponse,
    PluginAutoUpgradeSettingsResponseModel,
    BinaryFileResponse,
    PluginCategoryBuiltinToolProviderResponse,
    PluginCategoryBuiltinToolResponse,
    PluginCategoryInstalledPluginResponse,
    PluginCategoryListResponse,
    PluginBundleUploadResponse,
    PluginDecodeResponse,
    PluginDebuggingKeyResponse,
    PluginDynamicOptionsResponse,
    PluginInstallationsResponse,
    PluginInstalledIdsResponse,
    PluginInstallTaskStartResponse,
    PluginListResponse,
    PluginManifestResponse,
    PluginOperationSuccessResponse,
    PluginPermissionResponse,
    PluginReadmeResponse,
    PluginTaskResponse,
    PluginTasksResponse,
    PluginVersionsResponse,
    SuccessResponse,
)

register_enum_models(
    console_ns,
    TenantPluginDebugPermission,
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategySetting,
    TenantPluginInstallPermission,
)


def _missing_auto_upgrade_settings(tenant_id: str) -> AutoUpgradeSettingsResponse:
    """Represent a missing persisted strategy as effectively disabled."""
    return {
        "strategy_setting": TenantPluginAutoUpgradeStrategySetting.DISABLED,
        "upgrade_time_of_day": PluginAutoUpgradeService.default_upgrade_time_of_day(tenant_id),
        "upgrade_mode": TenantPluginAutoUpgradeMode.EXCLUDE,
        "exclude_plugins": [],
        "include_plugins": [],
    }


def _auto_upgrade_settings_to_dict(strategy: TenantPluginAutoUpgradeStrategy) -> AutoUpgradeSettingsResponse:
    return {
        "strategy_setting": strategy.strategy_setting,
        "upgrade_time_of_day": strategy.upgrade_time_of_day,
        "upgrade_mode": strategy.upgrade_mode,
        "exclude_plugins": strategy.exclude_plugins,
        "include_plugins": strategy.include_plugins,
    }


def _read_upload_content(file: FileStorage, max_size: int) -> bytes:
    """
    Read the uploaded file and validate its actual size before delegating to the plugin service.

    FileStorage.content_length is not reliable for multipart test uploads and may be zero even when
    content exists, so the controllers validate against the loaded bytes instead.
    """
    content = file.stream.read()
    if len(content) > max_size:
        raise ValueError("File size exceeds the maximum allowed size")

    return content


def _localized_builtin_tool_text(value: I18nObject, language: PluginCategoryListLanguage) -> str:
    return value.to_dict()[language] or value.en_US


def _builtin_tool_provider_matches_filters(
    provider: ToolProviderApiEntity,
    *,
    query: str,
    tags: Sequence[str],
    language: PluginCategoryListLanguage,
) -> bool:
    if tags and not any(tag in provider.labels for tag in tags):
        return False
    if not query:
        return True

    lower_query = query.lower()
    candidates = (
        provider.name,
        _localized_builtin_tool_text(provider.label, language),
        _localized_builtin_tool_text(provider.description, language),
    )
    return any(lower_query in candidate.lower() for candidate in candidates)


def _list_hardcoded_builtin_tool_providers(
    tenant_id: str,
    *,
    query: str = "",
    tags: Sequence[str] = (),
    language: PluginCategoryListLanguage = "en_US",
) -> list[dict[str, Any]]:
    """List builtin providers using the same search and tag semantics as category plugins."""
    db_builtin_providers = {
        str(ToolProviderID(provider.provider)): provider
        for provider in ToolManager.list_default_builtin_providers(tenant_id)
    }
    builtin_providers = []

    for provider in ToolManager.list_hardcoded_providers():
        if is_filtered(
            include_set=dify_config.POSITION_TOOL_INCLUDES_SET,
            exclude_set=dify_config.POSITION_TOOL_EXCLUDES_SET,
            data=provider,
            name_func=lambda provider_controller: provider_controller.entity.identity.name,
        ):
            continue

        user_provider = ToolTransformService.builtin_provider_to_user_provider(
            provider_controller=provider,
            db_provider=db_builtin_providers.get(provider.entity.identity.name),
            decrypt_credentials=False,
        )
        if not _builtin_tool_provider_matches_filters(
            user_provider,
            query=query,
            tags=tags,
            language=language,
        ):
            continue
        ToolTransformService.repack_provider(tenant_id=tenant_id, provider=user_provider)
        builtin_providers.append(user_provider)

    return [provider.to_dict() for provider in BuiltinToolProviderSort.sort(builtin_providers)]


@console_ns.route("/workspaces/current/plugin/debugging-key")
class PluginDebuggingKeyApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.response(200, "Success", console_ns.models[PluginDebuggingKeyResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_DEBUG, Workspace()))
    @plugin_permission_required(debug_required=True)
    @plugin_debugging_paid_plan_required
    @with_current_tenant_id
    def get(self, tenant_id: str):
        try:
            return {
                "key": PluginService.get_debugging_key(tenant_id),
                "host": dify_config.PLUGIN_REMOTE_INSTALL_HOST,
                "port": dify_config.PLUGIN_REMOTE_INSTALL_PORT,
            }
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/list")
class PluginListApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserList))
    @console_ns.response(200, "Success", console_ns.models[PluginListResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user_id
    @with_current_tenant_id
    @model_validate(ParserList)
    def get(self, req_data: ParserList, tenant_id: str, user_id: str):
        try:
            plugins_with_total = PluginService.list_with_total(tenant_id, user_id, req_data.page, req_data.page_size)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder({"plugins": plugins_with_total.list, "total": plugins_with_total.total})


@console_ns.route("/workspaces/current/plugin/<string:category>/list")
class PluginCategoryListApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(PluginCategoryListQuery))
    @console_ns.response(200, "Success", console_ns.models[PluginCategoryListResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    def get(self, tenant_id: str, category: str):
        args = PluginCategoryListQuery.model_validate(
            {**request.args.to_dict(flat=True), "tags": request.args.getlist("tags")}
        )

        try:
            plugin_category = PluginCategory(category)
        except ValueError as caught_error:
            raise InvalidArgumentError("invalid plugin category") from caught_error

        try:
            plugins = PluginService.list_by_category(
                tenant_id,
                plugin_category,
                args.page,
                args.page_size,
                query=args.query,
                tags=args.tags,
                language=args.language,
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        builtin_tools = []
        if plugin_category == PluginCategory.Tool:
            builtin_tools = _list_hardcoded_builtin_tool_providers(
                tenant_id,
                query=args.query,
                tags=args.tags,
                language=args.language,
            )

        return dump_response(
            PluginCategoryListResponse,
            {
                "plugins": jsonable_encoder(plugins.list),
                "builtin_tools": builtin_tools,
                "has_more": plugins.has_more,
            },
        )


@console_ns.route("/workspaces/current/plugin/installed-ids")
class PluginInstalledIdsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(PluginInstalledIdsQuery))
    @console_ns.response(200, "Success", console_ns.models[PluginInstalledIdsResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @model_validate(PluginInstalledIdsQuery)
    def get(self, req_data: PluginInstalledIdsQuery, tenant_id: str):
        try:
            plugin_ids = PluginService.list_installed_plugin_ids(tenant_id, req_data.category)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return dump_response(PluginInstalledIdsResponse, {"plugin_ids": plugin_ids})


@console_ns.route("/workspaces/current/plugin/list/latest-versions")
class PluginListLatestVersionsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserLatest.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginVersionsResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @model_validate(ParserLatest)
    def post(self, req_data: ParserLatest):
        try:
            versions = PluginService.list_latest_versions(req_data.plugin_ids)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder({"versions": versions})


@console_ns.route("/workspaces/current/plugin/list/installations/ids")
class PluginListInstallationsFromIdsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserLatest.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallationsResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @model_validate(ParserLatest)
    def post(self, req_data: ParserLatest, tenant_id: str):
        try:
            plugins = PluginService.list_installations_from_ids(tenant_id, req_data.plugin_ids)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder({"plugins": plugins})


@console_ns.route("/workspaces/current/plugin/icon")
class PluginIconApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserIcon))
    @console_ns.doc(
        produces=["*/*"],
        vendor={BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY: ["*/*"]},
    )
    @console_ns.response(200, "Success", console_ns.models[BinaryFileResponse.__name__])
    @setup_required
    @model_validate(ParserIcon)
    def get(self, req_data: ParserIcon):
        try:
            icon_bytes, mimetype = PluginService.get_asset(req_data.tenant_id, req_data.filename)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        icon_cache_max_age = dify_config.TOOL_ICON_CACHE_MAX_AGE
        return send_file(io.BytesIO(icon_bytes), mimetype=mimetype, max_age=icon_cache_max_age)


@console_ns.route("/workspaces/current/plugin/asset")
class PluginAssetApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserAsset))
    @console_ns.doc(
        produces=["application/octet-stream"],
        vendor={BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY: ["application/octet-stream"]},
    )
    @console_ns.response(200, "Success", console_ns.models[BinaryFileResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @model_validate(ParserAsset)
    def get(self, req_data: ParserAsset, tenant_id: str):
        try:
            binary = PluginService.extract_asset(tenant_id, req_data.plugin_unique_identifier, req_data.file_name)
            return send_file(io.BytesIO(binary), mimetype="application/octet-stream")
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/upload/pkg")
class PluginUploadFromPkgApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(consumes=["multipart/form-data"], params=_PLUGIN_PACKAGE_UPLOAD_PARAMS)
    @console_ns.response(200, "Success", console_ns.models[PluginDecodeResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    def post(self, tenant_id: str):
        file = request.files["pkg"]
        content = _read_upload_content(file, dify_config.PLUGIN_MAX_PACKAGE_SIZE)
        try:
            response = PluginService.upload_pkg(tenant_id, content)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/upload/github")
class PluginUploadFromGithubApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserGithubUpload.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginDecodeResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    @model_validate(ParserGithubUpload)
    def post(self, req_data: ParserGithubUpload, tenant_id: str):
        try:
            response = PluginService.upload_pkg_from_github(
                tenant_id, req_data.repo, req_data.version, req_data.package
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/upload/bundle")
class PluginUploadFromBundleApi(Resource):
    @console_ns.doc(consumes=["multipart/form-data"], params=_PLUGIN_BUNDLE_UPLOAD_PARAMS)
    @console_ns.response(200, "Success", console_ns.models[PluginBundleUploadResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    def post(self, tenant_id: str):
        file = request.files["bundle"]
        content = _read_upload_content(file, dify_config.PLUGIN_MAX_BUNDLE_SIZE)
        try:
            response = PluginService.upload_bundle(tenant_id, content)
        except PluginDaemonClientSideError as e:
            raise ValueError(e) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/install/pkg")
class PluginInstallFromPkgApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserPluginIdentifiers.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallTaskStartResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    @model_validate(ParserPluginIdentifiers)
    def post(self, req_data: ParserPluginIdentifiers, tenant_id: str):
        try:
            response = PluginService.install_from_local_pkg(tenant_id, req_data.plugin_unique_identifiers)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/install/github")
class PluginInstallFromGithubApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserGithubInstall.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallTaskStartResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    @model_validate(ParserGithubInstall)
    def post(self, req_data: ParserGithubInstall, tenant_id: str):
        try:
            response = PluginService.install_from_github(
                tenant_id,
                req_data.plugin_unique_identifier,
                req_data.repo,
                req_data.version,
                req_data.package,
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/install/marketplace")
class PluginInstallFromMarketplaceApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserPluginIdentifiers.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallTaskStartResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserPluginIdentifiers)
    def post(self, req_data: ParserPluginIdentifiers, tenant_id: str):
        try:
            response = PluginService.install_from_marketplace_pkg(tenant_id, req_data.plugin_unique_identifiers)
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder(response)


@console_ns.route("/workspaces/current/plugin/marketplace/pkg")
class PluginFetchMarketplacePkgApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserPluginIdentifierQuery))
    @console_ns.response(200, "Success", console_ns.models[PluginManifestResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserPluginIdentifierQuery)
    def get(self, req_data: ParserPluginIdentifierQuery, tenant_id: str):
        try:
            return jsonable_encoder(
                {
                    "manifest": PluginService.fetch_marketplace_pkg(
                        tenant_id,
                        req_data.plugin_unique_identifier,
                    )
                }
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/fetch-manifest")
class PluginFetchManifestApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserPluginIdentifierQuery))
    @console_ns.response(200, "Success", console_ns.models[PluginManifestResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_INSTALL, Workspace()))
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserPluginIdentifierQuery)
    def get(self, req_data: ParserPluginIdentifierQuery, tenant_id: str):
        try:
            return jsonable_encoder(
                {
                    "manifest": PluginService.fetch_plugin_manifest(
                        tenant_id, req_data.plugin_unique_identifier
                    ).model_dump()
                },
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/tasks")
class PluginFetchInstallTasksApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserTasks))
    @console_ns.response(200, "Success", console_ns.models[PluginTasksResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserTasks)
    def get(self, req_data: ParserTasks, tenant_id: str):
        try:
            return jsonable_encoder(
                {"tasks": PluginService.fetch_install_tasks(tenant_id, req_data.page, req_data.page_size)}
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/tasks/<task_id>")
class PluginFetchInstallTaskApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.response(200, "Success", console_ns.models[PluginTaskResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    def get(self, tenant_id: str, task_id: str):
        try:
            return jsonable_encoder({"task": PluginService.fetch_install_task(tenant_id, task_id)})
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/tasks/<task_id>/delete")
class PluginDeleteInstallTaskApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    def post(self, tenant_id: str, task_id: str):
        try:
            return {"success": PluginService.delete_install_task(tenant_id, task_id)}
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/tasks/delete_all")
class PluginDeleteAllInstallTaskItemsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    def post(self, tenant_id: str):
        try:
            return {"success": PluginService.delete_all_install_task_items(tenant_id)}
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/tasks/<task_id>/delete/<path:identifier>")
class PluginDeleteInstallTaskItemApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    def post(self, tenant_id: str, task_id: str, identifier: str):
        try:
            return {"success": PluginService.delete_install_task_item(tenant_id, task_id, identifier)}
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/upgrade/marketplace")
class PluginUpgradeFromMarketplaceApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserMarketplaceUpgrade.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallTaskStartResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_MODEL_CONFIG, Workspace()))
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserMarketplaceUpgrade)
    def post(self, req_data: ParserMarketplaceUpgrade, tenant_id: str):
        try:
            return jsonable_encoder(
                PluginService.upgrade_plugin_with_marketplace(
                    tenant_id, req_data.original_plugin_unique_identifier, req_data.new_plugin_unique_identifier
                )
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/upgrade/github")
class PluginUpgradeFromGithubApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserGithubUpgrade.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginInstallTaskStartResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_MODEL_CONFIG, Workspace()))
    @plugin_permission_required(install_required=True)
    @local_plugin_package_paid_plan_required
    @with_current_tenant_id
    @model_validate(ParserGithubUpgrade)
    def post(self, req_data: ParserGithubUpgrade, tenant_id: str):
        try:
            return jsonable_encoder(
                PluginService.upgrade_plugin_with_github(
                    tenant_id,
                    req_data.original_plugin_unique_identifier,
                    req_data.new_plugin_unique_identifier,
                    req_data.repo,
                    req_data.version,
                    req_data.package,
                )
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/uninstall")
class PluginUninstallApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserUninstall.__name__])
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_DELETE, Workspace()))
    @plugin_permission_required(install_required=True)
    @with_current_tenant_id
    @model_validate(ParserUninstall)
    def post(self, req_data: ParserUninstall, tenant_id: str):
        try:
            return {
                "success": PluginService.uninstall(
                    tenant_id,
                    req_data.plugin_installation_id,
                    preserve_credentials=req_data.preserve_credentials,
                )
            }
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e


@console_ns.route("/workspaces/current/plugin/permission/change")
class PluginChangePermissionApi(Resource):
    @console_ns.expect(console_ns.models[ParserPermissionChange.__name__])
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @with_current_tenant_id
    @model_validate(ParserPermissionChange)
    @with_session
    def post(self, session: Session, req_data: ParserPermissionChange, tenant_id: str, user: Account):
        if not user.is_admin_or_owner:
            raise Forbidden()

        set_permission_result = PluginPermissionService.change_permission(
            tenant_id, req_data.install_permission, req_data.debug_permission, session=session
        )
        if not set_permission_result:
            return jsonable_encoder({"success": False, "message": "Failed to set permission"})

        return jsonable_encoder({"success": True})


@console_ns.route("/workspaces/current/plugin/permission/fetch")
class PluginFetchPermissionApi(Resource):
    @console_ns.response(200, "Success", console_ns.models[PluginPermissionResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @with_session(write=False)
    def get(self, session: Session, tenant_id: str):
        permission = PluginPermissionService.get_permission(tenant_id, session=session)
        if not permission:
            return jsonable_encoder(
                {
                    "install_permission": TenantPluginInstallPermission.ADMINS,
                    "debug_permission": TenantPluginDebugPermission.EVERYONE,
                }
            )

        return jsonable_encoder(
            {
                "install_permission": permission.install_permission,
                "debug_permission": permission.debug_permission,
            }
        )


@console_ns.route("/workspaces/current/plugin/parameters/dynamic-options")
class PluginFetchDynamicSelectOptionsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(ParserDynamicOptions))
    @console_ns.response(200, "Success", console_ns.models[PluginDynamicOptionsResponse.__name__])
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN}),
        rbac_checks=(RBACCheck(RBACPermission.PLUGIN_MODEL_CONFIG, Workspace()),),
    )
    @model_validate(ParserDynamicOptions)
    def get(self, req_data: ParserDynamicOptions, context: RequestContext) -> dict[str, Any]:
        """Require an admitted caller; reject malformed sibling values before daemon I/O."""
        try:
            parameter_values = _parse_parameter_values_query(req_data.parameter_values)
            options = application_services().workspaces.plugin_parameters.get_dynamic_select_options(
                tenant_id=context.active_workspace_id,
                user_id=context.account_id,
                plugin_id=req_data.plugin_id,
                provider=req_data.provider,
                action=req_data.action,
                parameter=req_data.parameter,
                credential_id=req_data.credential_id,
                provider_type=req_data.provider_type,
                parameter_values=parameter_values,
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e
        except PluginDaemonInnerError as error:
            if error.code == -500:
                raise
            raise PluginOperationError(f"plugin daemon: {error.message}, code: {error.code}") from error

        return jsonable_encoder({"options": options})


@console_ns.route("/workspaces/current/plugin/parameters/dynamic-options-with-credentials")
class PluginFetchDynamicSelectOptionsWithCredentialsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.expect(console_ns.models[ParserDynamicOptionsWithCredentials.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginDynamicOptionsResponse.__name__])
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN}),
        rbac_checks=(RBACCheck(RBACPermission.CREDENTIAL_MANAGE, Workspace()),),
    )
    @model_validate(ParserDynamicOptionsWithCredentials)
    def post(self, req_data: ParserDynamicOptionsWithCredentials, context: RequestContext) -> dict[str, Any]:
        """Fetch dynamic options using credentials directly (for edit mode)."""

        try:
            options = application_services().workspaces.plugin_parameters.get_dynamic_select_options_with_credentials(
                tenant_id=context.active_workspace_id,
                user_id=context.account_id,
                plugin_id=req_data.plugin_id,
                provider=req_data.provider,
                action=req_data.action,
                parameter=req_data.parameter,
                credential_id=req_data.credential_id,
                credentials=req_data.credentials,
                parameter_values=dict(req_data.parameter_values) if req_data.parameter_values is not None else None,
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e

        return jsonable_encoder({"options": options})


@console_ns.route("/workspaces/current/plugin/parameters/dynamic-tree-options")
class PluginFetchDynamicTreeSelectOptionsApi(Resource):
    @error_responses(PluginOperationError)
    @console_ns.doc(params=query_params_from_model(PluginDynamicTreeOptionsQuery))
    @console_ns.response(200, "Success", console_ns.models[PluginDynamicOptionsResponse.__name__])
    @console_account_admission(
        allowed_roles=frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN}),
        rbac_checks=(RBACCheck(RBACPermission.PLUGIN_MODEL_CONFIG, Workspace()),),
    )
    @model_validate(PluginDynamicTreeOptionsQuery)
    def get(self, args: PluginDynamicTreeOptionsQuery, context: RequestContext) -> dict[str, Any]:
        """Require an admitted tool caller; return nested options with validated sibling values."""
        try:
            parameter_values = _parse_parameter_values_query(args.parameter_values)
            options = application_services().workspaces.plugin_parameters.get_dynamic_select_options(
                tenant_id=context.active_workspace_id,
                user_id=context.account_id,
                provider_type="tool",
                plugin_id=args.plugin_id,
                provider=args.provider,
                action=args.action,
                parameter=args.parameter,
                credential_id=args.credential_id,
                parameter_values=parameter_values,
            )
        except PluginDaemonClientSideError as e:
            raise PluginOperationError(e.description) from e
        except PluginDaemonInnerError as error:
            if error.code == -500:
                raise
            raise PluginOperationError(f"plugin daemon: {error.message}, code: {error.code}") from error

        return jsonable_encoder({"options": options})


@console_ns.route("/workspaces/current/plugin/auto-upgrade/change")
class PluginChangeAutoUpgradeApi(Resource):
    @console_ns.expect(console_ns.models[ParserAutoUpgradeChange.__name__])
    @console_ns.response(200, "Success", console_ns.models[PluginAutoUpgradeChangeResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_PREFERENCES, Workspace()))
    @with_current_user
    @with_current_tenant_id
    @model_validate(ParserAutoUpgradeChange)
    @with_session
    def post(self, session: Session, req_data: ParserAutoUpgradeChange, tenant_id: str, user: Account):
        if not dify_config.RBAC_ENABLED and not user.is_admin_or_owner:
            raise Forbidden()

        auto_upgrade = req_data.auto_upgrade
        set_auto_upgrade_strategy_result = PluginAutoUpgradeService.change_strategy(
            tenant_id,
            auto_upgrade.strategy_setting,
            auto_upgrade.upgrade_time_of_day,
            auto_upgrade.upgrade_mode,
            auto_upgrade.exclude_plugins,
            auto_upgrade.include_plugins,
            category=req_data.category,
            session=session,
        )
        if not set_auto_upgrade_strategy_result:
            return jsonable_encoder({"success": False, "message": "Failed to set auto upgrade strategy"})

        return jsonable_encoder({"success": True})


def _read_auto_upgrade_settings(
    tenant_id: str, category: TenantPluginAutoUpgradeCategory, *, session: Session
) -> AutoUpgradeSettingsResponse:
    """Read the tenant's strategy for category, or return defaults without writing."""
    strategy = PluginAutoUpgradeService.get_strategy(tenant_id, category, session=session)
    return _auto_upgrade_settings_to_dict(strategy) if strategy else _missing_auto_upgrade_settings(tenant_id)


@console_ns.route("/workspaces/current/plugin/auto-upgrade/fetch")
class PluginFetchAutoUpgradeApi(Resource):
    @console_ns.doc(params=query_params_from_model(ParserAutoUpgradeFetch))
    @console_ns.response(200, "Success", console_ns.models[PluginAutoUpgradeFetchResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @model_validate(ParserAutoUpgradeFetch)
    @with_session(write=False)
    def get(self, session: Session, req_data: ParserAutoUpgradeFetch, tenant_id: str):
        auto_upgrade_dict = _read_auto_upgrade_settings(tenant_id, req_data.category, session=session)

        return jsonable_encoder(
            {
                "category": req_data.category,
                "auto_upgrade": auto_upgrade_dict,
            }
        )


@console_ns.route("/workspaces/current/plugin/auto-upgrade/exclude")
class PluginAutoUpgradeExcludePluginApi(Resource):
    @console_ns.expect(console_ns.models[ParserExcludePlugin.__name__])
    @console_ns.response(200, "Success", console_ns.models[SuccessResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @rbac_permission_required(RBACCheck(RBACPermission.PLUGIN_PREFERENCES, Workspace()))
    @with_current_tenant_id
    @model_validate(ParserExcludePlugin)
    @with_session
    def post(self, session: Session, req_data: ParserExcludePlugin, tenant_id: str):
        # exclude one single plugin

        return jsonable_encoder(
            {
                "success": PluginAutoUpgradeService.exclude_plugin(
                    tenant_id, req_data.plugin_id, req_data.category, session=session
                )
            }
        )


@console_ns.route("/workspaces/current/plugin/readme")
class PluginReadmeApi(Resource):
    @console_ns.doc(params=query_params_from_model(ParserReadme))
    @console_ns.response(200, "Success", console_ns.models[PluginReadmeResponse.__name__])
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_tenant_id
    @model_validate(ParserReadme)
    def get(self, req_data: ParserReadme, tenant_id: str):
        return jsonable_encoder(
            {
                "readme": PluginService.fetch_plugin_readme(
                    tenant_id, req_data.plugin_unique_identifier, req_data.language
                )
            },
        )
