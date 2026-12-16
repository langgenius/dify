from enum import StrEnum, auto


class WorkflowKind(StrEnum):
    STANDARD = "standard"
    SNIPPET = "snippet"
    EVALUATION = "evaluation"

    @classmethod
    def value_of(cls, value: str) -> "WorkflowKind":
        for kind in cls:
            if kind.value == value:
                return kind
        raise ValueError(f"invalid workflow kind value {value}")


class CloudPlan(StrEnum):
    """
    Enum representing user plan types in the cloud platform.

    SANDBOX: Free/default plan with limited features
    PROFESSIONAL: Professional paid plan
    TEAM: Team collaboration paid plan
    """

    SANDBOX = auto()
    PROFESSIONAL = auto()
    TEAM = auto()

    @property
    def is_paid(self) -> bool:
        return self in (CloudPlan.PROFESSIONAL, CloudPlan.TEAM)


class DeploymentEdition(StrEnum):
    """Enum representing the deployment edition of the platform."""

    COMMUNITY = "COMMUNITY"
    ENTERPRISE = "ENTERPRISE"
    CLOUD = "CLOUD"


class AppStatus(StrEnum):
    """App Status Enum"""

    NORMAL = "normal"
    DISABLED = "disabled"


class AgentStatus(StrEnum):
    """Soft lifecycle state for Agent records."""

    # Available for roster lookup, composer use, and workflow binding.
    ACTIVE = "active"
    # A quota-disabled Roster Agent retains its identity, name and slot.
    DISABLED = "disabled"
    # Hidden from active roster queries while preserving historical bindings.
    ARCHIVED = "archived"


class IconType(StrEnum):
    """Supported App and Site icon representations."""

    IMAGE = auto()
    EMOJI = auto()
    LINK = auto()


class WebAppAccessMode(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"
    PRIVATE_ALL = "private_all"
    SSO_VERIFIED = "sso_verified"


class HostedTrialProvider(StrEnum):
    """Enum representing hosted model provider names for trial access."""

    OPENAI = "langgenius/openai/openai"
    ANTHROPIC = "langgenius/anthropic/anthropic"
    GEMINI = "langgenius/gemini/google"
    X = "langgenius/x/x"
    DEEPSEEK = "langgenius/deepseek/deepseek"
    TONGYI = "langgenius/tongyi/tongyi"

    @property
    def config_key(self) -> str:
        """Return the config key used in dify_config (e.g., HOSTED_{config_key}_PAID_ENABLED)."""
        if self == HostedTrialProvider.X:
            return "XAI"
        return self.name


class QuotaType(StrEnum):
    """Supported quota types for tenant feature usage."""

    TRIGGER = auto()
    WORKFLOW = auto()
    UNLIMITED = auto()

    @property
    def billing_key(self) -> str:
        match self:
            case QuotaType.TRIGGER:
                return "trigger_event"
            case QuotaType.WORKFLOW:
                return "api_rate_limit"
            case _:
                raise ValueError(f"Invalid quota type: {self}")
