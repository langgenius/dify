"""Application service for feature queries exposed by API adapters."""

from typing import Protocol

from constants.workflow_agent import WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT
from machinery.context import RequestContext
from services.entities.feature_entities import (
    ConsoleFeatures,
    ConsoleSystemFeatures,
    FeatureModel,
    LicenseModel,
    LicenseStatus,
    SystemFeatureModel,
    VectorSpaceLimitationModel,
)

_VALID_ENTERPRISE_LICENSE_STATUSES = frozenset({LicenseStatus.ACTIVE, LicenseStatus.EXPIRING})


class FeatureQueryGateway(Protocol):
    """Read dynamic feature resources without exposing their current implementation."""

    @property
    def console_end_user_auth_enabled(self) -> bool: ...

    @property
    def webapp_account_login_enabled(self) -> bool: ...

    @property
    def app_web_url(self) -> str: ...

    @property
    def console_web_url(self) -> str: ...

    def get_workspace_features(self, workspace_id: str) -> FeatureModel: ...

    def get_trial_models(self, workspace_id: str) -> list[str]: ...

    def get_vector_space(self, workspace_id: str) -> VectorSpaceLimitationModel: ...

    def get_public_system_features(self) -> SystemFeatureModel: ...

    def get_license(self) -> LicenseModel: ...


class FeatureQueryService:
    def __init__(
        self,
        *,
        features: FeatureQueryGateway,
        app_dsl_version: str,
    ) -> None:
        self._features = features
        self._app_dsl_version = app_dsl_version

    def get_console_features(self, context: RequestContext) -> ConsoleFeatures:
        """Read the admitted workspace once and add Console settings without changing the shared snapshot.

        Propagate lookup failures so unavailable settings cannot appear disabled.
        """
        features = self.get_workspace_features(context.active_workspace_id)
        return ConsoleFeatures(
            **features.model_dump(),
            end_user_auth_enabled=self._features.console_end_user_auth_enabled,
            webapp_account_login_enabled=self._features.webapp_account_login_enabled,
            workflow_agent_text_variable_character_limit=WORKFLOW_AGENT_TEXT_VARIABLE_CHARACTER_LIMIT,
        )

    def get_console_system_features(self) -> ConsoleSystemFeatures:
        """Read public features without identity and resolve the trusted WebApp base URL.

        Preserve deployment prefixes and the empty same-origin root. Propagate lookup failures.
        """
        features = self.get_public_system_features()
        return ConsoleSystemFeatures(
            **features.model_dump(),
            webapp_url=(self._features.app_web_url or self._features.console_web_url).rstrip("/"),
        )

    def get_workspace_features(self, workspace_id: str) -> FeatureModel:
        return self._features.get_workspace_features(workspace_id)

    def get_vector_space(self, context: RequestContext) -> VectorSpaceLimitationModel:
        return self.get_workspace_vector_space(context.active_workspace_id)

    def get_workspace_vector_space(self, workspace_id: str) -> VectorSpaceLimitationModel:
        return self._features.get_vector_space(workspace_id)

    def get_trial_models(self, context: RequestContext) -> list[str]:
        return self._features.get_trial_models(context.active_workspace_id)

    def get_app_dsl_version(self) -> str:
        return self._app_dsl_version

    def get_public_system_features(self) -> SystemFeatureModel:
        return self._features.get_public_system_features()

    def get_license(self) -> LicenseModel:
        return self._features.get_license()

    def has_valid_enterprise_license(self) -> bool:
        status = self._features.get_public_system_features().license.status
        return status in _VALID_ENTERPRISE_LICENSE_STATUSES
