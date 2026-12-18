"""Community Web API services with real passport admission against the test database."""

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session, sessionmaker

from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices, build_application_services
from extensions.ext_redis import RedisClientWrapper


@pytest.fixture
def web_services(
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, object],
) -> ApplicationServices:
    """Configure the signing key before constructing the passport issuer and verifier."""
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, SECRET_KEY="web-contract-passport-test-secret")
    return build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=redis_transport[0],
    )
