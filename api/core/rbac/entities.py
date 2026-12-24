from enum import StrEnum


class RBACResourceScope(StrEnum):
    """Resource scopes accepted by the ``rbac_permission_required`` decorator.

    ``WORKSPACE`` denotes a workspace-level check that carries no concrete
    resource id; ``APP``, ``DATASET`` and ``AGENT`` are resource-scoped checks.
    """

    APP = "app"
    DATASET = "dataset"
    KNOWLEDGE_FS = "knowledge_space"
    AGENT = "agent"
    WORKSPACE = "workspace"


class RBACResourceWhitelistScope(StrEnum):
    """Whitelist scopes accepted by RBAC app and dataset access config APIs."""

    ALL = "all"
    SPECIFIC = "specific"
    ONLY_ME = "only_me"


class RBACPermission(StrEnum):
    """Permission points (RBAC scenes) checked by ``rbac_permission_required``.

    Each member's value is the scene name forwarded to the RBAC
    ``check-access`` endpoint.
    """

    APP_VIEW_LAYOUT = "app_view_layout"
    APP_TEST_AND_RUN = "app_test_and_run"
    APP_PREVIEW = "app_preview"
    APP_CREATE_AND_MANAGEMENT = "app_create_and_management"
    APP_RELEASE_AND_VERSION = "app_release_and_version"
    APP_IMPORT_EXPORT_DSL = "app_import_export_dsl"
    APP_EDIT = "app_edit"
    APP_MONITOR = "app_monitor"
    APP_TRACING_CONFIG = "app_tracing_config"
    APP_LOG_AND_ANNOTATION = "app_log_and_annotation"
    APP_DELETE = "app_delete"
    APP_ACCESS_CONFIG = "app_access_config"
    APP_ACCESS_POINT_VIEW = "access_point_view"
    APP_ACCESS_POINT_MANAGE = "access_point_manage"

    AGENT_CREATE = "agent_create"
    AGENT_TAG_MANAGE = "agent_tag_manage"
    AGENT_PREVIEW = "agent_preview"
    AGENT_EDIT = "agent_edit"
    AGENT_TEST_AND_RUN = "agent_test_and_run"
    AGENT_RELEASE_AND_VERSION = "agent_release_and_version"
    AGENT_ACCESS_POINT_VIEW = "agent_access_point_view"
    AGENT_ACCESS_POINT_MANAGE = "agent_access_point_manage"
    AGENT_LOG_MANAGE = "agent_log_manage"
    AGENT_MONITOR = "agent_monitor"
    AGENT_ACCESS_CONFIG = "agent_access_config"
    AGENT_IMPORT_EXPORT_DSL = "agent_import_export_dsl"
    AGENT_DELETE = "agent_delete"

    DATASET_PREVIEW = "dataset_preview"
    DATASET_READONLY = "dataset_readonly"
    DATASET_EDIT = "dataset_edit"
    DATASET_CREATE_AND_MANAGEMENT = "dataset_create_and_management"
    DATASET_PIPELINE_TEST = "dataset_pipeline_test"
    DATASET_DOCUMENT_DOWNLOAD = "dataset_document_download"
    DATASET_RETRIEVAL_RECALL = "dataset_retrieval_recall"
    DATASET_USE = "dataset_use"
    DATASET_DELETE_FILE = "dataset_delete_file"
    DATASET_PIPELINE_RELEASE = "dataset_pipeline_release"
    DATASET_DELETE = "dataset_delete"
    DATASET_ACCESS_CONFIG = "dataset_access_config"
    DATASET_API_KEY_MANAGE = "dataset_api_key_manage"
    DATASET_EXTERNAL_CONNECT = "dataset_external_connect"
    DATASET_IMPORT_EXPORT_DSL = "dataset_import_export_dsl"

    KNOWLEDGE_FS_READ = "knowledge_space_read"
    KNOWLEDGE_FS_CREATE = "knowledge_space_create"
    KNOWLEDGE_FS_EDIT = "knowledge_space_edit"
    KNOWLEDGE_FS_DELETE = "knowledge_space_delete"
    KNOWLEDGE_FS_ACCESS_CONFIG = "knowledge_space_access_config"
    KNOWLEDGE_FS_DOCUMENT_WRITE = "knowledge_space_document_write"
    KNOWLEDGE_FS_QUERY = "knowledge_space_query"

    WORKSPACE_MEMBER_MANAGE = "workspace_member_manage"
    WORKSPACE_ROLE_MANAGE = "workspace_role_manage"
    BILLING_VIEW = "billing_view"
    BILLING_MANAGE = "billing_manage"
    BILLING_SUBSCRIPTION_MANAGE = "billing_subscription_manage"
    CHANNEL_MANAGE = "channel_manage"
    CONTACT_MANAGE = "contact_manage"
    CONTACT_VIEW = "contact_view"
    API_EXTENSION_MANAGE = "api_extension_manage"
    CUSTOMIZATION_MANAGE = "customization_manage"
    SKILL_VIEW = "skill_view"
    SKILL_EDIT = "skill_edit"
    SKILL_PUBLISH = "skill_publish"
    SKILL_DELETE = "skill_delete"

    SNIPPETS_CREATE_AND_MODIFY = "snippets_create_and_modify"
    SNIPPETS_MANAGE = "snippets_management"

    PLUGIN_INSTALL = "plugin_install"
    PLUGIN_PREFERENCES = "plugin_preferences"
    PLUGIN_MODEL_CONFIG = "plugin_model_config"
    PLUGIN_MANAGE = "plugin_manage"
    PLUGIN_DELETE = "plugin_delete"
    PLUGIN_DEBUG = "plugin_debug"

    CREDENTIAL_USE = "credential_use"
    CREDENTIAL_CREATE = "credential_create"
    CREDENTIAL_MANAGE = "credential_manage"

    TOOL_MANAGE = "tool_manage"
    MCP_MANAGE = "mcp_manage"

    IP_POLICY_VIEW = "ip_policy_view"
    IP_POLICY_MANAGE = "ip_policy_manage"

    @property
    def scope(self) -> RBACResourceScope:
        if self in _FUNCTION_SCOPED_RESOURCE_SCENES:
            return RBACResourceScope.WORKSPACE
        prefix = self.name.split("_", 1)[0]
        return _SCENE_PREFIX_SCOPE.get(prefix, RBACResourceScope.WORKSPACE)


_SCENE_PREFIX_SCOPE: dict[str, RBACResourceScope] = {
    "APP": RBACResourceScope.APP,
    "DATASET": RBACResourceScope.DATASET,
    "AGENT": RBACResourceScope.AGENT,
}

_FUNCTION_SCOPED_RESOURCE_SCENES: frozenset[RBACPermission] = frozenset(
    {
        RBACPermission.APP_CREATE_AND_MANAGEMENT,
        RBACPermission.DATASET_CREATE_AND_MANAGEMENT,
        RBACPermission.AGENT_CREATE,
        RBACPermission.AGENT_TAG_MANAGE,
    }
)
