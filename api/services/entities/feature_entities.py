"""Feature query results and policy values shared by their consumers."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enums import CloudPlan, DeploymentEdition


class FeatureResponseModel(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True, protected_namespaces=())


class SubscriptionModel(FeatureResponseModel):
    plan: CloudPlan = CloudPlan.SANDBOX
    interval: Literal["", "month", "year"] = ""


class BillingModel(FeatureResponseModel):
    subscription: SubscriptionModel = SubscriptionModel()


class EducationModel(FeatureResponseModel):
    enabled: bool = False
    activated: bool = False


class LimitationModel(FeatureResponseModel):
    size: int = Field(default=0, description="Number of resources already consumed")
    limit: int = Field(default=0, description="Maximum number of resources allowed; 0 means unlimited")


class VectorSpaceLimitationModel(LimitationModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=False, protected_namespaces=())

    size: int = Field(description="Vector storage already consumed, in MB")
    limit: int = Field(description="Vector storage allowed, in MB; -1 means unlimited")
    usage_unknown: bool = Field(default=False, exclude_if=lambda value: not value)


class LicenseLimitationModel(FeatureResponseModel):
    """
    - enabled: whether this limit is enforced
    - size: current usage count
    - limit: maximum allowed count; 0 means unlimited
    """

    enabled: bool = Field(False, description="Whether this limit is currently active")
    size: int = Field(0, description="Number of resources already consumed")
    limit: int = Field(0, description="Maximum number of resources allowed; 0 means no limit")

    def is_available(self, required: int = 1) -> bool:
        """
        Determine whether the requested amount can be allocated.

        Returns True if:
         - this limit is not active, or
         - the limit is zero (unlimited), or
         - there is enough remaining quota.
        """
        if not self.enabled or self.limit == 0:
            return True

        return (self.limit - self.size) >= required


class Quota(FeatureResponseModel):
    usage: int = 0
    limit: int = Field(default=0, description="Quota limit; -1 means unlimited and 0 means no quota")
    reset_date: int = Field(
        default=-1, description="Next quota reset as a Unix timestamp in seconds; -1 means no reset"
    )


class LicenseStatus(StrEnum):
    NONE = "none"
    INACTIVE = "inactive"
    ACTIVE = "active"
    EXPIRING = "expiring"
    EXPIRED = "expired"
    LOST = "lost"


class LicenseStatusModel(FeatureResponseModel):
    status: LicenseStatus = LicenseStatus.NONE


class LicenseModel(LicenseStatusModel):
    expired_at: str = ""
    workspaces: LicenseLimitationModel = LicenseLimitationModel(enabled=False, size=0, limit=0)
    seats: LicenseLimitationModel = LicenseLimitationModel(enabled=False, size=0, limit=0)
    license_expiry_notice_enabled: bool = False


class BrandingModel(FeatureResponseModel):
    enabled: bool = False
    application_title: str = ""
    login_page_logo: str = ""
    workspace_logo: str = ""
    favicon: str = ""


class SSOProtocol(StrEnum):
    SAML = "saml"
    OIDC = "oidc"
    OAUTH2 = "oauth2"


class WebAppAuthSSOModel(FeatureResponseModel):
    protocol: SSOProtocol | None = None


class WebAppAuthModel(FeatureResponseModel):
    enabled: bool = False
    allow_sso: bool = False
    sso_config: WebAppAuthSSOModel = Field(default_factory=WebAppAuthSSOModel)
    allow_email_code_login: bool = False
    allow_email_password_login: bool = False
    allow_public_access: bool = True


class KnowledgePipeline(FeatureResponseModel):
    publish_enabled: bool = False


class PluginInstallationScope(StrEnum):
    NONE = "none"
    OFFICIAL_ONLY = "official_only"
    OFFICIAL_AND_SPECIFIC_PARTNERS = "official_and_specific_partners"
    ALL = "all"


class PluginInstallationPermissionModel(FeatureResponseModel):
    # Plugin installation scope – possible values:
    #   none: prohibit all plugin installations
    #   official_only: allow only Dify official plugins
    #   official_and_specific_partners: allow official and specific partner plugins
    #   all: allow installation of all plugins
    plugin_installation_scope: PluginInstallationScope = PluginInstallationScope.ALL

    # If True, restrict plugin installation to the marketplace only
    # Equivalent to ForceEnablePluginVerification
    restrict_to_marketplace_only: bool = False


class FeatureModel(FeatureResponseModel):
    """Effective feature availability and limits for the current workspace."""

    billing: BillingModel = BillingModel()
    education: EducationModel = EducationModel()
    enable_skill: bool = True
    enable_knowledge_fs: bool = False
    enable_file_scan: bool = False
    workflow_max_tree_depth: int | None = Field(
        default=None,
        gt=0,
        description="Maximum nodes per workflow branch on Cloud; null uses the Web deployment limit.",
    )
    workflow_collaboration_enabled: bool = False
    workflow_collaboration_upgrade_available: bool = False
    workflow_point_and_talk_enabled: bool = True
    # Evaluation (including Snippet evaluation) is usable now; the upgrade flag marks Cloud Sandbox.
    evaluation_enabled: bool = False
    evaluation_upgrade_available: bool = False
    members: LimitationModel = LimitationModel(size=0, limit=1)
    apps: LimitationModel = LimitationModel(size=0, limit=10)
    # Indexing tasks still consume this internally; Console queries vector usage separately.
    vector_space: LimitationModel | None = Field(default=LimitationModel(size=0, limit=5), exclude=True)
    annotation_quota_limit: LimitationModel = LimitationModel(size=0, limit=10)
    documents_upload_quota: LimitationModel = LimitationModel(size=0, limit=50)
    can_replace_logo: bool = False
    model_load_balancing_enabled: bool = False
    webapp_copyright_enabled: bool = False
    dify_builder_enabled: bool = False
    workspace_members: LicenseLimitationModel = LicenseLimitationModel(enabled=False, size=0, limit=0)
    is_allow_transfer_workspace: bool = True
    trigger_event: Quota = Quota(usage=0, limit=3000, reset_date=0)
    api_rate_limit: Quota = Quota(usage=0, limit=5000, reset_date=0)
    app_runs: Quota | SkipJsonSchema[None] = Field(
        default_factory=lambda: None,
        exclude_if=lambda value: value is None,
        description="Monthly workspace App Runs quota. Omitted when Cloud Billing does not report it.",
    )
    # Controls whether email delivery is allowed for HumanInput nodes.
    human_input_email_delivery_enabled: bool = False
    # Centrally managed IM channels and default bindings cannot be edited in Console.
    # Workspaces may override bindings without changing the shared channel credentials.
    im_centrally_managed: bool = False
    # Agent App preview (draft) chat runs; Build chat is not gated by this flag.
    agent_preview_enabled: bool = False
    plugin_local_package_install_enabled: bool = Field(
        default=False,
        description="Whether the current workspace may upload or install local plugin packages and bundles.",
    )
    plugin_github_install_enabled: bool = Field(
        default=False,
        description="Whether the current workspace may upload, install, or upgrade plugins from GitHub releases.",
    )
    plugin_debug_enabled: bool = Field(
        default=False,
        description="Whether the current workspace may obtain a plugin remote-debugging key.",
    )
    knowledge_pipeline: KnowledgePipeline = KnowledgePipeline()
    # Workspace and model-provider credit responses own the public reset-date contract.
    next_credit_reset_date: int = Field(default=0, exclude=True)


class KnowledgeRateLimitModel(FeatureResponseModel):
    enabled: bool = False
    limit: int = 10
    subscription_plan: Literal["", "sandbox", "professional", "team"] = ""


class SystemFeatureModel(FeatureResponseModel):
    """Non-sensitive bootstrap snapshot exposed before Console or Web authentication."""

    deployment_edition: DeploymentEdition
    agent_tracing_api_collection_enabled: bool = Field(
        description="Deployment-level API gate for Agent trace collection, independent of workspace and provider "
        "configuration. Does not indicate Agent runtime, worker, or provider health or confirm trace delivery.",
    )
    enable_app_deploy: bool = False
    sso_enforced_for_signin: bool = False
    sso_enforced_for_signin_protocol: SSOProtocol | None = None
    enable_marketplace: bool = False
    enable_email_code_login: bool = False
    enable_email_password_login: bool = True
    enable_social_oauth_login: bool = False
    is_allow_register: bool = False
    is_email_setup: bool = False
    license: LicenseStatusModel = LicenseStatusModel()
    branding: BrandingModel = BrandingModel()
    webapp_auth: WebAppAuthModel = Field(default_factory=WebAppAuthModel)
    plugin_installation_permission: PluginInstallationPermissionModel = PluginInstallationPermissionModel()
    enable_change_email: bool = True
    enable_creators_platform: bool = False
    enable_explore_banner: bool = False
    enable_learn_app: bool = True
    enable_step_by_step_tour: bool = False
    rbac_enabled: bool = False


class ConsoleFeatures(FeatureModel):
    """Workspace features with the authenticated Console gates and execution limit."""

    end_user_auth_enabled: bool = Field(
        description="Whether Console exposes EndUser authentication configuration for workflow tool nodes. "
        "Does not control WebApp login, Guest personal Connections, or runtime authorization."
    )
    webapp_account_login_enabled: bool = Field(
        description="Whether Account login is enabled for Web Apps and the personal Web App portal."
    )
    workflow_agent_text_variable_character_limit: int = Field(
        description="Maximum characters retained from each text variable referenced in a Workflow Agent task.",
    )


class ConsoleSystemFeatures(SystemFeatureModel):
    """Public deployment features with the Console-only WebApp base address."""

    webapp_url: str = Field(
        description=(
            "WebApp frontend base URL, preserving its deployment base path. "
            "Falls back to the Console frontend URL; an empty string means the same-origin root."
        ),
    )
