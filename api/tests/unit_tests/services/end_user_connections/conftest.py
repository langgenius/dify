from collections.abc import Iterator

import pytest
from redis import Redis
from sqlalchemy.orm import Session, sessionmaker

from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices, build_application_services
from extensions.ext_redis import RedisClientWrapper


@pytest.fixture
def connection_application_services(sqlite_session_factory: sessionmaker[Session]) -> Iterator[ApplicationServices]:
    redis = RedisClientWrapper()
    with Redis() as client:
        redis.initialize(client)
        yield build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        )
