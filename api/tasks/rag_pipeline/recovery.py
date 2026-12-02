from celery import shared_task

from extensions.ext_application_services import application_services


@shared_task(queue="pipeline")
def recover_pipeline_deliveries() -> None:
    application_services().knowledge.pipeline_deliveries.recover()
