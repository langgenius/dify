import logging

import click

import app
from extensions.ext_application_services import application_services

logger = logging.getLogger(__name__)


@app.celery.task(queue="dataset")
def update_tidb_serverless_status_task():
    click.echo(click.style("Update tidb serverless status task.", fg="green"))
    try:
        application_services().knowledge.vectors.tidb.refresh_idle()
    except Exception:
        logger.exception("TiDB idle cluster maintenance failed")
