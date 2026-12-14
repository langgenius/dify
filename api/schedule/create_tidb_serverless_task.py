import time
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

import click
from celery import shared_task
from dify_vdb_tidb_on_qdrant.tidb_service import TidbService
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_factory
from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus

DEFAULT_CLUSTER_BATCH_SIZE = 20


class ClusterBatchCreator(Protocol):
    def __call__(
        self,
        *,
        batch_size: int,
        project_id: str,
        api_url: str,
        iam_url: str,
        public_key: str,
        private_key: str,
        region: str,
    ) -> Sequence[Mapping[str, Any]]: ...


@shared_task(queue="dataset")
def create_tidb_serverless_task() -> None:
    click.echo(click.style("Start create tidb serverless task.", fg="green"))
    if not dify_config.CREATE_TIDB_SERVICE_JOB_ENABLED:
        return
    tidb_serverless_number = dify_config.TIDB_SERVERLESS_NUMBER
    start_at = time.perf_counter()
    create_tidb_serverless_clusters(
        session_maker=session_factory.get_session_maker(),
        target_idle_count=tidb_serverless_number,
        batch_size=DEFAULT_CLUSTER_BATCH_SIZE,
    )
    end_at = time.perf_counter()
    click.echo(click.style(f"Create tidb serverless task success latency: {end_at - start_at}", fg="green"))


def create_tidb_serverless_clusters(
    session_maker: sessionmaker[Session],
    *,
    target_idle_count: int,
    batch_size: int = DEFAULT_CLUSTER_BATCH_SIZE,
    cluster_creator: ClusterBatchCreator = TidbService.batch_create_tidb_serverless_cluster,
) -> None:
    while True:
        try:
            # check the number of idle tidb serverless
            with session_maker() as session:
                idle_tidb_serverless_number = (
                    session.scalar(select(func.count(TidbAuthBinding.id)).where(TidbAuthBinding.active.is_(False))) or 0
                )
            if idle_tidb_serverless_number >= target_idle_count:
                break
            # create tidb serverless
            create_clusters(
                batch_size,
                session_maker=session_maker,
                cluster_creator=cluster_creator,
            )

        except Exception as e:
            click.echo(click.style(f"Error: {e}", fg="red"))
            break


def create_clusters(
    batch_size: int,
    *,
    session_maker: sessionmaker[Session],
    cluster_creator: ClusterBatchCreator = TidbService.batch_create_tidb_serverless_cluster,
) -> None:
    try:
        # TODO: maybe we can set the default value for the following parameters in the config file
        new_clusters = cluster_creator(
            batch_size=batch_size,
            project_id=dify_config.TIDB_PROJECT_ID or "",
            api_url=dify_config.TIDB_API_URL or "",
            iam_url=dify_config.TIDB_IAM_API_URL or "",
            public_key=dify_config.TIDB_PUBLIC_KEY or "",
            private_key=dify_config.TIDB_PRIVATE_KEY or "",
            region=dify_config.TIDB_REGION or "",
        )
        if not new_clusters:
            return
        with session_maker.begin() as session:
            for new_cluster in new_clusters:
                tidb_auth_binding = TidbAuthBinding(
                    tenant_id=None,
                    cluster_id=new_cluster["cluster_id"],
                    cluster_name=new_cluster["cluster_name"],
                    account=new_cluster["account"],
                    password=new_cluster["password"],
                    qdrant_endpoint=new_cluster.get("qdrant_endpoint"),
                    active=False,
                    status=TidbAuthBindingStatus.CREATING,
                )
                session.add(tidb_auth_binding)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"))
