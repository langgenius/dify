from celery import shared_task

from configs import dify_config
from extensions.celery_beat import TRIGGER_PROVIDER_REFRESH_TASK
from extensions.ext_application_services import application_services
from libs.helper import current_timestamp


@shared_task(name=TRIGGER_PROVIDER_REFRESH_TASK.name, queue=TRIGGER_PROVIDER_REFRESH_TASK.queue)
def trigger_provider_refresh() -> None:
    """Scan due subscriptions in bounded batches and enqueue independently reserved jobs."""
    application_services().triggers.subscription_refresh.enqueue_due(
        now=current_timestamp(),
        credential_threshold=dify_config.TRIGGER_PROVIDER_CREDENTIAL_THRESHOLD_SECONDS,
        subscription_threshold=dify_config.TRIGGER_PROVIDER_SUBSCRIPTION_THRESHOLD_SECONDS,
        batch_size=dify_config.TRIGGER_PROVIDER_REFRESH_BATCH_SIZE,
    )
