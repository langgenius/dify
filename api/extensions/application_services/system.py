"""Wire deployment-wide Console queries."""

from adapters.version import fetch_release
from configs import dify_config
from constants.dsl_version import CURRENT_APP_DSL_VERSION
from extensions.ext_code_based_extension import code_based_extension
from services.code_based_extension_service import CodeBasedExtensionService
from services.feature_query_service import FeatureQueryGateway, FeatureQueryService
from services.version_service import VersionService


def build_version_service() -> VersionService:
    """Bind trusted deployment settings without contacting the release server."""
    return VersionService(
        installed_version=dify_config.project.version,
        update_url=lambda: dify_config.CHECK_UPDATE_URL,
        fetch=fetch_release,
    )


def build_code_based_extension_service() -> CodeBasedExtensionService:
    """Share the runtime registry without scanning packages during composition."""
    return CodeBasedExtensionService(code_based_extension.module_extensions)


def build_feature_queries(features: FeatureQueryGateway) -> FeatureQueryService:
    """Bind the shared feature provider and DSL version without querying workspace state."""
    return FeatureQueryService(features=features, app_dsl_version=CURRENT_APP_DSL_VERSION)
