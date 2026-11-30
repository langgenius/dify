from dataclasses import dataclass
from enum import StrEnum

from pydantic import Field
from pydantic_settings import BaseSettings

from enums import DeploymentEdition


@dataclass(frozen=True, slots=True)
class _AuthenticationDefaults:
    allow_anonymous_end_user_auth: bool = False
    enable_webapp_account_passport: bool = False


_AUTHENTICATION_DEFAULTS = _AuthenticationDefaults()
_AUTHENTICATION_DEFAULTS_BY_EDITION = {
    DeploymentEdition.COMMUNITY: _AuthenticationDefaults(allow_anonymous_end_user_auth=True),
    DeploymentEdition.CLOUD: _AuthenticationDefaults(enable_webapp_account_passport=True),
}


class IMEventTransportMode(StrEnum):
    """Deployment-wide transport used for inbound IM provider events."""

    WEBHOOK = "WEBHOOK"
    STREAM = "STREAM"


class DeploymentConfig(BaseSettings):
    """
    Configuration settings for application deployment
    """

    APPLICATION_NAME: str = Field(
        description="Name of the application, used for identification and logging purposes",
        default="langgenius/dify",
    )

    DEBUG: bool = Field(
        description="Enable debug mode for additional logging and development features",
        default=False,
    )

    # Request logging configuration
    ENABLE_REQUEST_LOGGING: bool = Field(
        description="Enable request and response body logging",
        default=False,
    )

    DEPLOYMENT_EDITION: DeploymentEdition = Field(
        description="Product edition of the application.",
        default=DeploymentEdition.COMMUNITY,
    )

    HUMAN_INPUT_IM_EVENT_TRANSPORT_MODE: IMEventTransportMode = Field(
        IMEventTransportMode.WEBHOOK,
        description="Required deployment-wide transport for Human Input IM provider events.",
    )

    INIT_PASSWORD: str = Field(
        description="Password required before initializing a self-hosted deployment",
        default="",
    )

    DEPLOY_ENV: str = Field(
        description="Deployment environment (e.g., 'PRODUCTION', 'DEVELOPMENT'), default to PRODUCTION",
        default="PRODUCTION",
    )

    def _authentication_defaults(self) -> _AuthenticationDefaults:
        return _AUTHENTICATION_DEFAULTS_BY_EDITION.get(self.DEPLOYMENT_EDITION, _AUTHENTICATION_DEFAULTS)
