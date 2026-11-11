from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.rbac import build_rbac_resource_queries
from models.skill import Skill


def test_native_resource_queries_resolve_skill_creators_in_the_callers_database(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Native composition must wire tenant-scoped Skill reads without Flask application services."""
    skill_id = "11111111-1111-4111-8111-111111111111"
    creator_id = "22222222-2222-4222-8222-222222222222"
    with sqlite_session_factory.begin() as session:
        session.add(
            Skill(id=skill_id, tenant_id="workspace", name="owned", display_name="Owned", created_by=creator_id)
        )

    queries = build_rbac_resource_queries(database_client=sqlite_session_factory)

    assert queries.get_skill_creator("workspace", skill_id) == creator_id
    assert queries.get_skill_creator("other-workspace", skill_id) is None
