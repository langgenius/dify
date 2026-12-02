"""Feature-query gateway combining workspace and deployment feature providers."""

from typing import override

from services.entities.feature_entities import (
    FeatureModel,
    LicenseModel,
    SystemFeatureModel,
    VectorSpaceLimitationModel,
)
from services.feature_query_service import FeatureQueryGateway
from services.feature_service import FeatureService
from services.system_feature_service import SystemFeatureService


class FeatureServiceGateway(FeatureQueryGateway):
    """Read workspace features from FeatureService and deployment features from SystemFeatureService."""

    @override
    def get_workspace_features(self, workspace_id: str, *, include_workflow_depth: bool = False) -> FeatureModel:
        """Given an admitted workspace, load depth for the editor only; WebApp reads never depend on it."""
        features = FeatureService.get_features(workspace_id, exclude_vector_space=True)
        if include_workflow_depth:
            features.workflow_max_tree_depth = FeatureService.get_workflow_max_tree_depth(workspace_id)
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
