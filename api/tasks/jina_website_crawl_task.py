from celery import shared_task

from core.db.session_factory import session_factory
from extensions.application_services.data_sources import build_website_service


@shared_task(queue="dataset")
def jina_website_crawl_task(tenant_id: str, job_id: str, url: str, limit: int) -> None:
    """Run a queued Jina crawl using the tenant's recorded job and current credentials."""
    website = build_website_service(database_client=session_factory.get_session_maker())
    website.run_jina_crawl(tenant_id, job_id, url, limit)
