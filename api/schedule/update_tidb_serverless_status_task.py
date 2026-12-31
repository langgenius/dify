import time
from collections.abc import Sequence
from typing import Protocol

import click
from celery import shared_task
from dify_vdb_tidb_on_qdrant.tidb_service import TidbService
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_factory
from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus

DEFAULT_STATUS_UPDATE_BATCH_SIZE = 20


class ClusterStatusBatchUpdater(Protocol):
    def __call__(
        self,
        *,
        tidb_serverless_list: Sequence[TidbAuthBinding],
        project_id: str,
        api_url: str,
        iam_url: str,
        public_key: str,
        private_key: str,
        session_maker: sessionmaker[Session],
    ) -> None: ...


@shared_task(queue="dataset")
def update_tidb_serverless_status_task() -> None:
    click.echo(click.style("Update tidb serverless status task.", fg="green"))
    start_at = time.perf_counter()
    if not update_tidb_serverless_statuses(
        session_maker=session_factory.get_session_maker(),
        batch_size=DEFAULT_STATUS_UPDATE_BATCH_SIZE,
    ):
        return

    end_at = time.perf_counter()
    click.echo(click.style(f"Update tidb serverless status task success latency: {end_at - start_at}", fg="green"))


def update_tidb_serverless_statuses(
    session_maker: sessionmaker[Session],
    *,
    batch_size: int = DEFAULT_STATUS_UPDATE_BATCH_SIZE,
    status_updater: ClusterStatusBatchUpdater = TidbService.batch_update_tidb_serverless_cluster_status,
) -> bool:
    try:
        # check the number of idle tidb serverless
        with session_maker() as session:
            tidb_serverless_list = session.scalars(
                select(TidbAuthBinding).where(
                    TidbAuthBinding.active.is_(False),
                    TidbAuthBinding.status == TidbAuthBindingStatus.CREATING,
                )
            ).all()
        if len(tidb_serverless_list) == 0:
            return False
        # update tidb serverless status
        update_clusters(
            tidb_serverless_list,
            session_maker=session_maker,
            batch_size=batch_size,
            status_updater=status_updater,
        )

    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"))
    return True


def update_clusters(
    tidb_serverless_list: Sequence[TidbAuthBinding],
    *,
    session_maker: sessionmaker[Session],
    batch_size: int = DEFAULT_STATUS_UPDATE_BATCH_SIZE,
    status_updater: ClusterStatusBatchUpdater = TidbService.batch_update_tidb_serverless_cluster_status,
) -> None:
    try:
        # batch 20
        for i in range(0, len(tidb_serverless_list), batch_size):
            items = tidb_serverless_list[i : i + batch_size]
            # TODO: maybe we can set the default value for the following parameters in the config file
            status_updater(
                tidb_serverless_list=items,
                project_id=dify_config.TIDB_PROJECT_ID or "",
                api_url=dify_config.TIDB_API_URL or "",
                iam_url=dify_config.TIDB_IAM_API_URL or "",
                public_key=dify_config.TIDB_PUBLIC_KEY or "",
                private_key=dify_config.TIDB_PRIVATE_KEY or "",
                session_maker=session_maker,
            )
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"))
