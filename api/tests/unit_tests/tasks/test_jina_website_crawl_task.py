import httpx
import pytest
from celery import Celery
from celery.contrib.testing.app import TestApp, setup_default_app
from sqlalchemy.orm import Session, sessionmaker

import tasks.jina_website_crawl_task as task_module
from domain.website_crawl.provider import WebsiteCrawlProvider
from extensions.application_services.data_sources import _enqueue_jina_crawl
from services.data_source.website_crawl.jina_crawl import JinaCrawlWorker
from tests.unit_tests.services.data_source.website_crawl.conftest import CrawlWorld


def test_jina_dispatch_delivers_the_recorded_job_to_the_worker(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    world = CrawlWorld()
    provider = WebsiteCrawlProvider.JINA_READER
    ref = world.ref(provider, "jina-" + "1" * 32)
    world.configure(provider, api_key="current-key")
    world.job_store.save_receipt(ref, created_at=world.clock())
    world.jina_handler = lambda _: httpx.Response(200, json={"code": 200, "data": {"content": "Crawled page"}})

    def build_worker(*, database_client: sessionmaker[Session]) -> JinaCrawlWorker:
        assert database_client is sqlite_session_factory
        return world.jina_worker

    monkeypatch.setattr(task_module.session_factory, "get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(task_module, "build_jina_crawl_for_worker", build_worker)

    with setup_default_app(TestApp()):
        app = Celery("jina-crawl-dispatch", broker="memory://")
        app.conf.update(task_always_eager=True, task_eager_propagates=True)
        try:
            _enqueue_jina_crawl(ref, "https://example.com/page", 1, 600)
        finally:
            app.close()

    progress = world.job_store.load_jina_progress(ref)
    assert progress is not None
    assert progress.status == "completed"
    assert (progress.total, progress.current) == (1, 1)
    assert [page.markdown for page in progress.data] == ["Crawled page"]
    [request] = world.jina_requests
    assert request.headers["Authorization"] == "Bearer current-key"
