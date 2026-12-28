from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import LogDeletionTaskAgg, WorkflowLogDeletionFilters
from models.account import Tenant
from repositories.log_deletion import SQLAlchemyLogDeletionTaskRepository


def test_concurrent_app_claims_admit_only_one_worker_per_workspace(db_session_with_containers: Session) -> None:
    """Independent task row locks alone must not allow concurrent starts after a queue reset."""
    sessions = sessionmaker(bind=db_session_with_containers.get_bind())
    repository = SQLAlchemyLogDeletionTaskRepository(session_factory=sessions)
    with sessions.begin() as session:
        workspace = Tenant(name="Concurrent log deletion")
        session.add(workspace)
        tenant_id = workspace.id

    now = datetime(2026, 6, 1)
    tasks = [
        repository.create(
            LogDeletionTaskAgg.create(
                task_id=str(uuid4()),
                tenant_id=tenant_id,
                app_id=str(uuid4()),
                requested_by=str(uuid4()),
                filters=WorkflowLogDeletionFilters(
                    created_at_after=now - timedelta(days=1), created_at_before=now, status=None
                ),
                now=now,
            )
        )
        for _ in range(2)
    ]
    start = Barrier(2)

    def claim(task: LogDeletionTaskAgg) -> bool:
        start.wait(timeout=10)
        claimed = repository.claim_next_for_task(
            tenant_id=tenant_id,
            app_id=task.app_id,
            task_id=task.id,
            claim_token=str(uuid4()),
            now=now,
            lease_duration=timedelta(minutes=2),
            max_attempts=3,
        )
        return claimed is not None

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(claim, tasks)) == [False, True]
