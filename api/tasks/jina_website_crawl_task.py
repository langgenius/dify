from celery import shared_task

from core.db.session_factory import session_factory
from extensions.application_services.data_sources import build_jina_crawl_for_worker


@shared_task(queue="dataset")
def jina_website_crawl_task(tenant_id: str, job_id: str, url: str, limit: int) -> None:
    """Run a queued Jina crawl using the workspace's recorded job and current credentials."""
    worker = build_jina_crawl_for_worker(database_client=session_factory.get_session_maker())
    worker.run(tenant_id, job_id, url, limit)
