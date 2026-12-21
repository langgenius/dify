import logging
import time

import click
from celery import shared_task

from configs import dify_config

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def create_tidb_serverless_task() -> None:
    click.echo(click.style("Start create tidb serverless task.", fg="green"))
    if not dify_config.CREATE_TIDB_SERVICE_JOB_ENABLED:
        return
    from extensions.ext_application_services import application_services

    start_at = time.perf_counter()
    try:
        application_services().knowledge.vectors.tidb.replenish_idle(dify_config.TIDB_SERVERLESS_NUMBER)
    except Exception:
        logger.exception("TiDB idle cluster maintenance failed")
        return
    click.echo(
        click.style(f"Create tidb serverless task success latency: {time.perf_counter() - start_at}", fg="green")
    )
