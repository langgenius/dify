"""Feature-query gateway combining workspace and deployment feature providers."""

from collections.abc import Callable
from typing import override

from sqlalchemy.exc import UnboundExecutionError
from sqlalchemy.orm import Session

from repositories.app_quota_repository import count_app_quota_resources
from services.entities.feature_entities import (
    FeatureModel,
    LicenseModel,
    SystemFeatureModel,
    VectorSpaceLimitationModel,
)
from services.feature_query_service import FeatureQueryGateway
from services.feature_service import FeatureService
from services.system_feature_service import SystemFeatureService


def _has_session_bind(session: Session) -> bool:
    try:
        return session.get_bind() is not None
    except UnboundExecutionError:
        return False


class FeatureServiceGateway(FeatureQueryGateway):
    """Read workspace features from FeatureService and deployment features from SystemFeatureService."""

    def __init__(self, *, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory

    @override
    def get_workspace_features(self, workspace_id: str) -> FeatureModel:
        features = FeatureService.get_features(workspace_id, exclude_vector_space=True)
        if self._session_factory is not None and workspace_id and FeatureService.has_app_subscription_limits():
            with self._session_factory() as session:
                if _has_session_bind(session):
                    features.apps.size = count_app_quota_resources(session, tenant_id=workspace_id)
        return features

    @override
    def get_trial_models(self, workspace_id: str) -> list[str]:
        return FeatureService.get_trial_models(workspace_id)

    @override
    def get_vector_space(self, workspace_id: str) -> VectorSpaceLimitationModel:
        return FeatureService.get_vector_space(workspace_id)

    @override
    def get_public_system_features(self) -> SystemFeatureModel:
        return SystemFeatureService.get_public_system_features()

    @override
    def get_license(self) -> LicenseModel:
        return SystemFeatureService.get_license()
