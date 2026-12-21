from datetime import timedelta

from sqlalchemy.orm import Session

from libs.datetime_utils import naive_utc_now
from models.knowledge_fs import KnowledgeFSControlSpace, KnowledgeFSControlSpaceState
from repositories.sqlalchemy_knowledge_fs_control_space_repository import SQLAlchemyKnowledgeFSControlSpaceRepository
from services.knowledge_fs.control_space_lifecycle import KnowledgeFSControlSpaceLifecycleService
from tests.helpers.unit.tasks.knowledge_fs_task_fakes import RecordingKnowledgeFSMetrics


def test_transition_reports_dwell_without_resource_labels(sqlite_session: Session) -> None:
    """A successful CAS reports exactly once before the caller commits."""
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-secret", owner_account_id="account-1", provisioning_key="provision-1"
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    metrics = RecordingKnowledgeFSMetrics()
    service = KnowledgeFSControlSpaceLifecycleService(
        SQLAlchemyKnowledgeFSControlSpaceRepository(sqlite_session), metrics=metrics
    )
    space.updated_at = naive_utc_now() - timedelta(seconds=12)
    sqlite_session.flush()
    entered_at = space.updated_at
    transitioned = service.transition(
        tenant_id=space.tenant_id,
        control_space_id=space.id,
        expected_resource_version=0,
        new_state=KnowledgeFSControlSpaceState.ACTIVE,
        lifecycle_operation_id="operation-secret",
        knowledge_space_id="space-1",
        knowledge_space_revision=1,
    )
    duration = max(0.0, (transitioned.updated_at - entered_at).total_seconds())
    assert metrics.control_space_states == [(duration, "provisioning", "active")]
    sqlite_session.commit()
    assert len(metrics.control_space_states) == 1
