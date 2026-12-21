from uuid import uuid4

from sqlalchemy.orm import Session

from repositories.knowledge.datasets.dataset_repository import next_pipeline_dataset_name
from tests.helpers.unit.model_factories import make_dataset, make_tenant


def test_generated_name_skips_existing_names_equal_under_mysql_collation(mysql_session: Session) -> None:
    tenant_id = str(uuid4())
    mysql_session.add(make_tenant(tenant_id=tenant_id))
    mysql_session.add(
        make_dataset(dataset_id=str(uuid4()), tenant_id=tenant_id, name="untitled 1", created_by=str(uuid4()))
    )
    mysql_session.flush()

    assert next_pipeline_dataset_name(mysql_session, tenant_id, "Untitled") == "Untitled 2"
